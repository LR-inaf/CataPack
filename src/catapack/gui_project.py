"""The session of the desktop client as a job: Align all, Match all and catapack run use one engine.

The fields of the pages are the values of the whole job. A catalog can have its own
values (CatalogEntry.source["settings"], from an opened job file), which win over the fields.
"""
from __future__ import annotations

import io
import json
import os
import re
import tkinter as tk
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from astropy import units as u

from .alignment import AlignmentError
from .combination import CombinationRecipe
from .config import CatalogEntry as JobCatalog
from .config import Config, _alias, _output, _read_toml, load_config
from .config_schema import ConfigError
from .config_text import SESSION_START, format_session
from .errors import CancelledError, CatalogError
from .gui_log import log
from .gui_roles import ColumnRoles
from .loading import expected_mb, open_entry
from .manual import ControlPairs
from .pairing import PairAlignment, plane_unit, read_pairs, spatial_columns, write_pairs
from .parameters import default, field_text, parameter, section
from .project import Outcome, Project, _replace_text, catalog_roles
from .report import position_notes, totals
from .resources import available_memory_mb

#: Parameters of the fields of the Alignment and Matching pages (the two radii are read by match_values).
FIELDS = {"align.tolerance": "tolerance", "align.initial_tolerance": "initial_tolerance", "align.degree": "degree",
          "align.max_stars": "sample", "align.strategy": "strategy", "align.rejection": "rejection",
          "align.max_degree": "auto_max_degree", "match.policy": "policy", "match.false_matches": "false_rate"}
MATCH_RADII = {"arcsec": "0.3", "pixel": "1.0"}  # default search radius per distance unit
_DRAWN = " (not fitted)"  # pairs drawn after the fit, beside those it used
LINKS = {"Matching": "matching", "Alignment": "alignment", "Explicit IDs": "ids"}
COORDINATES = {"Auto": "auto", "Original sky": "sky", "Aligned plane": "aligned", "Native plane": "native"}
_CAPTIONS = {"align.pairs": "control pairs", "align.tolerance": "fit tolerance", "align.max_stars": "sample stars",
             "align.strategy": "initialization", "align.rejection": "outlier rejection",
             "match.radius_arcsec": "radius [arcsec]", "match.false_matches": "false matches [%]"}


def _checked(key, text, caption=None):
    try:
        return parameter(key).validate(str(text).strip())
    except ValueError as exc:
        raise ConfigError(f"{caption or _caption(key).capitalize()}: {str(exc).replace(f'{key} = ', '')}") from None


def _caption(key):
    return _CAPTIONS.get(key, key.partition(".")[2].replace("_", " "))


def _in_the_window(text):
    """A problem found by the engine, in the words of the window instead of those of a job file."""
    text = re.sub(r"set roles\.x and roles\.y, or roles\.ra and roles\.dec|set roles\.ra and roles\.dec, or "
                  r"roles\.x and roles\.y", "assign RA/Dec or X/Y in Catalogs → Column roles", text)
    text = text.replace("roles.x and roles.y", "X/Y in Column roles").replace("roles.unit", "plane unit")
    return text.replace("run the align or wcs step first for catalogs in other coordinates",
                        "align catalogs in other coordinates first")


# -- the session as a configuration -------------------------------------------------------------

def plane_radius(app, unit):
    """The Matching radius remembered for a unit, or 0.3 arcsec (1 for other units) when none was typed."""
    text = app.fields["radius"].get() if app.match_unit.get() == unit else app.match_radii.get(unit)
    if text is None:
        try:
            return float((.3*u.arcsec).to_value(u.Unit(unit)))
        except (ValueError, u.UnitConversionError):
            return 1.
    return _checked("match.radius", text, f"Radius [{unit}]")


def field_values(app):
    """The values of the fields, as parameters of a job; ConfigError names the field that is wrong."""
    policies = {app.fields["policy"].get(), *(e.source.get("settings", {}).get("match.policy") for e in app.comparisons)}
    values = {key: _checked(key, app.fields[field].get()) for key, field in FIELDS.items()
              if key != "match.false_matches" or "probabilistic" in policies}
    values["match.coordinates"] = COORDINATES[app.match_mode.get()]
    values["match.radius_arcsec"] = _checked("match.radius_arcsec", app.angular_match_radius())
    reference = ColumnRoles.from_catalog(app.left)
    unit = reference.unit
    if reference.spatial == "Sky":
        values["align.tangent_plane"] = bool(app.tan.get())
        if values["match.coordinates"] != "native":
            unit = plane_unit(app.left, spatial_columns(app.left)[0], app.tan.get())
    if unit != "arcsec":
        values["match.unit"], values["match.radius"] = unit, plane_radius(app, unit)
    return values


