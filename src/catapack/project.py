"""One reference and many comparison catalogs, aligned and matched as one job.

``Project`` is what the command line runs (catapack run) and what a notebook can
use: from a configuration file, or from catalogs in memory. Every comparison goes
through the same functions as a pair in the desktop interface (pairing.py). A
catalog that fails a step is left out of the later ones and does not stop the
others; at any time only the reference and one comparison are in memory.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import tomllib
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd
from astropy import units as u

from .alignment import AlignmentError, PlateTransform, reference_plane, transform
from .associations import AssociationSet, CombinationError
from .astrometry import SIGNIFICANCE, refine_wcs, solve_wcs, starting_wcs
from .catalog import Catalog, SkyColumns
from .combination import CombinationRecipe
from .config import (
    CatalogEntry,
    Config,
    _alias,
    _combine,
    _output,
    _roles,
    _steps,
    default_spatial,
    load_config,
    proposed_roles,
)
from .config_schema import STEPS, ConfigError, checked_value, suggestion
from .config_text import _relative, format_config
from .disk import checkpoint, crossmatch_to_disk, remove_folder, remove_tree
from .errors import CancelledError, CatalogError, CataPackError
from .gui_roles import ColumnRoles
from .io import open_catalog, write_catalog
from .loading import column_roles, estimated_mb, open_entry, sky_columns, use_disk
from .pairing import (
    AlignmentSettings,
    PairAlignment,
    align_controls,
    align_pair,
    match_pair,
    plane_unit,
    read_pairs,
    saved_pairs,
    spatial_columns,
)
from .parameters import parameter, section
from .report import position_notes, report_text
from .resources import (
    resolve_working_memory,
    set_working_memory,
    working_memory_settings,
)
from .results import Results, _patiently, fingerprint
from .source_registration import ProjectedSource, register_sources
from .storage import DiskAssociations, DiskCatalog

#: Files describing the whole job, in the results folder.
RECORD_FILE, SUMMARY_FILE = "catapack-run.toml", "summary.json"
_RECORD_START = "# Effective configuration of "
#: Step whose pairs link the catalogs, for each value of combine.link.
_LINKS = {"matching": "match", "alignment": "align"}
# Units in which Auto-align has a starting radius of its own.
_AUTO_UNITS = ("arcsec", "pixel")
_NOUNS = {"align": "alignment", "match": "matching", "wcs": "WCS step", "combine": "combination"}
_SUFFIX = {"hdf5": "h5"}


@dataclass
class Outcome:
    """What a step did for one catalog."""

    name: str
    alias: str
    step: str
    #: done, failed, excluded (an earlier step failed) or cancelled.
    status: str
    message: str = ""
    #: memory, or disk when the catalogs did not fit the working memory.
    storage: str = "memory"
    metrics: dict = field(default_factory=dict)
    seconds: float = 0.
    #: Folder of the files written, for a project with an output folder.
    path: Path | None = None
    #: PairAlignment or MatchResult, only for a project without an output folder.
    result: object = field(default=None, repr=False)
    #: Values of the parameters that were used.
    settings: dict = field(default_factory=dict, repr=False)
    #: The exception of a catalog that failed or was cancelled in this run.
    error: Exception | None = field(default=None, repr=False)


@dataclass
class RunSummary:
    """What Project.run did: one Outcome per step and catalog, in the order they were run."""

    outcomes: list
    notes: list
    #: Results folder, or None for a project that writes nothing.
    directory: Path | None = None
    #: What was run (Project.job): file, reference, reference_rows, comparisons {alias: name}, steps.
    job: dict | None = None

    @classmethod
    def load(cls, path):
        """The summary of the last run in this results folder (or of this summary.json)."""
        path = Path(path)
        path = path/SUMMARY_FILE if path.is_dir() else path
        if not path.is_file():
            raise ConfigError(f"No summary of a run here: {path} does not exist.")
        if not _is_summary(path):
            raise ConfigError(f"{path} was not written by CataPack.")
        data, folder = json.loads(path.read_text(encoding="utf-8")), path.parent
        outcomes = [Outcome(**{**o, "path": None if o["path"] is None else folder/o["path"]}) for o in data["outcomes"]]
        return cls(outcomes, data["notes"], folder, data.get("job"))

    @property
    def ok(self):
        """True when every catalog completed every step."""
        return all(outcome.status == "done" for outcome in self.outcomes)

    def report(self, verbosity=1):
        """The text that catapack run shows: 0 the outcome, 1 tables, 2 with choices and warnings, 3 everything."""
        return report_text(self, verbosity)

    def __str__(self):
        return self.report()

    def to_dict(self):
        """The summary as JSON values, as in summary.json; paths are relative to the results folder."""
        return {"ok": self.ok, "directory": None if self.directory is None else str(self.directory),
                "job": self.job, "notes": list(self.notes),
                "outcomes": [{"step": o.step, "name": o.name, "alias": o.alias, "status": o.status,
                              "message": o.message, "storage": o.storage, "seconds": o.seconds,
                              "path": None if o.path is None else _relative(o.path, self.directory),
                              "metrics": o.metrics} for o in self.outcomes]}


@dataclass
class _Work:
    """What a step computed for one catalog; in blocks, write(folder) also does the computing and fills metrics."""

    metrics: dict
    settings: dict
    write: object
    result: object = None
    upstream: dict = field(default_factory=dict)
    storage: str = "memory"
    message: str = ""


class _SavedLinks:
    """Pairs of the results folder, in the form that DiskAssociations.from_matches reads."""

    def __init__(self, pairs, reference, comparison):
        self.pairs, self.reference, self.comparison = pairs, reference, comparison

    def summary(self):
        return {"left_source": self.reference.source_id, "right_source": self.comparison.source_id,
                "left_identity": self.reference.manifest["identity"],
                "right_identity": self.comparison.manifest["identity"]}

    def iter_batches(self, size=100_000):
        for start in range(0, len(self.pairs), size):
            yield pd.DataFrame(self.pairs[start:start+size], columns=["left_index", "right_index"])


class _Selected:
    """A catalog read in blocks with some of its columns (None: all)."""

    def __init__(self, opened, columns=None):
        self.source, self.columns = opened.source, None if columns is None else opened.columns(columns)
        self.sky, self.id_column, self.source_id = self.source.sky, self.source.id_column, self.source.source_id
        self.metadata = self.source.metadata

    def iter_batches(self, *, batch_size=None, columns=None):
        return self.source.iter_batches(batch_size=batch_size, columns=self.columns)


@dataclass
class _SavedAlignment:
    """The parts of an AlignmentResult that matching needs, read back from the results folder."""

    model: object
    pairs: object
    moving_xy: object


class Project:
    """One reference catalog and its comparisons, processed together.

    comparisons is {name: Catalog}. settings are parameters such as
    {"align.tolerance": 0.05, "match.radius_arcsec": 0.3}; roles are
    {name: {role: value}} with the role names of configuration files (the
    reference is named "reference"); roles not given come from the catalog, or are
    proposed from its column names. combine holds the keys of [combine]. output is
    a folder, or {"directory", "format", "overwrite"}; without it nothing is
    written and results are in Outcome.result.
    """

    def __init__(self, reference, comparisons, *, settings=None, roles=None, combine=None, output=None):
        given = {"reference": reference, **comparisons}
        if len(given) != len(comparisons)+1:
            raise ConfigError("The name 'reference' is taken by the reference catalog.")
        unknown = next((name for name in roles or {} if name not in given), None)
        if unknown is not None:
            raise ConfigError(f"roles: no catalog is named {unknown!r}" + suggestion(unknown, given))
        entries, memory = [], {}
        for name, catalog in given.items():
            entry, prepared = _memory_entry(name, catalog, (roles or {}).get(name, {}), name == "reference")
            if entry.alias in memory:
                raise ConfigError(f"Two catalogs have the alias {entry.alias!r}: choose names that differ in more than "
                                  "punctuation.")
            memory[entry.alias] = prepared
            entries.append(entry)
        checked = {key: checked_value(key, value, "settings") for key, value in (settings or {}).items()}
        extra, more = _combine(dict(combine or {}), Path.cwd())
        table = output if isinstance(output, Mapping) else {} if output is None else {"directory": str(output)}
        self._setup(Config(Path.cwd()/"project", ("align", "match", "combine"), _output(table, Path.cwd()),
                           {**more, **checked}, {}, extra, tuple(entries), steps_given=False),
                    memory, None if output is None else "write")

    @classmethod
    def from_config(cls, config, *, overrides=None, reference=None, output=None):
        """A project from a configuration file (path) or a loaded Config; the options are those of load_config."""
        if not isinstance(config, Config):
            config = load_config(config, overrides=overrides, reference=reference, output=output)
        elif overrides or reference or output:
            raise ConfigError("Give overrides, reference and output to load_config.")
        project = cls.__new__(cls)
        project._setup(config, {}, "write")
        return project

    @classmethod
    def from_loaded(cls, config, catalogs, *, aligned=None, pairs=None):
        """A project on catalogs already in memory, {alias: Catalog with its roles}, that writes nothing.

        aligned gives the alignments already made: {alias: PairAlignment, or the text of
        why it failed}. A catalog whose alignment failed is left out of the other steps.
        pairs gives {alias: ControlPairs} to use instead of the file named by align.pairs.
        """
        project = cls.__new__(cls)
        project._setup(config, catalogs, None)
        project._controls = dict(pairs or {})
        if aligned:
            names = {entry.alias: entry.name for entry in config.comparisons}
            project.outcomes["align"] = {
                alias: Outcome(names[alias], alias, "align", "failed", found) if isinstance(found, str) else
                Outcome(names[alias], alias, "align", "done", result=found) for alias, found in aligned.items()}
        return project

    def _setup(self, config, memory, write):
        self.config = config
        #: Results folder (results.Results), or None when nothing is written.
        self.results = Results(config.output["directory"]) if write else None
        #: {step: {alias: Outcome}} of the steps run by this object.
        self.outcomes = {}
        #: Steps of the current run before and after the one being checked or run.
        self._plan = (), ()
        #: Steps of the current run.
        self._running = ()
        #: align.auto for every catalog, when align_all was given one.
        self._auto = None
        #: Control pairs already in memory, {alias: ControlPairs}.
        self._controls = {}
        self._memory = memory
        self._opened = {}
        self._reference_catalog = None

    @property
    def catalogs(self):
        """Every catalog (config.CatalogEntry), the reference included."""
        return self.config.catalogs

    # -- reading -----------------------------------------------------------------------------

    def _open(self, entry):
        if entry.alias not in self._opened:
            self._opened[entry.alias] = open_entry(entry)
        return self._opened[entry.alias]

    def _read(self, entry, *, whole=False):
        """The catalog with the columns its roles name, or whole."""
        if entry.alias in self._memory:
            return self._memory[entry.alias]
        return self._open(entry).read(None if whole else _named_columns(entry))

    def _on_disk(self, entry):
        """True when the reference and this comparison together exceed the working memory."""
        if self._memory:
            return False
        return use_disk(self._open(self.config.reference), self._open(entry), working_memory_mb=resolve_working_memory())

    def _needs_memory(self, entry, problem):
        needed = math.ceil(estimated_mb(self._open(self.config.reference))+estimated_mb(self._open(entry)))
        raise CataPackError(f"{problem} is not available for catalogs larger than the working memory, which are "
                            f"processed in blocks: set performance.working_memory_mb = {needed} or more, or change it.")

    @contextmanager
    def _performance(self):
        """Apply performance.* of the job to this process, for the duration of a step."""
        before = working_memory_settings()
        values = {name: self.config.value(f"performance.{name}") for name in before}
        set_working_memory(**{name: before[name] if value is None else value for name, value in values.items()})
        try:
            yield
        finally:
            set_working_memory(**before)

    def job(self):
        """What is being run, for the head of the report; the rows are None before the reference is read, or in blocks."""
        path, reference = self.config.path, self._reference_catalog
        return {"file": path.name if path.suffix else None, "reference": self.config.reference.name,
                "reference_rows": None if reference is None else len(reference.table),
                "comparisons": {entry.alias: entry.name for entry in self.config.comparisons},
                "steps": list(self._running)}

    def _reference(self):
        if self._reference_catalog is None:
            try:
                self._reference_catalog = self._read(self.config.reference)
            except CataPackError as exc:
                raise ConfigError(f"Reference catalog: {exc}") from exc
        return self._reference_catalog

    def _fingerprint(self, entry):
        return fingerprint(entry, self._memory.get(entry.alias))

    def _inputs(self, entry):
        reference = self.config.reference
        inputs = {reference.name: self._fingerprint(reference), entry.name: self._fingerprint(entry)}
        if pairs := self.config.value("align.pairs", entry):
            try:
                text = saved_pairs(pairs, entry.alias).to_csv(index=False)
            except AlignmentError:  # the align step reports it
                text = ""
            inputs[f"the control pairs of {entry.name}"] = {"sha256": hashlib.sha256(text.encode()).hexdigest()}
        return inputs

    def load(self):
        """Read every catalog once: {name: {"rows": count, "notes": missing-value markers found}}."""
        with self._performance():
            return self._load()

    def _load(self):
        loaded = {}
        for entry in self.catalogs:
            if entry.alias in self._memory:
                loaded[entry.name] = {"rows": len(self._memory[entry.alias]), "notes": []}
                continue
            opened = self._open(entry)
            rows = getattr(opened.source, "nrows", None)
            if rows is None:
                rows = sum(len(batch) for batch in opened.source.iter_batches(columns=opened.columns([])))
            loaded[entry.name] = {"rows": rows, "notes": opened.notes}
        return loaded

    # -- settings ----------------------------------------------------------------------------

    def _values(self, step, entry):
        values = {p.key: self.config.value(p.key, entry) for p in section(step)}
        if step == "match":
            values["match.coordinates"] = self._coordinates(entry)
        elif step == "align" and self._auto is not None:
            values["align.auto"] = self._auto
        return values

    def _use_tan(self, entry):
        return (self.config.value("align.tangent_plane", entry)
                and self.config.reference.roles.get("spatial") == "sky")

    def _auto_radius(self, entry):
        """Starting radius of Auto-align for a catalog without align.tolerance; None if one is required."""
        if not (self.config.value("align.auto", entry) if self._auto is None else self._auto):
            return None
        initial = self.config.value("align.initial_tolerance", entry)
        if initial is None and self._plane_unit(entry) in _AUTO_UNITS:
            return parameter("align.tolerance").initial  # that of the GUI
        return initial

    def _plane_unit(self, entry):
        """Unit of the plane in which this comparison is aligned."""
        reference, roles = self.config.reference, column_roles(self.config.reference)
        if self._use_tan(entry):
            return "arcsec"
        if roles.spatial == "Sky":
            sky = sky_columns(reference)
            return sky.ra_unit if sky.ra_unit == sky.dec_unit else "native"
        return roles.unit

    def _coordinates(self, entry):
        """Coordinates compared by the matching: auto takes the positions computed last, by align or by wcs."""
        value = self.config.value("match.coordinates", entry)
        if value != "auto":
            return value
        done = list(self.outcomes) if self.results is None else self.results.order()
        done = [step for step in done if step not in self._plan[0] and self._was_run(step)]
        last = next((step for step in reversed([*done, *self._plan[0]]) if step in ("align", "wcs")), None)
        return "aligned" if last == "align" else "sky"

    def _was_run(self, step):
        """True when a step has results, in this object or in the folder, that this run is not going to replace."""
        return step not in self._plan[1] and (
            step in self.outcomes or (self.results is not None and self.results.done(step) is not None))

    def _used(self, step, entry):
        """Earlier steps whose results this step reads."""
        if step == "match":
            coordinates = self._coordinates(entry)
            if coordinates == "sky" and ("wcs" in self._plan[0] or self._was_run("wcs")):
                return ("wcs",)
            return ("align",) if coordinates == "aligned" else ()
        if step == "combine":
            return tuple(_LINKS[link] for link in (self.config.value("combine.link"),) if link in _LINKS)
        return ()

    def _match_unit(self, entry, coordinates):
        if coordinates == "sky":
            return "arcsec"
        known = self.outcomes.get("align", {}).get(entry.alias) if coordinates == "aligned" else None
        if known is not None and known.result is not None:  # the plane of the fit, whatever the settings say now
            return known.result.result.model.unit
        return self._plane_unit(entry) if coordinates == "aligned" else column_roles(self.config.reference).unit

    def _match_radius(self, entry, unit):
        """Radius in this unit; ConfigError when it is not set, or set in another unit."""
        value = self.config.value
        if unit == "arcsec":
            if value("match.radius_arcsec", entry) is None:
                raise ConfigError("match.radius_arcsec is required")
            return value("match.radius_arcsec", entry)
        if value("match.unit", entry) != unit:
            raise ConfigError(f"match.unit = {value('match.unit', entry)!r}, but the positions compared are in {unit}")
        if value("match.radius", entry) is None:
            raise ConfigError(f"match.radius is required, in {unit}")
        return value("match.radius", entry)

    # -- checks before running ---------------------------------------------------------------

    def planned_steps(self):
        """(steps, notes) of a whole job: combine is left out when it is only a default and has nothing to do."""
        steps = tuple(self.config.steps)
        if "combine" in steps and not self.config.steps_given and self._recipe() is None:
            return (tuple(step for step in steps if step != "combine"),
                    ["the combine step is skipped: [combine] has no outputs, columns or recipe"])
        return steps, []

    def check(self, steps=None, *, overwrite=None):
        """Check that these steps can run, before computing or writing anything; return notes.

        Every problem is reported at once, in one ConfigError.
        """
        steps, general = (tuple(steps), []) if steps else self.planned_steps()
        problems, notes = self._find_problems(steps, self.config.output["overwrite"] if overwrite is None else overwrite)
        if problems:
            lines = [_with_names(text, names) for text, names in problems.items()]
            raise ConfigError(lines[0] if len(lines) == 1 else
                              f"{len(lines)} problems:" + "".join(f"\n- {line}" for line in lines))
        return general+[_with_names(text, names) for text, names in notes.items()]

    def problems(self, steps):
        """What prevents these steps, as check finds it: ([texts on the whole job], {alias: [texts on that catalog]})."""
        found, _ = self._find_problems(tuple(steps), self.config.output["overwrite"])
        aliases = {entry.name: entry.alias for entry in self.config.comparisons}
        single = {}
        for text, names in found.items():
            for name in names:
                single.setdefault(aliases[name], []).append(text)
        return [text for text, names in found.items() if not names], single

    def _find_problems(self, steps, overwrite):
        """({problem: [catalog names]}, {note: [catalog names]}) of these steps; no names for the whole job."""
        for step in steps:
            if step not in STEPS:
                raise ConfigError(f"Unknown step {step!r}" + suggestion(step, STEPS))
        problems, notes = {}, {}
        if self.results is not None and overwrite:
            for step in steps:
                _collect(problems, None, self._check_inputs, step)
        if not self.config.comparisons:
            problems["there is no comparison catalog, only the reference"] = []
        for i, step in enumerate(steps):
            self._plan = steps[:i], steps[i+1:]
            if self.results is not None:
                _collect(problems, None, self.results.protect, step, overwrite=overwrite)
            if step == "combine" and self._recipe() is None:
                problems["the combine step needs outputs: give [combine.outputs], columns or a saved recipe"] = []
                continue
            for entry in self.config.comparisons:
                _collect(problems, entry.name, getattr(self, f"_check_{step}"), entry, steps[:i], notes)
        self._plan = (), ()
        if "combine" in steps and not problems:
            _collect(problems, None, self._check_combination)
        return problems, notes

    def _check_inputs(self, step):
        """Replacing the results of a step must not remove a file that the job reads."""
        read = {entry.path for entry in self.catalogs if entry.path is not None}
        read |= {Path(value) for entry in self.config.comparisons for value in [self.config.value("wcs.initial", entry)]
                 if value not in (None, "header", "columns")}
        read |= {Path(value) for entry in self.config.comparisons if (value := self.config.value("align.pairs", entry))}
        if "recipe" in self.config.combine:
            read.add(Path(self.config.combine["recipe"]))
        found = {path.resolve() for path in read} & {path.resolve() for path in self.results.files(step)}
        if found:
            raise ConfigError(f"{', '.join(sorted(map(str, found)))} is an input of this job, and running the {step} "
                              "step again would remove it: choose another output folder")

    def _note_settings(self, step, entry, notes):
        """Note the settings that changed since the saved results that this step uses, and those they come from."""
        for used in self._used(step, entry):
            if used in self._plan[0] or used in self.outcomes or self.results is None:
                continue
            record = (self.results.done(used) or {}).get(entry.alias)
            pending = [(used, record)] if record else []
            while pending:
                name, record = pending.pop()
                for key, before in record["settings"].items():
                    now = self.config.value(key, entry)
                    if now != before and (key, now) != ("match.coordinates", "auto"):
                        before, now = ("not set" if value is None else value for value in (before, now))
                        text = f"the saved {_NOUNS[name]} was made with {key} = {before} (now {now})"
                        notes.setdefault(text, []).append(entry.name)
                pending += [(name, found) for name in record["upstream"]
                            if (found := (self.results.done(name) or {}).get(entry.alias))]

    def _check_align(self, entry, planned, notes):
        value = self.config.value
        problems = []
        pairs, refine = value("align.pairs", entry), value("align.refine", entry)
        if pairs and refine and value("align.tolerance", entry) is None:
            problems.append("align.tolerance is required to refine the fit of align.pairs")
        if value("align.tolerance", entry) is None and not pairs:
            unit, radius = self._plane_unit(entry), self._auto_radius(entry)
            if radius is None:
                problems.append(f"align.tolerance is required, in the unit of the reference plane ({unit})"
                                + (", unless align.auto = true" if unit in _AUTO_UNITS else ""))
            elif value("align.initial_tolerance", entry) is None and not self._on_disk(entry):
                notes.setdefault(f"align.auto starts from {radius:g} {unit} (align.tolerance is not set)",
                                 []).append(entry.name)
        if value("align.strategy", entry) == "icp" and not pairs:
            problems.append("align.strategy = 'icp' needs an initial model, which a job cannot give yet")
        if self.config.reference.roles.get("spatial", "none") == "none":
            problems.append("the reference has no positions: set roles.ra and roles.dec, or roles.x and roles.y")
        spatial = entry.roles.get("spatial", "none")
        if spatial == "none":
            problems.append("no positions to align: set roles.x and roles.y, or roles.ra and roles.dec")
        if (spatial == "sky" and self.config.reference.roles.get("spatial") == "sky"
                and value("match.radius_arcsec", entry) is None and not pairs):
            problems.append("match.radius_arcsec is required: it finds the starting pairs of two sky catalogs")
        if problems:
            raise _Problems(problems)

    def _check_match(self, entry, planned, notes):
        coordinates = self._coordinates(entry)
        reference = self.config.reference
        problems = []
        placed = sky_columns(entry) or "wcs" in planned or self._was_run("wcs")
        if coordinates == "sky" and not (placed and sky_columns(reference)):
            problems.append("matching on the sky needs RA/Dec in both catalogs; run the align or wcs step first "
                            "for catalogs in other coordinates")
        elif coordinates == "native":
            ours, theirs = column_roles(reference), column_roles(entry)
            if not (ours.x and ours.y and theirs.x and theirs.y):
                problems.append("match.coordinates = 'native' needs roles.x and roles.y in both catalogs")
            elif ours.unit != theirs.unit:
                problems.append("match.coordinates = 'native' needs the same roles.unit in both catalogs")
        elif coordinates == "aligned" and "align" not in planned and "align" not in self.outcomes:
            if self.results is None or self.results.done("align") is None:
                problems.append("match.coordinates = 'aligned' needs the align step")
            elif entry.alias not in self.results.failed("align"):
                self.results.usable("align", entry.alias, self._inputs(entry))
        elif coordinates == "aligned" and "align" not in planned and entry.alias not in self.outcomes["align"]:
            problems.append("not aligned yet")
        elif (coordinates == "sky" and self.results is not None and "wcs" not in planned and self._was_run("wcs")
                and entry.alias not in self.results.failed("wcs")):
            self.results.usable("wcs", entry.alias, self._inputs(entry))
        self._note_settings("match", entry, notes)
        if not problems:
            self._match_radius(entry, self._match_unit(entry, coordinates))
        if problems:
            raise _Problems(problems)

    def _check_wcs(self, entry, planned, notes):
        value, roles = self.config.value, entry.roles
        problems = []
        if value("wcs.pixel_origin", entry) is None:
            problems.append("wcs.pixel_origin is required: 1 for SExtractor and FITS pixels, 0 for numpy and photutils")
        if not (roles.get("x") and roles.get("y")):
            problems.append("the wcs step needs pixel positions: set roles.x and roles.y")
        if sky_columns(self.config.reference) is None:
            problems.append("the wcs step needs a reference with RA/Dec: set roles.ra and roles.dec")
        try:
            start = self._start(entry)
        except AlignmentError as exc:
            problems.append(str(exc).rstrip("."))
        else:
            if start is None and value("wcs.mode", entry) == "refine":
                problems.append("wcs.mode = 'refine', but there is no starting WCS: set wcs.initial, or roles.ra and "
                                "roles.dec")
            elif start is None and value("wcs.tolerance", entry) is None:
                problems.append("wcs.tolerance is required (arcsec) to solve a WCS from pixel positions")
        if problems:
            raise _Problems(problems)

    def _start(self, entry):
        """Starting WCS of a comparison: a WCS, "columns", or None to solve it from the pixels."""
        if self.config.value("wcs.mode", entry) == "solve":
            return None
        initial = self.config.value("wcs.initial", entry)
        start = starting_wcs(entry.path, initial, hdu=entry.read.get("hdu"))
        if start is None or start == "columns":
            has_columns = sky_columns(entry) is not None
            if start == "columns" and not has_columns:
                raise AlignmentError("wcs.initial = 'columns' needs roles.ra and roles.dec")
            start = "columns" if has_columns else None
        return start

    def _check_combine(self, entry, planned, notes):
        link = self.config.value("combine.link")
        if link == "ids":
            unnamed = [e.name for e in (self.config.reference, entry) if e.id_column is None]
            if unnamed:
                raise ConfigError(f"combine.link = 'ids' needs an ID column in every catalog: set id for "
                                  f"{', '.join(unnamed)}")
            return
        if self.config.value("match.policy", entry) == "all" and link == "matching":
            raise ConfigError("match.policy = 'all' gives several counterparts per star, which cannot be combined: "
                              "use unique, greedy or probabilistic")
        step = _LINKS[link]
        if step in planned or (self.results is None and step in self.outcomes):
            return
        if not self._was_run(step):
            raise ConfigError(f"combine.link = {link!r} needs the {step} step")
        if entry.alias not in self.results.failed(step):
            self.results.usable(step, entry.alias, self._inputs(entry))
        self._note_settings("combine", entry, notes)

    def _check_combination(self):
        """The expressions name columns that the catalogs have."""
        with self._performance():
            try:
                empty = {entry.alias: self._empty(entry) for entry in self._combined_order(self.config.comparisons)}
            except CataPackError:
                return  # a catalog that cannot be read is reported, and left out, by the first step
            try:
                self._recipe().inspect(self._unlinked(empty))
            except CombinationError as exc:
                raise ConfigError(f"[combine]: {exc}") from exc

    # -- steps -------------------------------------------------------------------------------

    def align_all(self, *, auto=None, overwrite=None, progress=None, cancel=None):
        """Align every comparison to the reference: {name: Outcome}.

        auto replaces align.auto for every catalog. progress is called as
        progress(outcome, done, total) after each catalog; cancel is a function
        returning True to stop. Raises ConfigError, before any calculation, for
        missing settings or existing results.
        """
        self._auto = None if auto is None else bool(auto)
        try:
            self.check(["align"], overwrite=overwrite)
            return self._align_all(auto, overwrite, progress, cancel)
        finally:
            self._auto = None

    def _align_all(self, auto, overwrite, progress, cancel, earlier=()):
        def align(entry):
            if self._on_disk(entry):
                return self._align_on_disk(entry, auto, cancel)
            reference = self._reference()
            values = self._values("align", entry)
            use_tan = self._use_tan(entry)
            columns, _, _ = spatial_columns(reference)
            tolerance = values["align.tolerance"]
            options = {"tolerance": self._auto_radius(entry) if tolerance is None else tolerance,
                       "unit": plane_unit(reference, columns, use_tan),
                       "workers": self.config.value("performance.workers"), "cancel": cancel}
            options.update({name: values[f"align.{name}"] for name in ("degree", "max_stars", "max_trials", "strategy",
                                                                       "rejection")})
            if values["align.initial_tolerance"] is not None:
                options["initial_tolerance"] = values["align.initial_tolerance"]
            values["align.auto"] = values["align.auto"] if auto is None else bool(auto)
            moving = self._read(entry, whole=True)
            if values["align.pairs"]:
                controls = self._controls.get(entry.alias) or read_pairs(values["align.pairs"], entry.alias, reference, moving)
                pair = align_controls(moving, reference, controls, use_tan=use_tan, degree=values["align.degree"],
                                      refine=values["align.refine"], tolerance=tolerance, cancel=cancel)
            else:
                settings = AlignmentSettings(columns, use_tan, options, self.config.value("match.radius_arcsec", entry),
                                             auto=values["align.auto"], max_degree=values["align.max_degree"])
                pair = align_pair(moving, reference, settings)
            summary = pair.result.summary()
            metrics = {key: summary[key] for key in ("pairs", "degree", "unit", "rms_x", "rms_y", "converged",
                                                     "initialization")}
            if "auto_align" in pair.result.diagnostics:
                metrics["auto_align"] = pair.result.diagnostics["auto_align"]
            metrics["without_position"] = _missing(pair.reference_xy, pair.result.moving_xy)

            def write(folder):
                pair.result.model.save(folder/"model.json")
                pair.result.pairs.to_csv(folder/"pairs.csv", index=False)
                write_catalog(pair.catalog, folder/f"aligned.{self._suffix}")
            return _Work(metrics, values, write, pair)
        return self._each("align", align, overwrite, progress, cancel, earlier)

    def _align_on_disk(self, entry, auto, cancel):
        """The alignment of catalogs larger than the working memory, by the same rules, in blocks."""
        values = self._values("align", entry)
        values["align.auto"] = values["align.auto"] if auto is None else bool(auto)
        moving, reference = self._open(entry), self._open(self.config.reference)
        columns, priority, roles = spatial_columns(moving.source)
        reference_columns, reference_priority, reference_roles = spatial_columns(reference.source)
        for used, problem in (
                (values["align.pairs"], "align.pairs"),
                (values["align.auto"], "align.auto"),
                (values["align.rejection"] != "clip", f"align.rejection = {values['align.rejection']!r}"),
                (values["align.initial_tolerance"] is not None, "align.initial_tolerance"),
                (roles.excluded_priorities() or reference_roles.excluded_priorities(), "roles.priority_exclude"),
                (roles.spatial == "Sky", "Aligning a comparison from its RA/Dec (roles.spatial = 'sky')")):
            if used:
                self._needs_memory(entry, problem)
        use_tan, metrics = self._use_tan(entry), {}

        def write(folder):
            work = folder/"work"
            result = register_sources(
                _Selected(moving), _Selected(reference, _named_columns(self.config.reference)), work,
                moving_columns=columns, reference_columns=reference_columns, reference_sky=use_tan,
                unit=plane_unit(reference.source, reference_columns, use_tan), tolerance=values["align.tolerance"],
                degree=values["align.degree"], strategy=values["align.strategy"], max_stars=values["align.max_stars"],
                max_trials=values["align.max_trials"], moving_priority=priority or None,
                reference_priority=reference_priority or None, workers=self.config.value("performance.workers"),
                cancel=cancel)
            metrics.update({key: result.summary()[key] for key in ("pairs", "degree", "unit", "rms_x", "rms_y",
                                                                   "converged", "initialization")})
            counts = result.matches.summary()
            metrics["without_position"] = [counts["right_without_position"], counts["left_without_position"]]
            (folder/"aligned").mkdir()
            for number, block in enumerate(result.iter_transformed()):
                checkpoint(cancel, folder)
                write_catalog(block, folder/"aligned"/f"part-{number:04d}.{self._suffix}")
            (work/"model.json").rename(folder/"model.json")
            (work/"fit_pairs.csv").rename(folder/"pairs.csv")
            _patiently(remove_tree, work)
        return _Work(metrics, values, write, storage="disk")

    def match_all(self, *, overwrite=None, progress=None, cancel=None):
        """Match every comparison to the reference: {name: Outcome}. See align_all for the options."""
        self.check(["match"], overwrite=overwrite)
        return self._match_all(overwrite, progress, cancel)

    def _match_all(self, overwrite, progress, cancel, earlier=()):
        def match(entry):
            if self._on_disk(entry):
                return self._match_on_disk(entry, cancel)
            reference, values = self._reference(), self._values("match", entry)
            coordinates = self._coordinates(entry)
            unit = self._match_unit(entry, coordinates)
            moving, aligned, upstream = self._read(entry), None, {}
            if coordinates == "sky":
                moving, upstream = self._calibrated(entry, moving)
            if coordinates == "aligned":
                aligned, upstream = self._alignment(entry, moving, reference)
                unit = aligned.result.model.unit
            result = match_pair(reference, moving, coordinates=coordinates, radius=self._match_radius(entry, unit),
                                unit=unit, policy=values["match.policy"], alpha=values["match.false_matches"]/100,
                                aligned=aligned, max_candidates=values["match.max_candidates"],
                                workers=self.config.value("performance.workers"), cancel=cancel)
            metrics = {key: value for key, value in result.summary().items() if key != "config"}
            metrics.update(coordinates=coordinates, unit=unit)
            metrics["without_position"] = [int((side["reason"] == "invalid_coordinates").sum())
                                           for side in (result.unmatched_left, result.unmatched_right)]

            def write(folder):
                result.write(folder, format="txt" if self.config.output["format"] == "txt" else "csv")
            return _Work(metrics, values, write, result, upstream)
        return self._each("match", match, overwrite, progress, cancel, earlier)

    def _match_on_disk(self, entry, cancel):
        """The matching of catalogs larger than the working memory: the same pairs, found in blocks."""
        values, coordinates = self._values("match", entry), self._coordinates(entry)
        unit = self._match_unit(entry, coordinates)
        if coordinates == "aligned":
            unit = self._saved_model(entry)[0].unit
        radius = self._match_radius(entry, unit)
        if values["match.policy"] == "probabilistic":
            self._needs_memory(entry, "match.policy = 'probabilistic'")
        if coordinates == "sky" and self._was_run("wcs"):
            self._needs_memory(entry, "Matching with the positions of the wcs step")
        moving, reference = self._open(entry), self._open(self.config.reference)
        left = _Selected(reference, _named_columns(self.config.reference))
        right, upstream, options = _Selected(moving, _named_columns(entry)), {}, {}
        if coordinates == "sky":
            radius, options = radius*u.arcsec, {"invalid": "exclude"}
        else:
            options = {"invalid": "exclude", "_plane_unit": unit}
            if coordinates == "native":
                ours, theirs = column_roles(self.config.reference), column_roles(entry)
                planar = ((ours.x, ours.y), None), ((theirs.x, theirs.y), None)
            else:
                model, _, upstream = self._saved_model(entry)
                columns = spatial_columns(reference.source)[0]
                if model.reference_plane is not None:
                    columns = ("_catapack_tan_x", "_catapack_tan_y")
                    left = ProjectedSource(left, model.reference_plane, columns)
                planar = (columns, None), (spatial_columns(moving.source)[0], model)
            options["_planar"] = planar
        metrics = {}

        def write(folder):
            work = folder/"work"
            result = crossmatch_to_disk(left, right, work, radius=radius, policy=values["match.policy"],
                                        max_candidates=values["match.max_candidates"],
                                        workers=self.config.value("performance.workers"), cancel=cancel, **options)
            summary = result.summary()
            metrics.update({key: summary[key] for key in ("left_rows", "right_rows", "candidate_pairs",
                                                          "accepted_pairs")}, coordinates=coordinates, unit=unit,
                           without_position=[summary["left_without_position"], summary["right_without_position"]])
            result.write_csv(folder/"matches.csv")
            for file in list(work.iterdir()):
                _patiently(file.rename, folder/file.name)
            _patiently(remove_folder, work)
        return _Work(metrics, values, write, upstream=upstream, storage="disk")

    def _saved_model(self, entry):
        """(model, folder, upstream) of the alignment of this comparison in the results folder."""
        record = self.results.usable("align", entry.alias, self._inputs(entry))
        folder = self.results.folder("align", entry.alias)
        return PlateTransform.load(folder/"model.json"), folder, {"align": record["token"]}

    def wcs_all(self, *, overwrite=None, progress=None, cancel=None):
        """Solve or refine the WCS of every comparison: {name: Outcome}. See align_all for the options.

        A starting WCS is replaced only when its correction is significant and lowers
        the residuals: metrics["status"] is solved, refined, consistent or kept.
        """
        self.check(["wcs"], overwrite=overwrite)
        return self._wcs_all(overwrite, progress, cancel)

    def _wcs_all(self, overwrite, progress, cancel, earlier=()):
        def calibrate(entry):
            if self._on_disk(entry):
                self._needs_memory(entry, "The wcs step")
            reference, values, start = self._reference(), self._values("wcs", entry), self._start(entry)
            moving, roles = self._read(entry, whole=True), column_roles(entry)
            common = {"pixel_origin": values["wcs.pixel_origin"], "moving_columns": (roles.x, roles.y),
                      "sip_degree": values["wcs.sip_degree"], "validation_threshold": values["wcs.validation_threshold"],
                      "workers": self.config.value("performance.workers"), "cancel": cancel}
            if start is None:
                if values["wcs.tolerance"] is None:  # the starting WCS disappeared after check()
                    raise AlignmentError("wcs.tolerance is required (arcsec) to solve a WCS from pixel positions")
                result = solution = solve_wcs(
                    moving, reference, tolerance=values["wcs.tolerance"], strategy=values["wcs.strategy"],
                    max_stars=values["wcs.max_stars"], moving_priority=roles.priority_values(moving),
                    reference_priority=column_roles(self.config.reference).priority_values(reference), **common)
                metrics = {"status": "solved", "pairs": len(solution.pairs)}
                sky = solution.coordinates(moving.table[[roles.x, roles.y]].to_numpy(float, na_value=np.nan))[0]
            else:
                result = refine_wcs(moving, reference, initial=start, radius=values["wcs.refine_radius_arcsec"], **common)
                solution, sky = result.solution, result.sky
                initial = values["wcs.initial"]
                metrics = {"status": result.status, "significance": SIGNIFICANCE,
                           "start": ("columns" if start == "columns" else
                                     "header" if initial in (None, "header") else Path(initial).name)}
                metrics.update({key: getattr(result, key) for key in (
                    "pairs", "p_value", "shift_arcsec", "uncertainty_arcsec", "before_arcsec", "after_arcsec")})
            metrics.update(sip_degree=values["wcs.sip_degree"], accepted=solution.validation["accepted"],
                           holdout_rms_arcsec=solution.validation.get("rms_arcsec"))
            metrics["without_position"] = _missing(np.column_stack(reference.coordinates_deg()), sky)
            message = "" if metrics["status"] != "kept" else (
                f"the starting WCS is kept: a new one fits worse ({result.after_arcsec:.3g} against "
                f"{result.before_arcsec:.3g} arcsec); a distorted field needs wcs.sip_degree")

            def write(folder):
                solution.write(folder/"solution")
                for file in list((folder/"solution").iterdir()):
                    _patiently(file.rename, folder/file.name)
                _patiently(remove_folder, folder/"solution")
                calibrated = _with_sky(moving, sky)
                calibrated.metadata["wcs_step"] = metrics
                write_catalog(calibrated, folder/f"calibrated.{self._suffix}")
            return _Work(metrics, values, write, result, message=message)
        return self._each("wcs", calibrate, overwrite, progress, cancel, earlier)

    def _calibrated(self, entry, moving):
        """(catalog, upstream) with the positions of the wcs step, when it was run; else the catalog as it is."""
        if not self._was_run("wcs"):
            return moving, {}
        if self.results is None:
            result = self.outcomes["wcs"][entry.alias].result
            sky = getattr(result, "sky", None)
            if sky is None:
                roles = column_roles(entry)
                sky = result.coordinates(moving.table[[roles.x, roles.y]].to_numpy(float, na_value=np.nan))[0]
            return _with_sky(moving, sky), {}
        record = self.results.usable("wcs", entry.alias, self._inputs(entry))
        folder = self.results.folder("wcs", entry.alias)
        source = open_catalog(next(p for p in sorted(folder.glob("calibrated.*")) if p.suffix != ".json"))
        table = source.read(columns=list(dict.fromkeys([source.id_column, "ra_wcs", "dec_wcs"]))).table
        return _with_sky(moving, table[["ra_wcs", "dec_wcs"]].to_numpy(float, na_value=np.nan)), {"wcs": record["token"]}

    # -- combination -------------------------------------------------------------------------

    def _recipe(self):
        """CombinationRecipe of [combine], or None when it asks for nothing."""
        extra, value = self.config.combine, self.config.value
        if "recipe" in extra:
            return CombinationRecipe.load(extra["recipe"])[0]
        columns = [{"name": name, "expression": text} for name, text in extra.get("outputs", {}).items()]
        columns += extra.get("columns", [])
        if not columns:
            return None
        return CombinationRecipe(columns, extra.get("selection"), uncertainties=extra.get("uncertainties"),
                                 statistics={name: value(f"combine.{name}") for name in ("space", "sigma", "min_count")},
                                 detail_columns=extra.get("detail_columns", False))

    def _combined_order(self, comparisons):
        """The reference is catalog number 1 of the expressions."""
        return [self.config.reference, *comparisons]

    def _empty(self, entry):
        """The columns and roles of a catalog, without rows."""
        catalog = self._memory.get(entry.alias)
        if catalog is None:
            catalog = next(self._open(entry).source.iter_batches(batch_size=1))
        return catalog.take(slice(0, 0))

    def _unlinked(self, catalogs):
        return AssociationSet(catalogs, pd.DataFrame({alias: np.empty(0, np.int64) for alias in catalogs}),
                              self.config.reference.alias, self.config.value("combine.join"))

    def combine(self, *, overwrite=None, cancel=None):
        """Combine the reference and the comparisons that completed the earlier steps; return the Outcome.

        The columns are those of [combine]. The table has one row per object of the
        reference (or as combine.join says), linked by the pairs of combine.link.
        """
        self.check(["combine"], overwrite=overwrite)
        return self._combine_all(overwrite, cancel)

    def _combine_all(self, overwrite, cancel, earlier=()):
        overwrite = self.config.output["overwrite"] if overwrite is None else overwrite
        started = time.perf_counter()
        outcome = Outcome("combined", "combined", "combine", "done")
        reasons = {e.name: self._failure("combine", e, earlier) for e in self.config.comparisons}
        missing = {name: reason for name, reason in reasons.items() if reason is not None}
        entries = self._combined_order([e for e in self.config.comparisons if e.name not in missing])
        settings, upstream = {p.key: self.config.value(p.key) for p in section("combine")}, {}
        if self.results is not None:
            self.results.begin("combine", overwrite=overwrite)
        with self._performance():
            try:
                if cancel is not None and cancel():
                    raise CancelledError("cancelled before the combination")
                self._combine_entries(outcome, entries, missing, upstream, cancel)
            except CancelledError as exc:
                outcome.status, outcome.message = "cancelled", str(exc)
            except Exception as exc:  # noqa: BLE001 (recorded, as for the other steps)
                outcome.status, outcome.message = "failed", str(exc) or type(exc).__name__
        outcome.seconds = round(time.perf_counter()-started, 3)
        self.outcomes["combine"] = {outcome.alias: outcome}
        if self.results is not None:
            inputs = {}
            for entry in entries:
                try:
                    inputs[entry.name] = self._fingerprint(entry)
                except OSError:  # the file has disappeared: the outcome already says so
                    continue
            self.results.record("combine", outcome.alias, status=outcome.status, message=outcome.message, inputs=inputs,
                                settings=settings, upstream=upstream, storage=outcome.storage, name=outcome.name,
                                metrics=outcome.metrics, seconds=outcome.seconds, excluded=missing,
                                recipe=self._recipe().to_dict())
        return outcome

    def _combine_entries(self, outcome, entries, missing, upstream, cancel):
        why = "; ".join(f"{name}: {reason}" for name, reason in missing.items())
        if len(entries) < 2:
            raise CataPackError(f"no comparison completed the earlier steps ({why})")
        recipe, reference = self._recipe(), entries[0].alias
        if missing and self._uses_numbers(recipe):
            raise CataPackError("the expressions name catalogs by number, and the numbers change without the excluded "
                                f"catalogs ({why}): use their aliases, or remove those catalogs from the job")
        empty = {e.alias: self._empty(e) for e in entries}
        columns = {alias: list(catalog.table) for alias, catalog in empty.items()}
        try:
            needed = recipe.inspect(self._unlinked(empty))
        except CombinationError as exc:
            raise CataPackError(f"{exc} Excluded catalogs: {why}" if missing else str(exc)) from exc
        needed = needed["required_columns"]
        link, join = self.config.value("combine.link"), self.config.value("combine.join")
        pairs = {}
        if link != "ids":
            step = _LINKS[link]
            for entry in entries[1:]:
                pairs[entry.alias] = self._pairs(step, entry)
            if self.results is not None:
                done = self.results.done(step)
                upstream[step] = {alias: done[alias]["token"] for alias in pairs}
        size = 0 if self._memory else sum(estimated_mb(self._open(e), needed[e.alias]) for e in entries)
        if size > resolve_working_memory():
            if link == "ids":
                raise CataPackError("combine.link = 'ids' is not available for catalogs larger than the working memory: "
                                    f"set performance.working_memory_mb = {math.ceil(size)} or more, or change it.")
            outcome.storage = "disk"
            outcome.path = self.results.publish("combine", None, lambda folder: self._combine_on_disk(
                folder, outcome, recipe, entries, needed, columns, pairs, cancel))
        else:
            catalogs = {e.alias: self._memory[e.alias] if self._memory else self._open(e).read(needed[e.alias])
                        for e in entries}
            linked = (AssociationSet.from_ids(catalogs, reference=reference, join=join) if link == "ids" else
                      AssociationSet.from_links(catalogs, pairs, reference=reference, join=join))
            linked.columns = columns
            result = recipe.execute(linked, cancel=cancel)
            outcome.metrics.update(objects=len(result.catalog), columns=[c["name"] for c in recipe.columns],
                                   warnings=result.catalog.metadata["warnings"])
            if self.results is None:
                outcome.result = result
            else:
                def write(folder):
                    result.write(folder/f"combined.{self._suffix}")
                    recipe.save(folder/"recipe.json")
                outcome.path = self.results.publish("combine", None, write)
        outcome.metrics["catalogs"] = [e.name for e in entries]
        if missing:
            outcome.message = f"without {why}"

    def _uses_numbers(self, recipe):
        """True when an expression names catalogs by position in the whole job, as mag_2, mag_[1,3] or NS."""
        try:
            catalogs = {e.alias: self._empty(e) for e in self._combined_order(self.config.comparisons)}
            return recipe.inspect(self._unlinked(catalogs))["uses_catalog_numbers"]
        except CataPackError:  # an excluded catalog cannot be read: judge from the text, cautiously
            return _names_numbers(recipe)

    def _combine_on_disk(self, folder, outcome, recipe, entries, needed, columns, pairs, cancel):
        """The combination of columns larger than the working memory: the same table, in parts."""
        work = folder/"work"
        stores = {e.alias: DiskCatalog.create(_Selected(self._open(e), needed[e.alias]), work/e.alias, cancel=cancel)
                  for e in entries}
        reference = entries[0].alias
        links = {alias: _SavedLinks(rows, stores[reference], stores[alias]) for alias, rows in pairs.items()}
        linked = DiskAssociations.from_matches(stores, links, work/"links", reference=reference,
                                               join=self.config.value("combine.join"), cancel=cancel)
        linked.columns = columns
        (folder/"combined").mkdir()
        rows, warnings = 0, []
        for number, block in enumerate(linked.combine(recipe, cancel=cancel)):
            checkpoint(cancel, folder)
            write_catalog(block, folder/"combined"/f"part-{number:04d}.{self._suffix}")
            rows += len(block)
            warnings = list(dict.fromkeys([*warnings, *block.metadata["warnings"]]))
        outcome.metrics.update(objects=rows, columns=[c["name"] for c in recipe.columns], warnings=warnings)
        recipe.save(folder/"recipe.json")
        _patiently(remove_tree, work)

    def _pairs(self, step, entry):
        """(N, 2) reference and comparison rows found by a step."""
        if self.results is not None:
            self.results.usable(step, entry.alias, self._inputs(entry))
            return self.results.links(step, entry.alias)
        result = self.outcomes[step][entry.alias].result
        table, columns = ((result.matches, ["left_index", "right_index"]) if step == "match" else
                          (result.result.pairs, ["reference_index", "moving_index"]))
        return table[columns].to_numpy(np.int64)

    def _alignment(self, entry, moving, reference):
        """(PairAlignment, upstream) of a comparison, from this project or from the results folder."""
        if self.results is None:
            return self.outcomes["align"][entry.alias].result, {}
        model, folder, upstream = self._saved_model(entry)
        columns, _, _ = spatial_columns(moving)
        if model.reference_plane is not None:
            reference_xy = reference_plane(reference)[0]
        else:
            reference_xy = reference.table[list(spatial_columns(reference)[0])].to_numpy(float, na_value=np.nan)
        saved = _SavedAlignment(model, pd.read_csv(folder/"pairs.csv"),
                                moving.table[list(columns)].to_numpy(float, na_value=np.nan))
        return PairAlignment(saved, transform(moving, model, columns=columns), reference_xy), upstream

    # -- whole job ---------------------------------------------------------------------------

    def run(self, steps=None, *, overwrite=None, progress=None, cancel=None):
        """Run steps (default: those of the configuration) and return a RunSummary.

        Everything is checked before the first step. A catalog that fails a step is left
        out of the later ones. With an output folder, summary.json and
        catapack-run.toml (the job with every value spelled out, which gives the same
        results when run again) are written there. See align_all for the other options.
        """
        if steps is None:
            steps, _ = self.planned_steps()
            notes = self.check(overwrite=overwrite)
        else:
            steps = _steps({"steps": list(steps)})
            notes = self.check(steps, overwrite=overwrite)
        self._running = steps
        previous = self._previous_record()
        run = {"align": lambda *options: self._align_all(None, *options), "match": self._match_all,
               "wcs": self._wcs_all, "combine": self._run_combine}
        outcomes = []
        with self._performance():
            for i, step in enumerate(steps):
                self._plan = steps[:i], steps[i+1:]
                try:
                    outcomes += run[step](overwrite, progress, cancel, steps[:i]).values()
                finally:
                    self._plan = (), ()
        for entry in self.config.catalogs:
            opened = self._opened.get(entry.alias)
            notes += [f"{entry.name}: {note}" for note in (opened.notes if opened else ())]
        notes += position_notes(self.config.reference.name, outcomes)
        directory = None if self.results is None else self.results.directory
        if directory is not None:
            notes += self._write_record(previous)
            if not _is_summary(directory/SUMMARY_FILE):
                notes.append(f"{directory/SUMMARY_FILE} was not written by CataPack: it is kept, and this run has no "
                             f"{SUMMARY_FILE}.")
        summary = RunSummary(outcomes, notes, directory, {**self.job(), "finished": time.time()})
        if directory is not None and _is_summary(directory/SUMMARY_FILE):
            text = json.dumps(summary.to_dict(), indent=2, ensure_ascii=False)
            _replace_text(directory/SUMMARY_FILE, text+"\n")
        return summary

    def _run_combine(self, overwrite, progress, cancel, earlier):
        _started(progress, "combine", 1)
        outcome = self._combine_all(overwrite, cancel, earlier)
        if progress is not None:
            progress(outcome, 1, 1)
        return {outcome.name: outcome}

    def write_config(self, path):
        """Write the job as a configuration file that needs no more proposals: every role and marker is in it."""
        path = Path(path)
        if path.exists():
            raise FileExistsError(path)
        _replace_text(path, self._record_text(path.parent.resolve(), self.config))

    def _record_text(self, base, config, origins=None):
        if self._memory:
            raise ConfigError("Catalogs given from code have no file to name in a configuration.")
        catalogs = []
        with self._performance():
            notes = [f"Working memory: {resolve_working_memory():.0f} MiB."]
        for entry in config.catalogs:
            opened = self._opened.get(entry.alias)
            read, sources = dict(entry.read), dict(entry.origins)
            if opened is not None and opened.null_values:
                before = read.get("null_values") or {}
                read["null_values"] = opened.null_values
                sources.update({f"read.null_values.{column}": "found in the data"
                                for column, values in opened.null_values.items() if values != before.get(column)})
            blocks = [step for step, found in self.outcomes.items()
                      if entry.alias in found and found[entry.alias].storage == "disk"]
            extra = (f"processed in blocks, with the data on disk ({', '.join(blocks)})",) if blocks else ()
            catalogs.append(replace(entry, read=read, origins=sources, notes=(*entry.notes, *extra)))
        config = replace(config, catalogs=tuple(catalogs), steps_given=True, notes=(*config.notes, *notes))
        return format_config(config, base=base, record=True, origins=origins)

    def _saved_steps(self):
        """(steps, out of date): the steps of the folder in the order they were run.

        A step is out of date when what it was made from has changed since, or was done
        again. One whose failures the later steps did not see is left out of both.
        """
        entries = {entry.alias: entry for entry in self.config.comparisons}
        order, steps, stale = self.results.order(), [], []
        done = {step: self.results.done(step) for step in order}

        def current(step, alias, token):
            return step in steps and done[step].get(alias, {}).get("token") == token

        def fresh(step):
            for alias, record in done[step].items():
                if step == "combine":
                    links = [(name, *item) for name, tokens in record["upstream"].items() for item in tokens.items()]
                    named = {entry.name for entry in self.config.catalogs}
                    if ({*record["inputs"], *record["excluded"]} != named or self._recipe() is None
                            or record["recipe"] != json.loads(json.dumps(self._recipe().to_dict()))):
                        return False
                    inputs = {entry.name: self._fingerprint(entry) for entry in self.config.catalogs
                              if entry.name in record["inputs"]}
                elif alias in entries and record["status"] == "done":
                    links = [(name, alias, token) for name, token in record["upstream"].items()]
                    inputs = self._inputs(entries[alias])
                else:
                    continue
                if record["inputs"] != inputs or not all(current(*link) for link in links):
                    return False
            return True
        for step in order:
            (steps if fresh(step) else stale).append(step)

        def completed(step):
            if step == "combine":
                return {alias for alias, e in entries.items() if e.name in done[step]["combined"]["inputs"]}
            return {alias for alias, record in done[step].items() if record["status"] == "done"}
        steps = [step for i, step in enumerate(steps)
                 if not any(set(self.results.failed(step)) & completed(later) for later in steps[i+1:])]
        return steps, stale

    def _as_run(self, steps):
        """(configuration, origins) with the settings that the saved results of these steps were made with."""
        config, comparisons = self.config, self.config.comparisons
        records = {step: self.results.done(step) for step in steps}
        settings, overrides, origins = dict(config.settings), dict(config.overrides), {}
        own = {entry.alias: (dict(entry.settings), dict(entry.origins)) for entry in config.catalogs}
        for key in [p.key for step in steps for p in section(step)]:
            step = key.partition(".")[0]
            used = {}
            for entry in comparisons:
                record = records[step].get("combined" if step == "combine" else entry.alias)
                used[entry.alias] = (record["settings"] if record else {}).get(key, config.value(key, entry))
            if all(used[entry.alias] == config.value(key, entry) for entry in comparisons):
                continue
            overrides.pop(key, None)
            settings.pop(key, None)
            origins[key] = "as run"
            values = list(used.values())
            common = None if None in values else max(values, key=values.count)
            if common is not None:
                settings[key] = common
            for alias, value in used.items():
                own[alias][0].pop(key, None)
                if value != common:
                    own[alias][0][key], own[alias][1][key] = value, "as run"
        catalogs = tuple(replace(entry, settings=own[entry.alias][0], origins=own[entry.alias][1])
                         for entry in config.catalogs)
        return replace(config, steps=tuple(steps), settings=settings, overrides=overrides, catalogs=catalogs), origins

    def _previous_record(self):
        """The catalog files of the record left by an earlier run in the results folder, or None."""
        if self.results is None:
            return None
        path = self.results.directory/RECORD_FILE
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            return {(path.parent/c["file"]).resolve() for c in raw["catalog"]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_record(self, previous):
        """Write catapack-run.toml in the results folder; return notes."""
        if self._memory:
            return []
        path, notes = self.results.directory/RECORD_FILE, []
        if previous is not None:
            before, now = previous, {entry.path.resolve() for entry in self.config.catalogs}
            changes = [f"{word} {_relative(file, self.config.path.parent)}" for word, files in (
                ("added", now-before), ("removed", before-now)) for file in sorted(files)]
            if changes:
                counts = ", ".join(f"{len(files)} {word}" for word, files in (("added", now-before),
                                                                              ("removed", before-now)) if files)
                notes.append(f"The catalogs changed since the previous run in this folder: {counts}. Files: {', '.join(changes)}.")
        steps, stale = self._saved_steps()
        if stale:
            notes.append(f"The results of {', '.join(stale)} in this folder are out of date (they come from earlier "
                         f"results, files or settings): run them again. {RECORD_FILE} leaves them out.")
        before = path.read_text(encoding="utf-8", errors="replace") if path.exists() else None
        if before is not None and not before.startswith(_RECORD_START):
            return [*notes, f"{path} was not written by CataPack: it is kept, and this run has no {RECORD_FILE}."]
        config, origins = self._as_run(steps)
        text = self._record_text(path.parent, config, origins)
        if path.resolve() == self.config.path and tomllib.loads(before) == tomllib.loads(text):
            return notes  # the job run is this record: keep its comments
        _replace_text(path, text)
        return notes

    # -- the loop over the comparisons -------------------------------------------------------

    @property
    def _suffix(self):
        fmt = self.config.output["format"]
        return _SUFFIX.get(fmt, fmt)

    def _status(self, step, entry):
        """(status, message) of a step for one catalog, from this object or from the results folder."""
        if step in self.outcomes:
            outcome = self.outcomes[step].get(entry.alias)
            return (outcome.status, outcome.message) if outcome else ("done", "")
        record = (self.results.done(step) or {}).get(entry.alias) if self.results is not None else None
        return (record["status"], record["message"]) if record else ("done", "")

    def _failure(self, step, entry, earlier):
        """Why this catalog is left out of a step, or None: an earlier step that it needs did not complete.

        A failed alignment counts always, also when this step does not use its positions.
        """
        steps = {*self._used(step, entry), *earlier}
        if step != "align" and self._was_run("align") and self._status("align", entry)[0] == "failed":
            steps.add("align")
        for name in STEPS:
            if name not in steps:
                continue
            status, message = self._status(name, entry)
            if status == "excluded":  # its message already names the step that failed
                return message
            if status != "done":
                return f"{_NOUNS[name]} {status}: {message}"
        return None

    def _each(self, step, job, overwrite, progress, cancel, earlier):
        """Run job(entry) for every comparison; failures are recorded, not fatal."""
        with self._performance():
            self._check_reference()
            return self._loop(step, job, overwrite, progress, cancel, earlier)

    def _check_reference(self):
        """A wrong reference stops the job, before anything is replaced."""
        if not self._memory:
            try:
                if estimated_mb(self._open(self.config.reference)) > resolve_working_memory():
                    return  # read in blocks, with each comparison
            except CataPackError as exc:
                raise ConfigError(f"Reference catalog: {exc}") from exc
        self._reference()

    def _loop(self, step, job, overwrite, progress, cancel, earlier):
        overwrite = self.config.output["overwrite"] if overwrite is None else overwrite
        if self.results is not None:
            self.results.begin(step, overwrite=overwrite)
        self.outcomes.pop(step, None)  # the steps are kept in the order they were run
        outcomes = self.outcomes[step] = {}
        entries = self.config.comparisons
        _started(progress, step, len(entries))
        for i, entry in enumerate(entries, 1):
            started = time.perf_counter()
            outcome = Outcome(entry.name, entry.alias, step, "done")
            settings, upstream, work = self._values(step, entry), {}, None
            reason = self._failure(step, entry, earlier)
            try:
                if reason is not None:
                    outcome.status, outcome.message = "excluded", reason
                elif cancel is not None and cancel():
                    raise CancelledError("cancelled before this catalog")
                else:
                    outcome.storage = "disk" if self._on_disk(entry) else "memory"
                    work = job(entry)
                    settings, upstream = work.settings, work.upstream
                    if self.results is None:
                        outcome.result = work.result
                    else:
                        outcome.path = self.results.publish(step, entry.alias, work.write)
                    outcome.metrics, outcome.message = work.metrics, work.message
            except CancelledError as exc:
                outcome.status, outcome.message, outcome.error = "cancelled", str(exc), exc
            except Exception as exc:  # noqa: BLE001 (recorded for this catalog; the others go on)
                outcome.status, outcome.message, outcome.error = "failed", str(exc) or type(exc).__name__, exc
            outcome.seconds = round(time.perf_counter()-started, 3)
            outcomes[entry.alias] = outcome
            outcome.settings = settings
            if self.results is not None:
                self._record(outcome, entry, settings, upstream)
            if progress is not None:
                progress(outcome, i, len(entries))
        return {outcome.name: outcome for outcome in outcomes.values()}

    def _record(self, outcome, entry, settings, upstream):
        try:
            inputs = self._inputs(entry)
        except OSError:  # the file has disappeared: the outcome already says so
            inputs = {}
        self.results.record(outcome.step, outcome.alias, status=outcome.status, message=outcome.message,
                            inputs=inputs, settings=settings, upstream=upstream, storage=outcome.storage,
                            name=outcome.name, metrics=outcome.metrics, seconds=outcome.seconds)


def _started(progress, step, total):
    """A progress object may also have started(step, total), called before the first catalog of a step."""
    if hasattr(progress, "started"):
        progress.started(step, total)


def _missing(*positions):
    """Number of rows without a position in each array."""
    return [int((~np.isfinite(xy).all(axis=1)).sum()) for xy in positions]


def _is_summary(path):
    """True when this summary.json was written by CataPack, or does not exist."""
    if not path.exists():
        return True
    try:
        return {"ok", "directory", "notes", "outcomes"} <= set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return False


def _replace_text(path, text):
    """Write a text file at once: an interruption leaves the earlier one."""
    temporary = path.with_name(f".{path.name}.writing")
    try:
        temporary.write_bytes(text.encode())
        _patiently(os.replace, temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class _Problems(ConfigError):
    """Several problems of one catalog."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


