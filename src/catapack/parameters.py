"""The single list of CataPack's tunable parameters.

Every processing parameter is described once here: name, type, default,
allowed values, unit and a one-line description. The command line builds its
options from this list, the Python API takes its defaults from it and the GUI
fills its fields with the same values, so the three interfaces cannot drift
apart. Configuration files and the parameter reference in the manual are
generated from the same list.

``default`` is applied when the user gives nothing. A *required* parameter has
no default (for example a tolerance, whose unit depends on the data); its
``initial`` value is only proposed in the GUI and in a new configuration file.
Column names and other per-catalog settings are described with the catalogs,
not here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from types import MappingProxyType

from .errors import CataPackError


class ParameterError(CataPackError, ValueError):
    """A parameter value has the wrong type or lies outside its allowed values."""


_KINDS = {int: "integer", float: "number", str: "text", bool: "true/false"}


@dataclass(frozen=True)
class Parameter:
    """One tunable parameter; ``key`` is ``section.name``."""
    section: str
    name: str
    kind: type
    default: object
    help: str
    unit: str | None = None
    choices: tuple | None = None
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: bool = False
    optional: bool = False
    required: bool = False
    initial: object = None
    flag: str | None = None
    aliases: tuple = ()

    @property
    def key(self):
        return f"{self.section}.{self.name}"

    @property
    def option(self):
        """Command-line option, e.g. ``--max-stars``."""
        return self.flag or "--" + self.name.replace("_", "-")

    @property
    def start(self):
        """Value shown first in the GUI: the default, or the proposed initial value of a required parameter."""
        return self.initial if self.required or (self.default is None and self.initial is not None) else self.default

    def describe(self):
        """Allowed values in words, e.g. 'integer from 1 to 9' or 'one of clip, ransac'."""
        if self.choices is not None:
            text = "one of " + ", ".join(map(str, self.choices))
        else:
            text = _KINDS[self.kind]
            low, high = self.minimum, self.maximum
            if low is not None and high is not None:
                text += f" from {low:g} to {high:g}"
            elif low is not None:
                text += f" {'>' if self.exclusive_minimum else '≥'} {low:g}"
            elif high is not None:
                text += f" ≤ {high:g}"
        if self.unit:
            text += f" [{self.unit}]"
        if self.optional:
            text += "; empty for none"
        return text

    def validate(self, value):
        """Return value converted to the parameter type; ParameterError when it is not allowed."""
        if value is None or (self.optional and isinstance(value, str) and not value.strip()):
            if self.optional:
                return None
            raise ParameterError(f"{self.key} requires a value ({self.describe()}).")
        try:
            if self.kind is bool:
                if isinstance(value, str) and value.strip().lower() in ("true", "false"):
                    value = value.strip().lower() == "true"
                if not isinstance(value, bool):
                    raise TypeError
            elif self.kind is int:
                if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                    raise TypeError
                value = int(value.strip()) if isinstance(value, str) else int(value)
            elif self.kind is float:
                if isinstance(value, bool):
                    raise TypeError
                value = float(value)
                if not math.isfinite(value):
                    raise TypeError
            else:
                if not isinstance(value, str):
                    raise TypeError
        except (TypeError, ValueError):
            raise ParameterError(f"{self.key} = {value!r}: expected {self.describe()}.") from None
        if self.choices is not None and value not in self.choices:
            raise ParameterError(f"{self.key} = {value!r}: expected {self.describe()}.")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            low, high = self.minimum, self.maximum
            if (low is not None and (value <= low if self.exclusive_minimum else value < low)) or (
                    high is not None and value > high):
                raise ParameterError(f"{self.key} = {value!r}: expected {self.describe()}.")
        return value


def _p(section, name, kind, default, help, **extra):
    return Parameter(section, name, kind, default, help, **extra)


PARAMETERS = (
    # Alignment: planar registration of a comparison catalog onto the reference.
    _p("align", "tolerance", float, None,
       "Fit tolerance: largest distance of an accepted pair, in reference-plane units (arcsec with --reference-sky)",
       required=True, initial=0.2, minimum=0, exclusive_minimum=True),
    _p("align", "initial_tolerance", float, None,
       "Search tolerance of the first, affine pass; empty to use the fit tolerance",
       optional=True, minimum=0, exclusive_minimum=True),
    _p("align", "degree", int, 1, "Polynomial degree of the plate model (1 = affine)", minimum=1, maximum=9),
    _p("align", "max_stars", int, 80, "Stars of each catalog sampled to find the initial triangles", minimum=3),
    _p("align", "max_trials", int, 3000, "Largest number of triangle hypotheses tested", minimum=1),
    _p("align", "strategy", str, "triangles", "Initialization: triangles, local triangles, automatic, or ICP from --initial-model",
       choices=("triangles", "local", "auto", "icp")),
    _p("align", "rejection", str, "clip", "Outlier rejection of the fit", choices=("clip", "ransac")),
    _p("align", "max_degree", int, 7, "Highest degree Auto-align considers", minimum=1, maximum=9),
    _p("align", "auto", bool, False, "Auto-align: choose the tolerance and the degree, up to max_degree, from the residuals; the "
       "search starts from initial_tolerance, or else from tolerance"),
    _p("align", "tangent_plane", bool, True,
       "Align in the tangent plane (TAN, arcsec) when the reference has sky coordinates; false uses its columns"),
    _p("align", "pairs", str, None,
       "File of control pairs chosen by hand (CSV, written by the GUI with the session): these stars are fitted "
       "instead of searching for them; empty to search", optional=True),
    _p("align", "refine", bool, False,
       "With align.pairs: add the other stars found within tolerance, and fit again"),
    # Matching: association of two catalogs.
    _p("match", "radius_arcsec", float, None, "Sky matching radius", unit="arcsec",
       required=True, initial=0.3, minimum=0, exclusive_minimum=True),
    _p("match", "radius", float, None, "Planar matching radius, in --unit", required=True, minimum=0,
       exclusive_minimum=True),
    _p("match", "unit", str, "pixel", "Unit of the planar radius and coordinates"),
    _p("match", "policy", str, "unique",
       "Assignment of candidates; probabilistic accepts one-to-one pairs at --false-matches percent "
       "(left = reference) and the radius is then the initial search radius",
       choices=("unique", "greedy", "all", "probabilistic")),
    _p("match", "false_matches", float, 1.0, "Probabilistic policy: largest expected false-match fraction",
       unit="%", minimum=0, maximum=100, exclusive_minimum=True),
    _p("match", "max_candidates", int, 1_000_000, "Largest number of candidate pairs kept in memory", minimum=1),
    _p("match", "coordinates", str, "auto",
       "Coordinates compared: auto (the positions computed last, by align or wcs; otherwise the sky), sky, aligned, "
       "or native (columns already in one common plane)", choices=("auto", "sky", "aligned", "native")),
    # Astrometric calibration (TAN or TAN-SIP).
    _p("wcs", "tolerance", float, None, "Discovery tolerance", unit="arcsec", required=True,
       minimum=0, exclusive_minimum=True),
    _p("wcs", "max_stars", int, 100, "Stars of each catalog sampled to find the initial triangles", minimum=3),
    _p("wcs", "sip_degree", int, None,
       "TAN-SIP distortion order (independent of the alignment degree, which may reach 9); empty for TAN only",
       optional=True, minimum=2, maximum=5),
    _p("wcs", "validation_threshold", float, None, "Holdout p95 limit", unit="arcsec", optional=True,
       minimum=0, exclusive_minimum=True),
    _p("wcs", "strategy", str, "auto", "Initialization", choices=("triangles", "local", "auto")),
    _p("wcs", "pixel_origin", int, None, "Pixel coordinate of the first pixel centre (0 or 1)", required=True,
       choices=(0, 1)),
    _p("wcs", "mode", str, "auto",
       "solve from pixel positions alone, refine an existing WCS, or auto (refine when a starting WCS exists)",
       choices=("auto", "solve", "refine")),
    _p("wcs", "initial", str, None,
       "Starting WCS for refine: header (of the FITS catalog), columns (RA/Dec beside x/y) or a FITS file; "
       "empty for the header when present, otherwise the columns", optional=True),
    _p("wcs", "refine_radius_arcsec", float, 1.0, "Refine: search radius around the starting WCS positions",
       unit="arcsec", minimum=0, exclusive_minimum=True),
    # Photometric combination.
    _p("combine", "space", str, "magnitude",
       "Average magnitudes directly, or relative fluxes 10^(-0.4 m) converted back", choices=("magnitude", "flux")),
    _p("combine", "sigma", float, None, "Symmetric sigma clipping; empty for none", optional=True, minimum=0,
       exclusive_minimum=True),
    _p("combine", "min_count", int, 1, "Fewest valid measurements that give a combined value", minimum=1),
    _p("combine", "join", str, "reference",
       "Objects kept: those of the reference, those in every catalog (common), or all (outer)",
       choices=("reference", "common", "outer")),
    _p("combine", "link", str, "matching",
       "How catalogs are linked: by the matching results, by the alignment pairs, or by equal IDs",
       choices=("matching", "alignment", "ids")),
    # Resources shared by every phase.
    _p("performance", "working_memory_mb", float, None,
       "Working memory for blocks, buffers and caches; empty for automatic: one eighth of the RAM "
       "(or of the job's memory limit on a shared server), at least 256 MiB",
       unit="MiB", minimum=0, exclusive_minimum=True, optional=True),
    _p("performance", "rows_per_block", int, None,
       "Rows processed per block; empty to derive it from the working memory", optional=True, minimum=1,
       aliases=("--batch-size",)),
    _p("performance", "workers", int, 1, "Parallel workers (-1 = all processors)", minimum=-1),
)

_BY_KEY = {p.key: p for p in PARAMETERS}
#: Read-only ``{"section.name": default}``, for function signatures.
DEFAULTS = MappingProxyType({p.key: p.default for p in PARAMETERS})
SECTIONS = tuple(dict.fromkeys(p.section for p in PARAMETERS))


def parameter(key):
    """The Parameter called ``section.name``; ParameterError with a suggestion when unknown."""
    try:
        return _BY_KEY[key]
    except KeyError:
        import difflib
        close = difflib.get_close_matches(key, _BY_KEY, n=1)
        raise ParameterError(f"Unknown parameter {key!r}" + (f"; did you mean {close[0]!r}?" if close else ".")) from None


def default(key):
    """Default value of ``section.name`` (None for required or optional parameters)."""
    return parameter(key).default


def field_text(key):
    """Starting text of a GUI field: the default, or the proposed value of a required parameter ('' for none)."""
    value = parameter(key).start
    if value is None:
        return ""
    return f"{value:g}" if isinstance(value, float) else str(value)


def section(name):
    """Parameters of one section, in their documented order."""
    found = tuple(p for p in PARAMETERS if p.section == name)
    if not found:
        raise ParameterError(f"Unknown parameter section {name!r}.")
    return found


def add_options(parser, keys, *, required=None, **overrides):
    """Add command-line options for these ``section.name`` keys to an argparse parser.

    Options keep the default of the list; a required parameter becomes a
    required option unless ``required`` says otherwise for its key. Keyword
    ``overrides`` replace argparse settings by key, e.g. ``{"align.strategy": {...}}``.
    """
    required = required or {}
    for key in keys:
        p = parameter(key)
        settings = {"dest": p.name, "default": p.default, "help": _option_help(p)}
        if p.kind is bool:
            settings.update(action="store_true")
        else:
            settings.update(type=_converter(p), metavar=_metavar(p))
            if p.choices is not None:
                settings["choices"] = p.choices
                settings.pop("metavar")
        settings["required"] = required.get(key, p.required)
        settings.update(overrides.get(key, {}))
        parser.add_argument(p.option, *p.aliases, **settings)


def _converter(p):
    def convert(text):
        try:
            return p.validate(text)
        except ParameterError as exc:
            import argparse
            raise argparse.ArgumentTypeError(str(exc).split(": ", 1)[-1]) from None
    convert.__name__ = _KINDS[p.kind]
    return convert


def _metavar(p):
    if p.kind is int and p.minimum is not None and p.maximum is not None:
        return f"{p.minimum:g}-{p.maximum:g}"
    return {int: "N", float: "X", str: "TEXT"}[p.kind]


def _option_help(p):
    text = p.help + (f" [{p.unit}]" if p.unit else "")
    if p.default is not None:
        text += f" (default {p.default:g})" if isinstance(p.default, float) else f" (default {p.default})"
    return text.replace("%", "%%")