@dataclass
class Session:
    """The job file behind the window, and what it says that no field shows."""

    #: File opened or saved last.
    path: Path | None = None
    #: The file of control pairs that it names.
    pairs: Path | None = None
    #: What was in it (saved_state), to know when something has changed.
    state: tuple | None = None
    #: Values without a field: align.auto, align.max_trials, wcs.*, performance.*, ...
    settings: dict = field(default_factory=dict)
    steps: tuple = ()
    output: dict | None = None
    verbosity: int = 1
    #: (path, content) of the recipe that [combine] names.
    recipe: tuple | None = None


def _job_catalog(name, alias, source, catalog, reference):
    path = source.get("path")
    read = {k: v for k, v in source.get("options", {}).items() if k not in ("id_column", "sky")}
    if markers := catalog.metadata.get("null_values"):
        read["null_values"] = {c: [v if isinstance(v, str) else float(v) for v in values] for c, values in markers.items()}
    return JobCatalog(name, alias, Path(path) if path else None, reference,
                      None if catalog.metadata.get("generated_id") else catalog.id_column, read,
                      catalog_roles(catalog, asdict(ColumnRoles.from_catalog(catalog))),
                      {} if reference else dict(source.get("settings", {})), {}, find_null_values=False)


def session_config(app, path=None):
    """The configuration of the current session; ConfigError for a field with a wrong value."""
    catalogs = []
    for i, (alias, (name, entry, catalog)) in enumerate(app.combinations.session_aliases().items()):
        source = app.reference_source if i == 0 else entry.source if entry is not None else {}
        catalogs.append(_job_catalog(name, alias, source, catalog, i == 0))
    path = Path.cwd()/"session" if path is None else Path(path)
    return Config(path, ("align", "match"), _output({}, path.parent), {**app.session.settings, **field_values(app)}, {}, {},
                  tuple(catalogs), steps_given=False)


def session_project(app, *, only=None, overrides=None):
    """The engine on the loaded catalogs, with the alignments they have; only limits it to one comparison (its alias)."""
    app._stash_active()
    config, rows = session_config(app), app.combinations.session_aliases()
    aligned, pairs = {}, {}
    for alias, (_, entry, _) in list(rows.items())[1:]:
        state = app if entry is None else entry
        if entry is not None and entry.align_error:
            aligned[alias] = entry.align_error
        if entry is not None and "pairs" in entry.source:
            pairs[alias] = entry.source["pairs"]
        if not (entry is not None and entry.align_error) and state.alignment is not None and state.transformed is not None:
            aligned[alias] = PairAlignment(state.alignment, state.transformed, state.alignment_reference_xy)
    entries = []
    for job in config.catalogs:
        if not job.reference and only is not None and job.alias != only:
            continue
        if (not job.reference and job.alias not in aligned
                and config.value("match.coordinates", job) == "auto"):  # Auto is decided for each catalog
            job = replace(job, settings={**job.settings, "match.coordinates": "sky"})
        elif isinstance(aligned.get(job.alias), PairAlignment):
            job = replace(job, settings={**_plane_values(app, config, job, aligned[job.alias].result), **job.settings})
        entries.append(job)
    config = replace(config, catalogs=tuple(entries), overrides=dict(overrides or {}))
    names = {job.alias for job in entries}
    return Project.from_loaded(config, {a: rows[a][2] for a in names}, aligned={a: v for a, v in aligned.items() if a in names},
                               pairs=pairs)


def _plane_values(app, config, job, alignment):
    """The radius of the Matching page in the unit of the plane in which a catalog was aligned."""
    unit = alignment.model.unit
    if unit == "arcsec" or "match.radius" in job.settings or config.value("match.coordinates", job) not in ("auto", "aligned"):
        return {}
    return {"match.unit": unit, "match.radius": plane_radius(app, unit)}


def ready(project, step):
    """(project of the catalogs that can do this step, {alias: what is wrong} for the others)."""
    general, single = project.problems([step])
    if step != "align":  # a failed alignment is reported as such, whatever else is wrong
        for alias, outcome in project.outcomes.get("align", {}).items():
            if outcome.status == "failed":
                single.pop(alias, None)
    if general:
        raise ConfigError(_in_the_window(general[0]))
    if single:
        kept = tuple(c for c in project.config.catalogs if c.alias not in single)
        memory = project._memory
        given = {a: o.message if o.status == "failed" else o.result for a, o in project.outcomes.get("align", {}).items()
                 if a not in single}
        project = Project.from_loaded(replace(project.config, catalogs=kept), memory, aligned=given, pairs=project._controls)
    return project, {alias: _in_the_window("; ".join(texts)) for alias, texts in single.items()}


# -- one step on every catalog -------------------------------------------------------------------

