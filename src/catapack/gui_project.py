"""The session of the desktop client as a job: Align all, Match all and catapack run use one engine.

The fields of the pages are the values of the whole job. A catalog can have its own
values (CatalogEntry.source["settings"], from an opened job file), which win over the fields.
"""
from __future__ import annotations

import re
import tkinter as tk
from dataclasses import asdict, replace
from pathlib import Path
from tkinter import ttk

from astropy import units as u

from .config import CatalogEntry as JobCatalog
from .config import Config, _output
from .config_schema import ConfigError
from .errors import CancelledError
from .gui_log import log
from .gui_roles import ColumnRoles
from .pairing import PairAlignment, plane_unit, spatial_columns
from .parameters import parameter
from .project import Outcome, Project, catalog_roles
from .report import position_notes, totals

#: Parameters of the fields of the Alignment and Matching pages (the two radii are read by match_values).
FIELDS = {"align.tolerance": "tolerance", "align.initial_tolerance": "initial_tolerance", "align.degree": "degree",
          "align.max_stars": "sample", "align.strategy": "strategy", "align.rejection": "rejection",
          "align.max_degree": "auto_max_degree", "match.policy": "policy", "match.false_matches": "false_rate"}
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
    values = {key: _checked(key, app.fields[field].get()) for key, field in FIELDS.items()
              if key != "match.false_matches" or app.fields["policy"].get() == "probabilistic"}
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


def _job_catalog(name, alias, source, catalog, reference):
    path = source.get("path")
    return JobCatalog(name, alias, Path(path) if path else None, reference,
                      None if catalog.metadata.get("generated_id") else catalog.id_column, dict(source.get("options", {})),
                      catalog_roles(catalog, asdict(ColumnRoles.from_catalog(catalog))),
                      {} if reference else dict(source.get("settings", {})), {}, find_null_values=False)


def session_config(app, path=None):
    """The configuration of the current session; ConfigError for a field with a wrong value."""
    catalogs = []
    for i, (alias, (name, entry, catalog)) in enumerate(app.combinations.session_aliases().items()):
        source = app.reference_source if i == 0 else entry.source if entry is not None else {}
        catalogs.append(_job_catalog(name, alias, source, catalog, i == 0))
    path = Path.cwd()/"session" if path is None else Path(path)
    return Config(path, ("align", "match"), _output({}, path.parent), {**app.session_settings, **field_values(app)}, {}, {},
                  tuple(catalogs), steps_given=False)


def session_project(app, *, only=None, overrides=None):
    """The engine on the loaded catalogs, with the alignments they have; only limits it to one comparison (its alias)."""
    app._stash_active()
    config, rows = session_config(app), app.combinations.session_aliases()
    aligned = {}
    for alias, (_, entry, _) in list(rows.items())[1:]:
        state = app if entry is None else entry
        if entry is not None and entry.align_error:
            aligned[alias] = entry.align_error
        elif state.alignment is not None and state.transformed is not None:
            aligned[alias] = PairAlignment(state.alignment, state.transformed, state.alignment_reference_xy)
    entries = []
    for job in config.catalogs:
        if not job.reference and only is not None and job.alias != only:
            continue
        if (not job.reference and job.alias not in aligned
                and config.value("match.coordinates", job) == "auto"):  # Auto is decided for each catalog
            job = replace(job, settings={**job.settings, "match.coordinates": "sky"})
        entries.append(job)
    config = replace(config, catalogs=tuple(entries), overrides=dict(overrides or {}))
    names = {job.alias for job in entries}
    return Project.from_loaded(config, {a: rows[a][2] for a in names}, aligned={a: v for a, v in aligned.items() if a in names})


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
        project = Project.from_loaded(replace(project.config, catalogs=kept), memory, aligned=given)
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
    if step == "align":
        used = entry.used
        entry.clear_results()
        entry.used = {k: v for k, v in used.items() if not k.startswith("align.")}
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
    cancel = app.cancel_event.is_set

    def operation():
        outcome = run_step(project, step, auto=auto, cancel=cancel)[alias]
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
