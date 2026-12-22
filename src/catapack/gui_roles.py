"""Shared catalog-level spatial and photometric declarations for the GUI."""
from dataclasses import dataclass, asdict, replace
import re
import numpy as np
import pandas as pd
from .errors import CatalogError

# Positional-uncertainty forms and how many columns each takes (see probabilistic.position_covariance).
POSITION_FORMS = {"": (0,), "axis": (2, 3), "circular": (1,), "radial_rms": (1,), "confidence": (1,), "ellipse": (3,)}

_X = re.compile(r"^x(pix|pixel|image|img|centroid|center|centre|cen|c|pos|det)?(\d+)?$")
_RA = {"ra", "radeg", "raj2000", "raicrs", "alpha", "alphaj2000", "rightascension"}
_DEC = {"dec", "decdeg", "dej2000", "decj2000", "deicrs", "decicrs", "delta", "deltaj2000", "declination"}
def _key(name):
    """Lower-case name without separators, units in brackets or column numbers: 'X (3)' -> 'x3'."""
    return re.sub(r"[^0-9a-z]", "", re.sub(r"\[[^\]]*\]", "", str(name).lower()))


def _tokens(name):
    return [t for t in re.split(r"[^0-9a-z]+", re.sub(r"\[[^\]]*\]", "", str(name).lower())) if t]


def _is_magnitude(token):
    return token.startswith("mag") or token.endswith("mag")


def _is_error(tokens):
    first = tokens[0] if tokens else ""
    return first == "e" or any(t in ("err", "error", "errors", "sig", "sigma", "unc", "uncertainty") or
                               t.startswith(("err", "sig", "unc")) or t.endswith(("err", "error")) or
                               (t.startswith("mag") and t[3:].startswith(("err", "sig", "unc"))) for t in tokens)


# Common photometric band names: SDSS/Pan-STARRS/LSST, Johnson-Cousins, 2MASS, Gaia, WISE, GALEX, HST/JWST filters.
_BAND = re.compile(r"^(?:[ugrizy]|[UBVRIJHKGY]|Ks|KS|BP|RP|W[1-4]|NUV|FUV|[Ff]\d{3,4}[A-Za-z]{1,2}\d?)$")
# Words that may follow a band name in a magnitude column: g_psf, V_auto, F606W_vega, r_ap3.
_QUALIFIER = re.compile(r"^(?:psf|ap|aper|apr|auto|iso|kron|petro|model|cmodel|fib|fiber|best|mean|vega|ab|st|tot|total"
                        r"|corr|cor|cal|inst|calib)\d*$")


def _band_magnitude(name):
    """Whether a column is named like a band magnitude: a band name, optionally with qualifier words."""
    parts = [t for t in re.split(r"[^0-9A-Za-z]+", re.sub(r"\[[^\]]*\]", "", str(name))) if t]
    return bool(parts) and bool(_BAND.match(parts[0])) and all(_QUALIFIER.match(t.lower()) for t in parts[1:])


def _band_error(magnitude, columns, keys):
    """Uncertainty column of a band magnitude: e_g, eg_psf, g_err, gerr, sig_V ..."""
    k = keys[magnitude]
    names = [p+k for p in ("e", "err", "sig", "sigma", "unc", "d")] + [k+s for s in ("err", "error", "sig", "sigma", "unc")]
    return next((c for name in names for c in columns if c != magnitude and keys[c] == name), "")


def _sky_name(key, names):
    return key in names or key.rstrip("0123456789") in names