def run_step(project, step, *, auto=None, progress=None, cancel=None):
    """{alias: Outcome} of a step."""
    if step == "align":
        project.align_all(auto=auto, progress=progress, cancel=cancel)
    else:
        project.match_all(progress=progress, cancel=cancel)
    return dict(project.outcomes[step])


def store(entry, outcome, reference):
    """Keep the result of a step in the session entry of its catalog."""
    step, pair = outcome.step, outcome.result
    entry.error = None
    entry.used = {**{k: v for k, v in entry.used.items() if not k.startswith(f"{step}.")}, **outcome.settings}
    if step == "match":
        entry.result = pair
        return
    if entry.result is not None and entry.result.config.get("context", {}).get("frame") == "aligned":
        entry.result = None
        entry.used = {k: v for k, v in entry.used.items() if not k.startswith("match.")}
    entry.align_error = None
    entry.alignment, entry.transformed, entry.alignment_reference_xy = pair.result, pair.catalog, pair.reference_xy
    entry.last_fit_specs, entry.alignment_reference_spec = None, plot_reference(pair, reference)
    if pair.catalog.sky and pair.catalog.sky.ra == "ra_aligned":
        pair.catalog.metadata["units"] = {**pair.catalog.metadata.get("units", {}), "ra_aligned": "deg", "dec_aligned": "deg"}


def plot_reference(pair, reference):
    """How the plots show the reference catalog of an alignment."""
    model = pair.result.model
    manual = (pair.catalog.metadata.get("manual_alignment") or {}).get("views", {}).get("left")
    if manual:
        return manual
    return {"mode": "TAN" if model.reference_plane is not None else "Columns", "columns": list(spatial_columns(reference)[0]),
            "unit": model.unit}


def left_out(entry, step, outcome):
    """Mark a catalog that did not complete a step: it has no results of that step, nor of the later ones."""
    excluded = outcome.status == "excluded"
    entry.error = f"{'Align' if step == 'align' else 'Match'}: {'left out, ' if excluded else ''}{outcome.message}"
    entry.result = None
    if not excluded:  # the settings that failed: a saved session fails in the same way
        entry.used = {**{k: v for k, v in entry.used.items() if k.startswith("align.")}, **outcome.settings}
    if step == "align":
        entry.clear_results()
        entry.used = dict(outcome.settings)
        entry.align_error = outcome.message
        entry.error = f"Align: {outcome.message}"


def run_all(app, step, *, auto=None):
    """Align all, Auto-align all or Match all: the step of catapack run on the loaded catalogs."""
    title = "Match all" if step == "match" else "Auto-align all" if auto else "Align all"
    try:
        whole = session_project(app)
        project, problems = ready(whole, step)
    except ValueError as exc:
        app.last_error = str(exc)
        app.status.set(str(exc))
        return
    entries = {alias: row[1] for alias, row in app.combinations.session_aliases().items() if row[1] is not None}
    names = {job.alias: job.name for job in whole.config.comparisons}
    cancel, events = app.cancel_event.is_set, app.events

    def progress(outcome, done, total):
        events.put(("progress", None, f"{title}: {done} of {total} · {outcome.name}: {outcome.status}"))
        if outcome.error is not None and not isinstance(outcome.error, CancelledError):
            log.info("%s failed for %s: %s", title, outcome.name, outcome.error)

    def operation():
        found = run_step(project, step, auto=auto, progress=progress, cancel=cancel) if project.config.comparisons else {}
        found.update({alias: Outcome(names[alias], alias, step, "failed", text) for alias, text in problems.items()})
        return [found[alias] for alias in names]

    def accept(outcomes):
        for outcome in outcomes:
            entry = entries[outcome.alias]
            if outcome.status == "done":
                store(entry, outcome, app.left)
            elif outcome.status != "cancelled":  # a cancelled catalog keeps what it had
                left_out(entry, step, outcome)
        done, cancelled = (sum(o.status == status for o in outcomes) for status in ("done", "cancelled"))
        failed = [f"{o.name}: {o.message}" for o in outcomes if o.status in ("failed", "excluded")]
        summary = f"{title}: {done}/{len(outcomes)} catalogs completed"
        if failed:
            summary += (f" · {len(failed)} failed or left out (marked in the sidebar): " + "; ".join(failed[:3])
                        + (" …" if len(failed) > 3 else ""))
        if cancelled:
            summary += f" · {cancelled} cancelled"
        app.show_active_entry()
        info, active = (app.align_info, "alignment") if step == "align" else (app.match_info, "result")
        lines = [f"{title}: {line}" if i == 0 else line for i, line in enumerate(totals(outcomes))]
        lines += [f"Failed or left out: {'; '.join(failed)}"] if failed else []
        lines += [f"Note: {note}" for note in position_notes(app.reference_name, outcomes)]
        if getattr(app, active) is not None:
            lines.append(f"Selected, {app.comparisons[app.active].name}: {info.get()}")
        info.set("\n".join(lines))
        app.catalog_list.refresh()
        app.status.set(summary)
        if failed:
            app.last_error = summary
    app._start(f"{title}…", operation, accept)


