"""The text that catapack run and print(summary) show: one table per step, then what each step gave in all.

Levels: 0 only what did not complete and the final outcome; 1 tables, totals as
median (min; max) and short notes; 2 also the choices of Auto-align, warnings and whole
notes; 3 also the degree study, the attempts and the folders written.
"""
from __future__ import annotations

import re
import textwrap
from pathlib import Path
from statistics import median

LEVELS = (0, 1, 2, 3)
WIDTH = 118
_NAME = 36
_DONE = {"align": "aligned", "match": "matched", "wcs": "calibrated", "combine": "combined"}
_COLUMNS = {"align": ("pairs", "degree", "rms"), "match": ("matched", "of reference", "median sep."),
            "wcs": ("result", "pairs", "residual"), "combine": ("objects", "columns", "catalogs")}
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:e[-+]?\d+)?")


# -- numbers -----------------------------------------------------------------------------------

def _number(value, unit):
    if unit == "count":
        return f"{round(value):,}"
    if unit == "arcsec":  # shown in mas
        value *= 1000
        return f"{value:,.0f}" if value >= 100 else f"{value:.1f}" if value >= 1 or value == 0 else f"{value:.2g}"
    if unit == "%":
        return f"{value:.1f}" if value >= .1 or value == 0 else f"{value:.2g}"
    return f"{value:.1f}" if unit == "s" else f"{value:.3g}"


def _suffix(unit):
    return {"count": "", "": "", "%": "%", "arcsec": " mas"}.get(unit, f" {unit}")


def quantity(value, unit):
    return "-" if value is None else _number(value, unit)+_suffix(unit)


def spread(values, unit):
    """'median (min; max) unit', or the value alone when there is only one."""
    if len(values) == 1:
        return quantity(values[0], unit)
    low, middle, high = (_number(v, unit) for v in (min(values), median(values), max(values)))
    return f"{middle} ({low}; {high}){_suffix(unit)}"