def suggest_roles(columns):
    """Editable role proposals from column names alone, without any survey-specific name.

    X/Y: a pair of columns named x/y with the same optional qualifier or number
    (x, xpix, X_IMAGE, xcentroid, XCENTER, "x(3)" / "y(4)" ...). RA/Dec: common generic
    spellings (ra, ra_deg, RAJ2000, alpha, dec, DEJ2000, delta ...). Magnitude: the
    first column with a word starting or ending in "mag" (mag, Vmag, MAG_AUTO,
    F606W_mag) and no error or flag word; its error: a column with such a word and
    an error word (err, sigma, unc, e_ prefix), preferring one that contains the
    magnitude's name, or MERR beside MAG (IRAF/DAOPHOT). Without such a column, the first column named like a band
    (g, r_psf, V, Ks, F606W, W1), with its error named e_g, eg_psf, g_err ...
    The band label itself is never guessed: it declares comparability.
    """
    columns = [str(c) for c in columns or ()]
    keys = {c: _key(c) for c in columns}
    tokens = {c: _tokens(c) for c in columns}
    x = y = ""
    for candidate in columns:
        found = _X.match(keys[candidate])
        if not found:
            continue
        qualifier = found.group(1) or ""
        partner = next((c for c in columns if c != candidate and re.fullmatch(r"y"+re.escape(qualifier)+r"\d*", keys[c])), "")
        if partner:
            x, y = candidate, partner
            break
    ra = next((c for c in columns if _sky_name(keys[c], _RA)), "")
    dec = next((c for c in columns if _sky_name(keys[c], _DEC)), "")
    def magnitude_like(c):
        return any(_is_magnitude(t) for t in tokens[c]) and not any(t.startswith(("flag", "lim")) for t in tokens[c])
    magnitude = next((c for c in columns if magnitude_like(c) and not _is_error(tokens[c])), "")
    if not magnitude:
        # No "mag" word: a column named like a band (g, r_psf, V, F606W), not used for positions.
        used = {x, y, ra, dec}
        magnitude = next((c for c in columns if c not in used and _band_magnitude(c)), "")
        error = _band_error(magnitude, columns, keys) if magnitude else ""
        return {"x": x, "y": y, "ra": ra, "dec": dec, "magnitude": magnitude, "error": error}
    stem = keys.get(magnitude, "")
    band = stem.replace("mag", "")  # e.g. "f606w" for F606W_mag, so that F606W_err is found too
    # IRAF/DAOPHOT write MERR beside MAG (MERR1 beside MAG1).
    merr = stem.replace("mag", "merr", 1) if "mag" in stem else None
    errors = [c for c in columns if c != magnitude and _is_error(tokens[c]) and
              (magnitude_like(c) or (len(band) > 1 and band in keys[c]) or keys[c] == merr)]
    error = next((c for c in errors if stem and stem in keys[c]), errors[0] if magnitude and errors else "")
    return {"x": x, "y": y, "ra": ra, "dec": dec, "magnitude": magnitude, "error": error}

# Exact values that catalogs commonly use for a missing magnitude or uncertainty.
SENTINELS = (0., 99., 99.9, 99.99, 99.999, 99.9999, -99., -99.9, -99.99, -99.999, -99.9999, 999., -999., 9999., -9999.,
             9.999, 9.9999)  # DAOPHOT writes 9.9999 for a missing uncertainty


def suggest_sentinels(values, *, fraction=.005, minimum=5):
    """Return sentinel-like magnitudes repeated in at least fraction of rows (and minimum rows).

    Physical magnitudes are almost never repeated exactly thousands of times;
    such values (e.g. 0.0000 in HST catalogs) would otherwise rank first in the
    initialization sample, and averaged as measurements in combinations.
    """
    return list(repeated_sentinels(*sentinel_counts(values), fraction=fraction, minimum=minimum))


def sentinel_counts(values):
    """(finite values, occurrences of each of SENTINELS): add them up to examine a column in blocks."""
    values = np.asarray(values, float)
    values = values[np.isfinite(values)]
    return len(values), np.array([np.count_nonzero(values == s) for s in SENTINELS])


def repeated_sentinels(rows, counts, *, fraction=.005, minimum=5):
    """{sentinel: occurrences} for those repeated in at least fraction of rows (and minimum rows)."""
    limit = max(minimum, fraction*rows)
    return {s: int(n) for s, n in zip(SENTINELS, counts) if rows and n >= limit}


def photometric_columns(columns):
    """Columns named like magnitudes or their uncertainties, by the same rules as suggest_roles.

    Positions (x, y, RA, Dec) are excluded even when named like a band ("y").
    An uncertainty is a column with an error word whose other words name a band
    (F606W_err, e_g, sig_V_psf) or that contains a "mag" word (magerr, e_Vmag).
    """
    columns = [str(c) for c in columns]
    roles = suggest_roles(columns)
    positions = {roles[k] for k in ("x", "y", "ra", "dec")}
    words = ("e", "err", "error", "errors", "sig", "sigma", "unc", "uncertainty", "rms")

    def photometric(c):
        tokens = _tokens(c)
        if any(t.startswith(("flag", "lim")) for t in tokens):
            return False
        if any(_is_magnitude(t) for t in tokens) or _band_magnitude(c):
            return True
        parts = [t for t in re.split(r"[^0-9A-Za-z]+", re.sub(r"\[[^\]]*\]", "", c)) if t]
        rest = [t for t in parts if t.lower() not in words]
        return _is_error(tokens) and len(rest) < len(parts) and bool(rest) and _band_magnitude("_".join(rest))
    return [c for c in columns if c not in positions and photometric(c)]