def run_one(app, name, step, accept, *, auto=None, overrides=None, finish=None):
    """One step on the selected comparison; accept(outcome) shows it. An error is reported by the window."""
    alias = list(app.combinations.session_aliases())[app.active+1]
    try:
        project, problems = ready(session_project(app, only=alias, overrides=overrides), step)
    except ValueError as exc:
        app.last_error = str(exc)
        app.status.set(str(exc))
        return
    if problems:
        app._guard(False, problems[alias][0].upper()+problems[alias][1:])
        return
    cancel, app.failed_settings = app.cancel_event.is_set, None

    def operation():
        outcome = run_step(project, step, auto=auto, cancel=cancel)[alias]
        app.failed_settings = outcome.settings
        if outcome.status == "excluded":
            raise ConfigError(outcome.message)
        if outcome.status != "done":
            raise outcome.error
        return outcome if finish is None else (outcome, finish(outcome))
    app._start(name, operation, accept)


def without_position(app, outcome):
    """' · Note: ...' on the rows without a position of the two catalogs, or ''."""
    notes = position_notes(app.reference_name or "Reference", [outcome])
    return f" · Note: {'; '.join(notes)}" if notes else ""


# -- values of one catalog -------------------------------------------------------------------------

class OwnValues:
    """The line of a page on the values that the selected catalog has of its own, with a button to drop them."""

    def __init__(self, app, parent, step, before):
        self.app, self.step, self.before = app, step, before
        self.text = tk.StringVar()
        self.frame = ttk.Frame(parent)
        ttk.Label(self.frame, textvariable=self.text, wraplength=820).pack(side="left")
        app._button(self.frame, "Use the values above", self.drop).pack(side="left", padx=(10, 0))

    def _own(self):
        app = self.app
        return app.comparisons[app.active].source.get("settings", {}) if app.comparisons else {}

    def refresh(self):
        own = {k: v for k, v in self._own().items() if k.startswith(f"{self.step}.")}
        parts = [_caption(k)+(f" from {Path(v).name}" if k == "align.pairs" else f" {'none' if v is None else v}")
                 for k, v in own.items()]
        self.text.set(f"This catalog has its own values, used instead of those above: {', '.join(parts)}." if own else "")
        if own:
            self.frame.pack(anchor="w", pady=(0, 6), before=self.before)
        else:
            self.frame.pack_forget()

    def drop(self):
        entry = self.app.comparisons[self.app.active]
        kept = {k: v for k, v in entry.source.get("settings", {}).items() if not k.startswith(f"{self.step}.")}
        entry.source = {**entry.source, "settings": kept}
        self.refresh()
        self.app.status.set(f"{entry.name} now uses the values of the fields. "
                            f"{'Align' if self.step == 'align' else 'Match'} it again to apply them.")


# -- saving ------------------------------------------------------------------------------------------

def _used_pairs(entry, reference):
    """The control pairs behind the alignment of a catalog, or those it is to be aligned from; None without."""
    if entry.alignment is None:
        tried = entry.used.get("align.pairs")
        if isinstance(tried, ControlPairs):
            return tried
        return entry.source.get("pairs") if "align.pairs" in entry.source.get("settings", {}) else None
    manual = entry.transformed.metadata.get("manual_alignment")
    if not manual:
        return None
    rows = [{int(row): i for i, row in enumerate(catalog.source_rows)} for catalog in (reference, entry.catalog)]
    return ControlPairs([(rows[0][p["reference_row"]], rows[1][p["moving_row"]]) for p in manual["control_pairs"]["pairs"]])


def _automatic_coordinates(steps):
    """What match.coordinates = auto compares in a job with these steps."""
    before = steps[:steps.index("match")] if "match" in steps else steps
    last = next((step for step in reversed(before) if step in ("align", "wcs")), None)
    return "aligned" if last == "align" else "sky"