def _collect(problems, name, check, *args, **options):
    """Run one check; add its problems to {text: [catalog names]}."""
    try:
        check(*args, **options)
    except ConfigError as exc:
        for text in getattr(exc, "problems", [str(exc)]):
            names = problems.setdefault(text, [])
            if name is not None:
                names.append(name)


def _with_names(text, names, limit=6):
    if not names or all(name in text for name in names):
        return text
    more = f" and {len(names)-limit} more" if len(names) > limit else ""
    return f"{text.rstrip('.')}: {', '.join(names[:limit])}{more}"


def _names_numbers(recipe):
    """True when an expression may name catalogs by position."""
    if re.search(r"(?<![\w.])\d", recipe.selection or ""):
        return True
    texts = [recipe.selection or ""]
    for column in recipe.columns:
        photometry = column.get("photometry", {})
        texts += [column.get("expression", ""), *photometry.get("values", []), *(photometry.get("errors") or [])]
    return any(re.search(r"_\[[0-9,\-]+\]|_\d+\b|\bNS\b", text) for text in texts)


def _with_sky(catalog, sky):
    """A copy of the catalog with ra_wcs/dec_wcs (degrees, ICRS) as its sky positions."""
    if {"ra_wcs", "dec_wcs"} & set(catalog.table):
        raise CatalogError("the catalog already has columns named ra_wcs or dec_wcs: rename them")
    epoch = catalog.sky.epoch if catalog.sky else None
    return Catalog(catalog.table.assign(ra_wcs=sky[:, 0], dec_wcs=sky[:, 1]), catalog.id_column,
                   SkyColumns("ra_wcs", "dec_wcs", "icrs", epoch=epoch), catalog.source_id, catalog.source_rows,
                   dict(catalog.metadata))