def duration(seconds):
    if seconds < 60:
        return f"{seconds:.1f} s" if seconds < 10 else f"{seconds:.0f} s"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} min {seconds} s" if minutes < 60 else f"{minutes//60} h {minutes%60} min"


def merged(items):
    """Join (name, text) items whose texts differ only by numbers: [(names, text)], numbers as median (min; max)."""
    groups = {}
    for name, text in items:
        groups.setdefault(_NUMBER.sub("#", text), []).append((name, text))
    result = []
    for found in groups.values():
        columns = zip(*(_NUMBER.findall(text) for _, text in found))
        numbers = [c[0] if len(set(c)) == 1 else spread([float(n) for n in c], "") for c in columns]
        between = _NUMBER.split(found[0][1])
        text = between[0]+"".join(number+rest for number, rest in zip(numbers, between[1:]))
        result.append(([name for name, _ in found], text))
    return result


# -- what each step shows ------------------------------------------------------------------------

def _values(outcome):
    """(value, unit) of the columns of a step; the unit is None for a text."""
    m = outcome.metrics
    if outcome.step == "align":
        return ((m["pairs"], "count"), (m["degree"], ""), ((m["rms_x"]**2+m["rms_y"]**2)**.5, m["unit"]))
    if outcome.step == "match":
        rows = m.get("left_rows")
        share = 100*m.get("matched_left_rows", m["accepted_pairs"])/rows if rows else None
        return (m["accepted_pairs"], "count"), (share, "%"), (m.get("median_distance"), m.get("unit", ""))
    if outcome.step == "wcs":
        # The residual of the positions that the results use.
        residual = m.get("after_arcsec" if m["status"] == "refined" else "before_arcsec", m.get("holdout_rms_arcsec"))
        return (m["status"], None), (m["pairs"], "count"), (residual, "arcsec")
    return (m["objects"], "count"), (len(m["columns"]), "count"), (len(m["catalogs"]), "count")


def _details(outcome):
    """Lines of level 2 under the row of a catalog."""
    m, lines = outcome.metrics, []
    if auto := m.get("auto_align"):
        chosen = auto["settings"]
        lines.append(f"auto-align: tolerance {quantity(chosen['tolerance'], m['unit'])}, "
                     f"{chosen['max_stars']} stars, {chosen['rejection']}")
        lines.append(auto["degree_reason"])
    if outcome.step == "match":
        parts = [f"candidates {m['candidate_pairs']:,}"] if "candidate_pairs" in m else []
        if "ambiguous_candidate_pairs" in m:
            parts.append(f"ambiguous {m['ambiguous_candidate_pairs']:,}")
        if m.get("p95_distance") is not None:
            parts.append(f"95% within {quantity(m['p95_distance'], m.get('unit', ''))}")
        lines.append(", ".join([*parts, f"positions: {m.get('coordinates')}"]))
    if outcome.step == "wcs" and "p_value" in m:
        lines.append(f"residual before {quantity(m['before_arcsec'], 'arcsec')}, after "
                     f"{quantity(m['after_arcsec'], 'arcsec')}; shift {quantity(m['shift_arcsec'], 'arcsec')}, "
                     f"p-value {m['p_value']:.2g}")
    if outcome.step == "combine":
        lines.append("columns: "+", ".join(m["columns"]))
    return lines


def _study(outcome):
    """Lines of level 3 under the row of a catalog."""
    m, lines = outcome.metrics, []
    auto = m.get("auto_align") or {}
    for i, attempt in enumerate(auto.get("attempts", ()), 1):
        result = (f"{attempt['pairs']:,} pairs, {attempt['chance_pairs']:g} expected by chance" if "pairs" in attempt
                  else attempt.get("error", "").strip())
        lines.append(f"attempt {i}: {attempt['strategy']}, {attempt['max_stars']} stars: "
                     f"{'accepted' if attempt['success'] else 'refused'} ({result})")
    for row in auto.get("degree_study", ()):
        if row.get("heldout_rms") is not None:
            chosen = " (chosen)" if row["degree"] == m["degree"] else ""
            lines.append(f"degree {row['degree']}: held-out rms {quantity(row['heldout_rms'], m['unit'])}{chosen}")
    return lines


def _warnings(outcome):
    m = outcome.metrics
    return [*(m.get("auto_align") or {}).get("warnings", ()), *m.get("warnings", ())]


def _short_path(path):
    try:
        return str(Path(path).resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def totals(outcomes):
    """Lines on a whole step: how many catalogs, how long, and the values of those done as median (min; max)."""
    step, lines = outcomes[0].step, []
    done = [o for o in outcomes if o.status == "done"]
    if step != "combine":
        lines.append(f"{len(done)} of {len(outcomes)} {_DONE[step]} in {duration(sum(o.seconds for o in outcomes))}")
    if len(done) > 1:
        parts = []
        for i, label in enumerate((*_COLUMNS[step], "time")):
            units = {}
            for outcome in done:
                value, unit = (*_values(outcome), (outcome.seconds, "s"))[i]
                if value is not None and unit is not None:
                    units.setdefault(unit, []).append(value)
            parts += [f"{label} {spread(values, unit)}" for unit, values in units.items()]
        line = f"median (min; max): {parts[0]}"
        for part in parts[1:]:  # a value stays on one line
            if len(line)+len(part)+3 > WIDTH:
                lines.append(line+",")
                line = f"  {part}"
            else:
                line += f", {part}"
        lines.append(line)
    disk = sum(o.storage == "disk" for o in done)
    if disk:
        lines.append(f"In blocks, with the data on disk: {disk} of {len(done)}")
    return lines


def position_notes(reference, outcomes):
    """Notes on the rows without a position found by these outcomes; reference is the name of that catalog."""
    missing = {}
    for outcome in outcomes:
        for name, count in zip((reference, outcome.name), outcome.metrics.get("without_position", ())):
            missing[name] = max(count, missing.get(name, 0))
    return [f"{name}: {count} row{'s have' if count > 1 else ' has'} no position: left out of the pairs, kept in "
            "the results" for name, count in missing.items() if count]


def _clip(text, width):
    text = " ".join(text.split())
    return text if len(text) <= width else text[:max(width-3, 0)].rstrip()+"..."


def _names(names, total=None):
    if total is not None and len(names) == total > 1:
        return f"all {total} catalogs"
    return ", ".join(names) if len(names) <= 3 else f"{len(names)} catalogs"


# -- the report ----------------------------------------------------------------------------------

class RunReport:
    """Write the report of a run, line by line: pass it as ``progress`` to Project.run, then call finish(summary)."""

    def __init__(self, write, verbosity=1, *, project=None, summary=None):
        self.write, self.level, self.project = write, verbosity, project
        #: What the run is about (Project.job): of the running project, or of a finished run.
        self.job = summary.job if project is None else project.job()
        names = list(self.job["comparisons"]) if self.job else [o.alias for o in summary.outcomes]
        self._name = min(max([len("combined"), *map(len, names)]), _NAME)
        self._step, self._opened = [], False

    def started(self, step, total):
        """Called before the first catalog of a step."""
        if not self._opened:
            self._opened = True
            if self.project is not None:  # the steps and the reference are known now
                self.job = self.project.job()
            self._head()
        self._step = []
        if self.level:
            self._index = 2*len(str(total))+1
            head = step.upper().ljust(self._index+2+self._name)
            self.write("")
            self.write(head+"".join(f"  {label:>{self._width(label)}}" for label in (*_COLUMNS[step], "time")))

    def __call__(self, outcome, done, total):
        """Called after every catalog of a step."""
        self._step.append(outcome)
        if not self.level:
            return
        start = f"{f'{done}/{total}':<{self._index}}  {_clip(outcome.alias, self._name):<{self._name}}"
        indent = " "*(self._index+2)
        if outcome.status == "done":
            cells = [value if unit is None else quantity(value, unit) for value, unit in _values(outcome)]
            cells.append(quantity(outcome.seconds, "s"))
            labels = (*_COLUMNS[outcome.step], "time")
            self.write(start+"".join(f"  {cell:>{self._width(label)}}" for label, cell in zip(labels, cells)))
            if outcome.message:
                self._text(outcome.message if self.level > 1 else _clip(outcome.message, WIDTH-len(indent)), indent)
            for line in (_details(outcome) if self.level > 1 else [])+(_study(outcome) if self.level > 2 else []):
                self._text(line, indent)
            if self.level > 2 and outcome.path is not None:
                self.write(f"{indent}files: {_short_path(outcome.path)}")  # never broken: it is copied
        else:
            excluded = outcome.status == "excluded"
            word = outcome.status if excluded else outcome.status.upper()
            text = outcome.message.split(":")[0] if excluded else outcome.message
            self.write(_clip_end(f"{start}  {word}  {text}"))
        if done == total:
            self._total(outcome.step)

    def finish(self, summary):
        """The notes, what did not complete and the final outcome."""
        if self.level:
            self._notes(summary)
        catalogs, problems = {}, {}
        for outcome in summary.outcomes:
            if outcome.step != "combine":
                catalogs[outcome.alias] = catalogs.get(outcome.alias, True) and outcome.status == "done"
            if outcome.status != "done" and outcome.alias not in problems:
                problems[outcome.alias] = outcome
        complete, steps = sum(catalogs.values()), len({o.step for o in summary.outcomes})
        what = ("the combination" if not catalogs else
                f"{complete} of {len(catalogs)} catalogs completed {'all steps' if steps > 1 else 'the step'}")
        if not catalogs:
            what += " completed" if summary.ok else " did not complete"
        elif complete == len(catalogs) and not summary.ok:
            what += ", but the combination did not complete"
        if self.level:
            self.write("")
        self.write(f"{'DONE' if summary.ok else 'INCOMPLETE'}  {what}")
        reasons = {}
        for alias, outcome in problems.items():
            word = f"{outcome.step} {outcome.status}. " if outcome.status != "cancelled" else f"{outcome.step} "
            reasons.setdefault(word+outcome.message, []).append(alias)
        for reason, names in reasons.items():
            if self.level < 2 and " Attempts: " in reason:
                reason = reason.split(" Attempts: ")[0]+" (-v lists the attempts)"
            self._text(f"{', '.join(names)}: {reason}", "  ")
        if summary.directory is not None:
            self.write(f"Results  {_short_path(summary.directory)}   (details: summary.json)")

    # -- parts --

    @staticmethod
    def _width(label):
        return max(len(label), 9)

    def _text(self, text, indent=""):
        for line in textwrap.wrap(" ".join(text.split()), WIDTH, initial_indent=indent, subsequent_indent=indent+"  ",
                                  break_long_words=False, break_on_hyphens=False):
            self.write(line)

    def _head(self):
        if not self.job or not self.level:
            return
        file, rows, count = self.job["file"], self.job["reference_rows"], len(self.job["comparisons"])
        self.write(f"CataPack run: {file}" if file else "CataPack run")
        self.write(f"Reference    {self.job['reference']}"+(f" ({rows:,} rows)" if rows is not None else ""))
        self.write(f"Comparisons  {count} catalog{'s' if count != 1 else ''}")
        self.write(f"Steps        {', '.join(self.job['steps'])}")

    def _total(self, step):
        done = [o for o in self._step if o.status == "done"]
        for line in totals(self._step):
            self.write(line)
        if self.level > 1 or step == "combine":
            for names, text in merged([(o.alias, w) for o in done for w in _warnings(o)]):
                where = "" if step == "combine" else f" ({_names(list(dict.fromkeys(names)), len(done))})"
                self._text(f"Warning{where}: {text}")

    def _notes(self, summary):
        if not summary.notes:
            return
        self.write("")
        if self.level > 1:
            for note in summary.notes:
                self._text(f"Note: {note}")
            return
        known = ({self.job["reference"], *self.job["comparisons"].values()} if self.job else
                 {o.name for o in summary.outcomes})
        items = []
        for note in summary.notes:
            name = next((n for n in known if note.startswith(f"{n}: ")), None)
            items.append((name, note if name is None else note[len(name)+2:]))
        for names, text in merged(items):
            named = [n for n in names if n is not None]
            if len(text) > 160:
                end = text.rfind(". ", 0, 160)
                text = (text[:end+1] if end > 0 else _clip(text, 130))+" (-v shows the rest)"
            self._text(f"Note{f' ({_names(named, len(known))})' if len(named) > 1 else ''}: "
                       f"{f'{named[0]}: ' if len(named) == 1 else ''}{text}")


def _clip_end(line):
    return line if len(line) <= WIDTH else line[:WIDTH-3].rstrip()+"..."


def report_text(summary, verbosity=1):
    """The report of a finished run (RunSummary.report)."""
    lines = []
    report = RunReport(lines.append, verbosity, summary=summary)
    steps = {}
    for outcome in summary.outcomes:
        steps.setdefault(outcome.step, []).append(outcome)
    for step, outcomes in steps.items():
        report.started(step, len(outcomes))
        for i, outcome in enumerate(outcomes, 1):
            report(outcome, i, len(outcomes))
    report.finish(summary)
    return "\n".join(lines).strip("\n")