def _values_used(app, config, steps):
    """(general settings, {alias: own settings}): what the results were made with, else the fields and own values.

    A value that all the comparisons share becomes the general one.
    """
    rows = app.combinations.session_aliases()
    entries = {alias: row[1] for alias, row in list(rows.items())[1:]}
    automatic, jobs = _automatic_coordinates(steps), {job.alias: job for job in config.comparisons}
    general, own = dict(config.settings), {}
    keys = [p.key for step in ("align", "match") for p in section(step) if p.key != "align.pairs"]
    for alias, entry in entries.items():
        given = entry.source.get("settings", {})
        plane = _plane_values(app, config, jobs[alias], entry.alignment) if entry.alignment is not None else {}
        values = {**{key: config.value(key) for key in keys}, **plane, **given, **entry.used}
        asked = given.get("match.coordinates", config.value("match.coordinates"))
        if asked == "auto" and (entry.result is None or values["match.coordinates"] == automatic):
            values["match.coordinates"] = "auto"
        own[alias] = values
    for key in keys:
        found = [values[key] for values in own.values()]
        if found and all(value == found[0] for value in found):
            general[key] = found[0]
    return general, {alias: {k: v for k, v in values.items() if k not in keys or v != general.get(k, default(k))}
                     for alias, values in own.items()}


def _combination(app):
    """({[combine] keys}, {combine.* parameters}, notes) of the Combination page."""
    page, notes = app.combinations, []
    if page.bound is not None:
        return {}, {}, ["the combination uses the associations of a recipe: save it with Save recipe"]
    if page.extra_catalogs:
        notes.append(f"catalogs added only in Combination are not in the session: {', '.join(page.extra_catalogs)}")
    settings = {"combine.join": page.join.get(), "combine.link": LINKS[page.link_mode.get()]}
    if not page.specs:
        return {}, settings, notes
    recipe = page.recipe()
    if app.session.recipe is not None and recipe.to_dict() == app.session.recipe[1]:
        return {"recipe": app.session.recipe[0]}, settings, notes
    def plain(options):
        return {k: v for k, v in options.items() if v is not None}
    columns = []
    for column in recipe.columns:
        column = dict(column)
        if "photometry" in column:
            column["photometry"] = plain(column["photometry"])
        else:
            column["statistics"] = plain({**recipe.statistics, **column.get("statistics", {})})
        columns.append(column)
    general = plain({k: v for k, v in recipe.statistics.items() if v != default(f"combine.{k}")})
    if general and recipe.selection:  # they also apply to the averages in the filter of the objects
        if "sigma" in general and any("sigma" not in c.get("statistics", {"sigma": 0}) for c in columns):
            notes.append(f"the clipping at {general.pop('sigma'):g} sigma of the averages in the object filter is not saved")
        settings.update({f"combine.{k}": v for k, v in general.items()})
    def names_extra(text):
        return any(re.search(rf"(?<![\w.]){re.escape(alias)}\.", text) for alias in page.extra_catalogs)
    selection = recipe.selection
    if dropped := [f"column {c['name']}" for c in columns if names_extra(json.dumps(c, ensure_ascii=False))]:
        columns = [c for c in columns if f"column {c['name']}" not in dropped]
    if selection and names_extra(selection):
        dropped, selection = [*dropped, "the object filter"], None
    if dropped:
        notes.append(f"left out because they use those catalogs: {', '.join(dropped)}")
    if not columns:
        return {}, settings, notes
    table = {"columns": columns, "selection": selection, "uncertainties": recipe.uncertainties,
             "detail_columns": recipe.detail_columns}
    return {k: v for k, v in table.items() if v}, settings, notes


def _job_aliases(app, letters):
    """{alias in the window: alias in the file}: the letters only when expressions use them, else from the file names."""
    rows = app.combinations.session_aliases()
    sources = [app.reference_source, *(row[1].source for row in list(rows.values())[1:])]
    found = [alias if letters else source.get("alias") or _alias(Path(source["path"]).stem)
             for alias, source in zip(rows, sources)]
    return dict(zip(rows, rows if len({a.casefold() for a in found}) < len(found) else found))


def _steps(app, combine):
    """The steps of the opened job and those done in the window, in the order in which they are run."""
    entries = app.comparisons
    done = [step for step, ran in (("align", any(e.alignment is not None or e.align_error for e in entries)),
                                   ("match", any(e.result is not None for e in entries))) if ran]
    if not app.session.steps and not done:
        done = ["align", "match"]
    steps = [step for step in app.session.steps if step != "combine"]
    if "match" in done and "match" not in steps:
        steps.append("match")
    if "align" in done and "align" not in steps:
        steps.insert(0, "align")
    return [*steps, "combine"] if combine else steps


