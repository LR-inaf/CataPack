"""Shared catalog-level spatial and photometric declarations for the GUI."""
from dataclasses import dataclass, asdict
import re
import numpy as np
from .errors import CatalogError

_X = re.compile(r"^x(pix|pixel|image|img|centroid|cen|c|pos|det)?(\d+)?$")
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


def _sky_name(key, names):
    return key in names or key.rstrip("0123456789") in names


def suggest_roles(columns):
    """Editable role proposals from column names alone, without any survey-specific name.

    X/Y: a pair of columns named x/y with the same optional qualifier or number
    (x, xpix, X_IMAGE, xcentroid, "x(3)" / "y(4)" ...). RA/Dec: common generic
    spellings (ra, ra_deg, RAJ2000, alpha, dec, DEJ2000, delta ...). Magnitude: the
    first column with a word starting or ending in "mag" (mag, Vmag, MAG_AUTO,
    F606W_mag) and no error or flag word; its error: a column with such a word and
    an error word (err, sigma, unc, e_ prefix), preferring one that contains the
    magnitude's name.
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
    stem = keys.get(magnitude, "")
    band = stem.replace("mag", "")  # e.g. "f606w" for F606W_mag, so that F606W_err is found too
    errors = [c for c in columns if c != magnitude and _is_error(tokens[c]) and
              (magnitude_like(c) or (len(band) > 1 and band in keys[c]))]
    error = next((c for c in errors if stem and stem in keys[c]), errors[0] if magnitude and errors else "")
    return {"x": x, "y": y, "ra": ra, "dec": dec, "magnitude": magnitude, "error": error}

# Exact values that catalogs commonly use for "missing magnitude".
SENTINELS = (0., 99., 99.9, 99.99, 99.999, 99.9999, -99., -99.9, -99.99, -99.999, -99.9999, 999., -999., 9999., -9999.)


def suggest_sentinels(values, *, fraction=.005, minimum=5):
    """Return sentinel-like magnitudes repeated in at least fraction of rows (and minimum rows).

    Physical magnitudes are almost never repeated exactly thousands of times;
    such values (e.g. 0.0000 in HST catalogs) would otherwise rank first in the
    initialization sample. Used only to pre-fill Ignore priority values.
    """
    values = np.asarray(values, float)
    values = values[np.isfinite(values)]
    if not len(values):
        return []
    limit = max(minimum, fraction*len(values))
    return [s for s in SENTINELS if np.count_nonzero(values == s) >= limit]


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
