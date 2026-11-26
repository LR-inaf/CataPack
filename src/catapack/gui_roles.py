"""Shared catalog-level spatial and photometric declarations for the GUI."""
from dataclasses import dataclass, asdict
import numpy as np
from .errors import CatalogError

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
        names = set(catalog.table)
        x,y = ("x","y") if {"x","y"} <= names else ("","")
        mag = next((c for c in ("phot_g_mean_mag","F606W_mag","mag","magnitude") if c in names),"")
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