def session_files(app, path, *, view=True):
    """(text of the session file, text of its control pairs or "", notes); ConfigError when it cannot be saved."""
    app._stash_active()
    path = Path(path)
    config = session_config(app, path)
    if not app.comparisons:
        raise ConfigError("Add a reference and at least one comparison catalog first.")
    missing = [c.name for c in config.catalogs if c.path is None]
    if missing:
        raise ConfigError(f"{', '.join(missing)} was not read from a file: export it (File → Export) and add the file first.")
    files = {}
    for c in config.catalogs:
        files.setdefault(os.path.normcase(str(c.path.resolve())), []).append(c.name)
    if twice := [" and ".join(names) for names in files.values() if len(names) > 1]:
        raise ConfigError(f"{'; '.join(twice)} come from the same file, and a job file can name each file only once. "
                          "Export one of them (File → Export) and add the exported file instead.")
    combine, more, notes = _combination(app)
    steps = _steps(app, combine)
    general, own = _values_used(app, config, steps)
    aliases = _job_aliases(app, letters="columns" in combine or "recipe" in combine)
    entries = {alias: row[1] for alias, row in list(app.combinations.session_aliases().items())[1:]}
    pairs, moving, pairs_path = {}, {}, pairs_file(app, path)
    for alias, entry in entries.items():
        used, drawn, name = _used_pairs(entry, app.left), entry.controls, aliases[alias]
        moving[name] = moving[name+_DRAWN] = entry.catalog
        if used is not None:
            pairs[name] = used
            own[alias]["align.pairs"] = str(pairs_path)
        elif entry.alignment is not None or "align.pairs" not in entry.source.get("settings", {}):
            own[alias].pop("align.pairs", None)  # else the pairs of the file could not be read: it is still named
        if drawn is not None and drawn.pairs and (used is None or drawn.pairs != used.pairs):
            pairs[name if used is None else name+_DRAWN] = drawn
    text = ""
    if pairs:
        with io.StringIO() as buffer:
            write_pairs(buffer, pairs, app.left, moving)
            text = buffer.getvalue()
    catalogs = tuple(replace(c, alias=aliases[c.alias], settings=own.get(c.alias, {})) for c in config.catalogs)
    settings = {k: v for k, v in general.items() if not k.startswith("combine.")}
    config = replace(config, steps=tuple(steps), output=app.session.output or config.output, settings={**settings, **more},
                     combine=combine, catalogs=catalogs, verbosity=app.session.verbosity)
    shown = {"catalog": app.comparisons[app.active].name, "page": app.tabs.tab(app.tabs.select(), "text").strip()}
    if pairs:
        shown["pairs"] = pairs_path.name
    return format_session(config, view=shown if view else None), text, notes


def written_here(path):
    """True for a file saved by the window, which can be replaced without asking."""
    try:
        with open(path, encoding="utf-8") as file:
            return file.readline().startswith(SESSION_START)
    except (OSError, UnicodeDecodeError):
        return False


def pairs_file(app, path):
    """The file of the control pairs of a session: beside it, never one that belongs to something else."""
    if app.session.pairs is not None and app.session.path == path:
        return app.session.pairs
    number, file = 2, path.with_name(f"{path.stem}.pairs.csv")
    while file.exists():
        file, number = path.with_name(f"{path.stem}.pairs-{number}.csv"), number+1
    return file


def saved_state(app):
    """What decides whether the session changed: its files, without the page and the catalog shown."""
    return session_files(app, app.session.path or Path.cwd()/"session.toml", view=False)[:2]


def changed(app):
    """True when saving would write something new; None when the session cannot be saved."""
    try:
        return saved_state(app) != app.session.state
    except (ValueError, KeyError):
        return None