def mask_placeholders(catalog, columns):
    """Treat repeated missing-value markers in these numeric columns as missing.

    Returns (catalog, found) with found = {column: (values, rows)}. The markers are
    added to metadata["null_values"], so that sources replayed from a saved recipe
    read them as missing too. The input catalog is not changed; without markers it
    is returned as is. Columns kept as text (exact digits) stay text, with the
    markers missing.
    """
    found, hits = {}, {}
    for column in dict.fromkeys(c for c in columns if c):
        if column not in catalog.table:
            continue
        series = catalog.table[column]
        if not (pd.api.types.is_numeric_dtype(series.dtype) or pd.api.types.is_string_dtype(series.dtype)):
            continue
        values = pd.to_numeric(series, errors="coerce").to_numpy(float, na_value=np.nan)
        markers = suggest_sentinels(values)
        if markers:
            hits[column] = np.isin(values, markers)
            found[column] = (markers, int(hits[column].sum()))
    if not found:
        return catalog, found
    rules = {k: list(v) for k, v in (catalog.metadata.get("null_values") or {}).items()}
    for column, (markers, _) in found.items():
        rules[column] = list(dict.fromkeys([*rules.get(column, []), *markers]))
    table = catalog.table.copy()
    for column, hit in hits.items():
        series = table[column]
        table[column] = (series.astype(float) if pd.api.types.is_numeric_dtype(series.dtype) else series).mask(hit)
    return replace(catalog, table=table, metadata={**catalog.metadata, "null_values": rules}), found


def describe_placeholders(found):
    """'F606W_mag: 99.999 treated as missing (20 rows)' for each masked column."""
    return [f"{c}: {format_values(m)} treated as missing ({n} rows)" for c, (m, n) in found.items()]


def format_values(values):
    return ", ".join(f"{v:g}" for v in values)