def _named_columns(entry):
    """Columns that the roles of a catalog name (the sky columns are always read)."""
    roles = column_roles(entry)
    return [c for c in (roles.x, roles.y, roles.magnitude, roles.error, roles.priority, roles.pos_err_a,
                        roles.pos_err_b, roles.pos_err_c) if c]


def catalog_roles(catalog, saved):
    """The roles of a loaded catalog as in a configuration file; saved is the dictionary of its ColumnRoles, or None."""
    roles = {}
    if saved is not None:
        for key, value in saved.items():
            if value and key.startswith("pos_err_"):
                roles.setdefault("pos_err", {})[key[8:]] = value
            elif value:
                roles[key] = value.lower() if key == "spatial" else value
        if not saved.get("pos_err_form"):
            roles.pop("pos_err", None)
    sky = catalog.sky
    if sky is not None:
        roles.update(ra=sky.ra, dec=sky.dec, ra_unit=sky.ra_unit, dec_unit=sky.dec_unit)
        if sky.epoch:
            roles["epoch"] = sky.epoch
    return roles


def _memory_entry(name, catalog, given, is_reference):
    """(CatalogEntry, copy of the catalog carrying its roles) for a catalog given from code."""
    given = _roles(dict(given), f"roles of {name!r}")
    saved, sky = catalog.metadata.get("gui_column_roles"), catalog.sky
    roles = catalog_roles(catalog, saved)
    columns = [c for c in catalog.table if not str(c).startswith("_catapack") and c != catalog.id_column]
    roles.update(given)
    if saved is None:
        proposed = proposed_roles(columns, roles)
        roles.update({k: v for k, v in proposed.items() if sky is not None or k not in ("ra", "dec")})
    if "spatial" not in given and (saved is None or {"x", "y", "ra", "dec"} & set(given)):
        roles["spatial"] = default_spatial(roles)
    entry = CatalogEntry(name, _alias(name), None, is_reference,
                         None if catalog.metadata.get("generated_id") else catalog.id_column, {}, roles, {}, {})
    try:
        prepared = catalog.with_columns(sky=sky_columns(entry))
        assigned: ColumnRoles = column_roles(entry).validate(prepared)
    except CatalogError as exc:
        raise CatalogError(f"{name}: {exc}") from exc
    prepared.metadata["gui_column_roles"] = asdict(assigned)
    return replace(entry, find_null_values=False), prepared