def save_session(app, path=None, *, ask=False):
    """Save the session, asking for the file when it has none, or with ask=True; the path, or None if it was not saved.

    A file that the window did not write is never replaced.
    """
    if app.busy:
        app.status.set("Wait for the running step, or cancel it, before saving the session.")
        return None
    known = app.session.path
    try:
        session_files(app, known or Path.cwd()/"session.toml")  # what is wrong is said before asking for a name
        if path is None and (ask or known is None or not written_here(known)):
            path = _ask_name(app, known)
            if path is None:
                return None
        path = Path(path or known).resolve()
        if path.exists() and not written_here(path):
            raise ConfigError(f"{path.name} was not saved by this window, so it is not replaced: choose another name.")
        text, pairs, notes = session_files(app, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        file = pairs_file(app, path) if pairs else None
        if pairs:
            _replace_text(file, pairs)
        _replace_text(path, text)
    except (ValueError, KeyError, OSError) as exc:
        app.last_error = str(exc)
        app.status.set(f"Session not saved: {exc}")
        return None
    app.session.path, app.session.pairs = path, file
    app.session.state = saved_state(app)
    app.update_title()
    app.status.set(f"Session saved: {path}. It opens here, and runs with: catapack run {path.name}"
                   + "".join(f" · Note: {note}" for note in notes))
    return path


def _ask_name(app, known):
    folder = known.parent if known else Path.cwd()
    name = "session.toml" if known is None else known.name if written_here(known) else f"{known.stem}-session.toml"
    while True:
        path = filedialog.asksaveasfilename(parent=app.root, title="Save session", initialdir=str(folder), initialfile=name,
                                            defaultextension=".toml", filetypes=[("CataPack job", "*.toml")])
        if not path:
            return None
        if not Path(path).exists() or written_here(path):
            return path
        messagebox.showwarning("Save session", f"{Path(path).name} was not saved by this window, so it is not replaced.\n\n"
                               "Choose another name.", parent=app.root)


# -- opening -----------------------------------------------------------------------------------------

def _text(value):
    return "" if value is None else f"{value:g}" if isinstance(value, float) and float(f"{value:g}") == value else str(value)


def _fill_fields(app, config):
    """The general values of a job in the fields; a required value that it does not give is the starting one."""
    for key, name in FIELDS.items():
        value = config.value(key)
        app.fields[name].set(field_text(key) if value is None and parameter(key).required else _text(value))
    app.match_mode.set(next(label for label, value in COORDINATES.items() if value == config.value("match.coordinates")))
    app.match_radii = dict(MATCH_RADII)
    if (radius := config.value("match.radius_arcsec")) is not None:
        app.match_radii["arcsec"] = _text(radius)
    if (radius := config.value("match.radius")) is not None and config.value("match.unit") != "arcsec":
        app.match_radii[config.value("match.unit")] = _text(radius)
    unit = app.matching_frame()[1]
    app.match_unit.set(unit)
    app.fields["radius"].set(app.match_radii[unit] if unit in app.match_radii else _text(plane_radius(app, unit)))
    app.refresh_match_frame()


def _fill_combination(app, config):
    """The [combine] section of a job in the Combination page."""
    page, extra = app.combinations, config.combine
    page.join.set(config.value("combine.join"))
    page.link_mode.set(next(label for label, value in LINKS.items() if value == config.value("combine.link")))
    if "recipe" in extra:
        recipe = CombinationRecipe.load(extra["recipe"])[0]
    else:
        columns = [{"name": name, "expression": text} for name, text in extra.get("outputs", {}).items()]
        columns += extra.get("columns", [])
        recipe = CombinationRecipe(columns, extra.get("selection"), uncertainties=extra.get("uncertainties"),
                                   detail_columns=extra.get("detail_columns", False), statistics={
                                       k: config.value(f"combine.{k}") for k in ("space", "sigma", "min_count")}
                                   ) if columns else None
    page.loaded_recipe = recipe
    page.specs = recipe.columns if recipe else []
    page.selection.set(recipe.selection or "" if recipe else extra.get("selection", ""))
    uncertainties = recipe.uncertainties if recipe else extra.get("uncertainties")
    page.uncertainties.set(", ".join(f"{k}={v}" for k, v in (uncertainties or {}).items()))
    page.detail_columns.set(recipe.detail_columns if recipe else extra.get("detail_columns", False))
    page.refresh_columns()
    if "recipe" in extra:
        app.session.recipe = extra["recipe"], page.recipe().to_dict()


def _read_job(config, view, cancelled):
    """(catalogs, {name: pairs to fit}, {name: pairs to show}, notes), the reference first; ConfigError names what fails."""
    entries, catalogs, failed, notes = [config.reference, *config.comparisons], [], [], list(config.notes)
    for entry in entries:
        if cancelled():
            raise CancelledError("Opening cancelled.")
        try:
            opened = open_entry(entry)
            catalogs.append(opened.read())
        except (CatalogError, OSError, ValueError) as exc:
            failed.append(str(exc) if entry.name in str(exc) else f"{entry.name}: {exc}")
        else:
            notes += [f"{entry.name}: {note}" for note in (*entry.notes, *opened.notes)]
    if failed:
        raise ConfigError(f"{config.path.name} was not opened. " + "; ".join(failed))
    drawn, controls, fitted = view.get("pairs"), {}, {}
    drawn = config.path.parent/drawn if isinstance(drawn, str) and drawn else None
    for entry, catalog in zip(entries[1:], catalogs[1:]):
        used = config.value("align.pairs", entry)
        if used is None and drawn is None:
            continue
        for source, alias, found in ((used, entry.alias, fitted), (drawn, entry.alias, controls),
                                     (drawn, entry.alias+_DRAWN, controls)):
            try:
                if source is not None:
                    found[entry.name] = read_pairs(source, alias, catalogs[0], catalog)
            except (AlignmentError, OSError, ValueError) as exc:
                if found is fitted or "has no control pairs of" not in str(exc):
                    notes.append(f"control pairs of {entry.name} not restored: {exc}")
    return catalogs, fitted, {**fitted, **controls}, notes


def _what_to_press(config):
    buttons = {"align": "Auto-align all" if config.value("align.auto") else "Align all", "match": "Match all",
               "combine": "Calculate all in Combination"}
    steps = [buttons[step] for step in config.steps if step in buttons and (step != "combine" or config.combine)]
    text = f"To compute the results press {', then '.join(steps)}." if steps else ""
    if "align" in config.steps and config.value("align.auto"):
        text = f"This job uses Auto-align. {text}"
    if "wcs" in config.steps:
        text += " Its wcs step runs with catapack run; here, Solve / export WCS calibrates one catalog at a time."
    return text.strip()


def open_session(app, path=None):
    """Open a job file, saved here or written by hand: catalogs, roles, settings, pairs and output columns, not the results.

    The session in the window is replaced only once every catalog has been read.
    """
    if app.busy:
        app.status.set("Wait for the running step, or cancel it, before opening a session.")
        return
    if path is None:
        path = filedialog.askopenfilename(parent=app.root, title="Open session", filetypes=[
            ("CataPack job", "*.toml"), ("All files", "*.*")])
        if not path:
            return
    try:
        config = load_config(path)
        view = _read_toml(config.path).get("view", {})
    except (ValueError, OSError) as exc:
        app.last_error = str(exc)
        app.status.set(f"{Path(path).name} was not opened: {exc}")
        messagebox.showerror("Open session", f"{Path(path).name} was not opened.\n\n{exc}", parent=app.root)
        return
    view = view if isinstance(view, dict) else {}
    if app.left is not None and not may_leave(app, "Open session"):
        return
    size, available = expected_mb(config.catalogs), available_memory_mb()
    if available is not None and size > available/2 and not messagebox.askokcancel(
            "Open session", f"The catalogs of {config.path.name} need about {size/1024:.1f} GiB, and this computer has "
            f"{available/1024:.1f} GiB. The window keeps them all in memory; catapack run reads them in blocks when they "
            "do not fit.\n\nOpen them anyway?", icon="warning", parent=app.root):
        app.status.set(f"{config.path.name} was not opened.")
        return

    def accept(value):
        catalogs, fitted, controls, notes = value
        entries = [config.reference, *config.comparisons]
        given = {k: v for k, v in config.settings.items() if k != "align.pairs"}
        shared = {k: v for k, v in config.settings.items() if k == "align.pairs"}  # shown where it applies
        sources = [{"path": str(e.path), "options": dict(e.read), "alias": e.alias,
                    "settings": {} if e.reference else {**shared, **e.settings},
                    **({"pairs": fitted[e.name]} if e.name in fitted else {})} for e in entries]
        pairs = view.get("pairs")
        own_pairs = (isinstance(pairs, str) and written_here(config.path) and Path(pairs).name == pairs
                     and pairs.startswith(f"{config.path.stem}.pairs"))
        app._accept_catalogs(catalogs, names=[e.name for e in entries], sources=sources, session=Session(
            config.path, config.path.parent/pairs if own_pairs else None, settings=given, steps=config.steps,
            output=config.output, verbosity=config.verbosity))
        app.tan.set(ColumnRoles.from_catalog(app.left).spatial == "Sky" and config.value("align.tangent_plane"))
        _fill_fields(app, config)
        _fill_combination(app, config)
        for entry in app.comparisons:
            entry.controls = controls.get(entry.name)
        app.workspace.reset_catalogs(controls=app.comparisons[0].controls)
        names = [entry.name for entry in app.comparisons]
        if view.get("catalog") in names:
            app.select_comparison(names.index(view["catalog"]))
        for tab in app.tabs.tabs():
            if app.tabs.tab(tab, "text").strip() == view.get("page"):
                app.tabs.select(tab)
        app.catalog_list.refresh()
        try:
            app.session.state = saved_state(app)
        except (ValueError, KeyError) as exc:
            log.info("The session of %s cannot be compared: %s", config.path, exc)
        count = len(app.comparisons)
        app.status.set(f"{count} comparison{'s' if count != 1 else ''} opened from {config.path.name}. {_what_to_press(config)}"
                       + (f" Notes: {'; '.join(notes[:4])}{' …' if len(notes) > 4 else ''}." if notes else ""))
    app._start("Opening the session…", lambda: _read_job(config, view, app.cancel_event.is_set), accept)


def may_leave(app, title):
    """Offer to save a changed session before it is closed or replaced; False to stay."""
    try:
        if saved_state(app) == app.session.state:
            return True
    except (ValueError, KeyError) as exc:
        return messagebox.askokcancel(title, f"This session cannot be saved: {exc}\n\nContinue without saving it?",
                                      icon="warning", parent=app.root)
    answer = messagebox.askyesnocancel(title, "Save the session first?\n\nIt keeps the catalogs, their roles, the settings and "
                                       "the control pairs. Results that were not exported are lost: Align all and Match all "
                                       "compute them again.", parent=app.root)
    return False if answer is None else save_session(app) is not None if answer else True