@dataclass(frozen=True)
class ColumnRoles:
    spatial: str = "None"
    x: str = ""
    y: str = ""
    unit: str = "pixel"
    magnitude: str = ""
    error: str = ""
    priority: str = ""
    priority_exclude: str = ""
    band: str = ""
    # Optional positional uncertainties (any provider): form, up to three columns, unit.
    pos_err_form: str = ""
    pos_err_a: str = ""
    pos_err_b: str = ""
    pos_err_c: str = ""
    pos_err_unit: str = ""
    pos_err_percent: str = ""
    pos_err_ra: str = "cos_dec"

    @property
    def sampling(self):
        """Effective initialization ranking column: explicit priority, else the magnitude."""
        return self.priority or self.magnitude

    @classmethod
    def from_catalog(cls, catalog):
        saved = catalog.metadata.get("gui_column_roles")
        if saved is not None:return cls(**saved)
        guess = suggest_roles(c for c in catalog.table if c != catalog.id_column)
        x, y, mag = guess["x"], guess["y"], guess["magnitude"]
        return cls("Sky" if catalog.sky else "XY" if x else "None",x,y,magnitude=mag,priority=mag)

    def validate(self,catalog):
        if self.spatial not in ("None","Sky","XY"):raise CatalogError("Choose None, Sky or XY as the spatial reference.")
        if self.spatial == "Sky" and catalog.sky is None:raise CatalogError("Sky reference requires both RA and Dec columns.")
        if bool(self.x) != bool(self.y) or (self.x and self.x == self.y):raise CatalogError("Select two distinct X/Y columns, or leave both blank.")
        if self.spatial == "XY" and not self.x:raise CatalogError("XY reference requires both native coordinate columns.")
        for name in (self.x,self.y,self.magnitude,self.error,self.priority):
            if name and name not in catalog.table:raise CatalogError(f"Column does not exist: {name}")
            if name and name == catalog.id_column:raise CatalogError("The identifier column cannot also be a spatial or photometric measurement.")
        if not self.unit.strip():raise CatalogError("Declare the native plane unit, usually pixel.")
        if self.error and not self.magnitude:raise CatalogError("Choose a magnitude column before its uncertainty.")
        self.excluded_priorities()
        if self.priority_exclude.strip() and self.priority_exclude.strip().lower()!="none" and not self.sampling:
            raise CatalogError("Select a magnitude or sampling priority column before excluding priority values.")
        self._validate_position_errors(catalog)
        return self

    def excluded_priorities(self):
        if self.priority_exclude.strip().lower()=="none":return []
        try:
            values=[float(v.strip()) for v in self.priority_exclude.split(",") if v.strip()]
        except ValueError as exc:
            raise CatalogError("Ignored priorities must be comma-separated numbers, for example 0, 99.999.") from exc
        if not np.isfinite(values).all():raise CatalogError("Ignored priorities must be finite numbers.")
        return values

    def priority_values(self,catalog,column=None):
        column=self.sampling if column is None else column
        if not column:return None
        values=catalog.table[column].to_numpy(float,na_value=np.nan,copy=True)
        excluded=self.excluded_priorities() if column==self.sampling else []
        if excluded:values[np.isin(values,excluded)]=np.nan
        return values

    def _position_columns(self):
        return [c for c in (self.pos_err_a, self.pos_err_b, self.pos_err_c) if c]

    def _validate_position_errors(self, catalog):
        form = self.pos_err_form
        if form not in POSITION_FORMS:
            raise CatalogError("Unknown positional-uncertainty form.")
        if not form:
            return
        columns = self._position_columns()
        if len(columns) not in POSITION_FORMS[form] or [self.pos_err_a, self.pos_err_b, self.pos_err_c][:len(columns)] != columns:
            raise CatalogError(f"The {form} positional uncertainty needs {' or '.join(map(str, POSITION_FORMS[form]))} "
                               "columns, filled from the first.")
        for name in columns:
            if name not in catalog.table:raise CatalogError(f"Column does not exist: {name}")
        if not self.pos_err_unit.strip():
            raise CatalogError("Declare the unit of the positional uncertainties (e.g. mas, arcsec or pixel).")
        if form == "confidence":
            try:percent = float(self.pos_err_percent)
            except ValueError:percent = float("nan")
            if not 0 < percent < 100:raise CatalogError("A confidence radius needs its percentage, between 0 and 100.")
        if self.pos_err_ra not in ("cos_dec", "angle", "time_seconds"):
            raise CatalogError("RA uncertainty convention must be cos_dec, angle or time_seconds.")

    def position_errors(self, catalog, unit, *, dec_deg=None):
        """Declared positional covariances (xx, yy, xy) in ``unit``, or None without a declaration.

        Angular uncertainties convert to any angular unit (x = east, y = north);
        others must be declared in ``unit`` itself (e.g. pixel)."""
        if not self.pos_err_form:
            return None
        from astropy import units as u
        from .probabilistic import position_covariance
        declared = self.pos_err_unit.strip()
        try:
            angular = u.Unit(declared).physical_type == "angle"
        except ValueError:
            angular = False  # e.g. a native plane unit such as "pixel" spelled freely
        if declared == unit:
            factor = 1.
        else:
            try:
                factor = float((1*u.Unit(declared)).to_value(u.Unit(unit)))
            except (ValueError, u.UnitConversionError) as exc:
                raise CatalogError(f"Positional uncertainties in {declared} cannot be used in a {unit} plane.") from exc
        values = [np.array(pd.to_numeric(catalog.table[c], errors="coerce"), dtype=float) for c in self._position_columns()]
        convention = self.pos_err_ra if angular and self.pos_err_form == "axis" else "cos_dec"
        if convention != "cos_dec" and dec_deg is None:
            raise CatalogError("RA uncertainties in angle or time need the declination.")
        return position_covariance(self.pos_err_form, *values, unit_factor=factor, ra=convention, dec_deg=dec_deg,
                                   percent=float(self.pos_err_percent) if self.pos_err_form == "confidence" else None)

    def apply(self,catalog):
        self.validate(catalog)
        catalog.metadata["gui_column_roles"] = asdict(self)
        return catalog

    def columns(self,catalog):
        if self.spatial == "Sky" and catalog.sky:return (catalog.sky.ra,catalog.sky.dec)
        if self.spatial == "XY" and self.x and self.y:return (self.x,self.y)
        raise CatalogError("Assign a spatial reference in Catalogs → Column roles first.")

    def spatial_spec(self,catalog):
        return {"spatial":self.spatial,"x":self.x,"y":self.y,"unit":self.unit,
                "sky":asdict(catalog.sky) if catalog.sky else None}

    def description(self,catalog):
        if self.spatial == "Sky" and catalog.sky:spatial=f"{catalog.sky.ra} / {catalog.sky.dec} → TAN [arcsec]"
        elif self.spatial == "XY":spatial=f"{self.x} / {self.y} [{self.unit}]"
        else:spatial="spatial reference not assigned"
        sampling=self.priority or (f"{self.magnitude} (magnitude)" if self.magnitude else "spatial sample")
        if self.priority_exclude.strip() and self.priority_exclude.strip().lower()!="none":sampling+=f" (ignore {self.priority_exclude})"
        band=f" [{self.band}]" if self.band.strip() else ""
        return f"{spatial} · photometry: {self.magnitude or 'not assigned'}{band} · sampling: {sampling}"


def with_placeholders(catalog):
    """Missing-value markers in magnitude and uncertainty columns become missing; return (catalog, notes)."""
    roles = ColumnRoles.from_catalog(catalog)
    columns = [*photometric_columns(c for c in catalog.table if c != catalog.id_column), roles.magnitude, roles.error]
    catalog, found = mask_placeholders(catalog, columns)
    return catalog, describe_placeholders(found)
