"""Versioned combination recipes shared by desktop, CLI and notebooks.

Input catalogs and association indices reside in RAM. iter_batches bounds the
working arrays, not the total resident data. execute additionally collects the
entire result. No claim of out-of-core matching is made by this module.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4

import numpy as np
import pandas as pd
from astropy import units as u

from .associations import AssociationSet, CombinationError
from .catalog import Catalog
from .errors import CancelledError
from .expressions import ExpressionPlan, Evaluator, valid
from .io import read_catalog, read_export, write_catalog
from .resources import resolve_working_memory, working_memory_settings
from .photometry import combine_photometry


def _fingerprint(catalog):
    """Bind a recipe to scientific table content, original row identity and units."""
    digest = hashlib.sha256()
    digest.update(json.dumps({"columns": list(catalog.table), "dtypes": [str(t) for t in catalog.table.dtypes],
                              "id": catalog.id_column, "units": catalog.metadata.get("units", {}),
                              "sky": asdict(catalog.sky) if catalog.sky else None}, sort_keys=True).encode())
    digest.update(pd.util.hash_pandas_object(catalog.table, index=False).to_numpy().tobytes())
    digest.update(catalog.source_rows.tobytes())
    return digest.hexdigest()


def input_column_specs(selection, catalogs, *, reference="a", taken=()):
    """Recipe column specs copying input columns unchanged.

    selection maps a catalog alias to the column names to copy. Reference columns
    keep their names; the others get the alias as suffix (mag -> mag_b). Names
    already used (taken, or by an earlier column) get a numeric suffix, and the
    copies never add propagated _ERR columns (copy the uncertainty column too).
    Internal generated row identifiers are skipped.
    """
    import re
    used, specs = set(taken), []
    for alias, columns in selection.items():
        catalog = catalogs[alias]
        generated = catalog.metadata.get("generated_id_column") if catalog.metadata.get("generated_id") else None
        for column in columns:
            if column not in catalog.table or column == generated or str(column).startswith("_catapack"):
                continue
            base = str(column) if alias == reference else f"{column}_{alias}"
            name, number = base, 2
            while name in used or name == "object_id" or ".__" in name:
                name = f"{base}_{number}"; number += 1
            used.add(name)
            reference_text = f"{alias}.{column}"
            plain = re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", reference_text) and "`" not in reference_text
            specs.append({"name": name, "expression": reference_text if plain else f"`{reference_text}`",
                          "uncertainty": False})
    # An output called x_ERR next to an output x would collide with x's propagated uncertainty.
    names = {spec["name"] for spec in specs} | used
    for spec in specs:
        if spec["name"].endswith("_ERR") and spec["name"][:-4] in names:
            spec["name"] = f"{spec['name']}_input"
    return specs


@dataclass
class CombinationResult:
    """Collected combined Catalog and evaluation summary, with table/write access.

    execute() returns this in-memory result. Use recipe.iter_batches() or a disk
    dataset writer when collecting the complete output would exceed available RAM.
    """
    catalog: Catalog
    summary: dict

    @property
    def table(self):
        """Return the in-memory pandas table of the computed combined catalog."""
        return self.catalog.table

    def write(self, path, *, overwrite=False):
        """Write the complete computed catalog with supported metadata; protect existing output unless overwrite=True."""
        return write_catalog(self.catalog, path, overwrite=overwrite)


@dataclass
class CombinationRecipe:
    """Columns are named expression specs or explicit photometry specs.

    Expression specs contain name, expression, optional unit/statistics options
    (statistics may set ``space="flux"`` to average magnitudes in flux).
    Photometry specs contain name and a photometry mapping with values, optional
    errors and averaging space (band/system labels are optional documentation).

    uncertainties maps a measurement column name to its uncertainty column name,
    in every catalog that has both; Column roles pair each catalog's magnitude
    with its uncertainty automatically. When every measurement an output depends
    on has an uncertainty, the output gains a ``<name>_ERR`` column with the
    first-order propagated uncertainty (independent errors), unless the spec sets
    ``"uncertainty": false`` (e.g. a copied input column whose error is copied too).
    No calibration is inferred.

    By default the output holds object_id, each catalog's source ID (``a.__id``),
    the output columns and their ``_ERR`` uncertainties. ``detail_columns=True``
    adds each catalog's source row (``a.__row``) and the statistics diagnostics of
    every output (``name.__stat1_value``, ``_error``, ``_scatter``, counts and the
    per-measurement ``used`` flags).
    """
    columns: list[dict]
    selection: str | None = None
    statistics: dict = field(default_factory=lambda: {"sigma": None, "min_count": 1})
    schema_version: int = 1
    uncertainties: dict | None = None
    detail_columns: bool = False

    def __post_init__(self):
        # Copy through JSON to isolate mutable callers and reject Python objects.
        try:
            payload = json.loads(json.dumps({"columns": self.columns, "statistics": self.statistics}, allow_nan=False))
        except (ValueError, TypeError) as exc:
            raise CombinationError("Recipe must contain finite JSON values.") from exc
        self.columns, self.statistics = payload["columns"], payload["statistics"]
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise CombinationError("Unsupported recipe schema_version.")
        if not isinstance(self.columns, list) or not self.columns:
            raise CombinationError("At least one output column is required.")
        names = []
        for spec in self.columns:
            if not isinstance(spec, dict) or set(spec)-{"name", "expression", "photometry", "unit", "statistics", "uncertainty"}:
                raise CombinationError("Unknown output column option.")
            name = spec.get("name")
            if not isinstance(name, str) or not name.strip() or ".__" in name or name == "object_id":
                raise CombinationError("Output names must be nonempty and cannot use provenance names/object_id.")
            if ("expression" in spec) == ("photometry" in spec):
                raise CombinationError(f"{name}: choose expression or photometry.")
            names.append(name)
        if len(set(names)) != len(names):
            raise CombinationError("Output column names must be unique.")
        if type(self.detail_columns) is not bool:
            raise CombinationError("detail_columns must be true or false.")
        if self.selection is not None and not isinstance(self.selection, str):
            raise CombinationError("selection must be an expression string.")
        if self.uncertainties is not None and (not isinstance(self.uncertainties, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and k and v for k, v in self.uncertainties.items())):
            raise CombinationError("uncertainties must map measurement column names to uncertainty column names.")
        errors = {f"{n}_ERR" for n in names} & set(names)
        if errors:
            raise CombinationError(f"Output names ending in _ERR are reserved for uncertainties: {', '.join(sorted(errors))}.")
        allowed = {"sigma", "min_count", "max_iter", "invalid_errors", "space"}
        if not isinstance(self.statistics, dict) or set(self.statistics)-allowed:
            raise CombinationError("Unknown statistics option.")
        for spec in self.columns:
            if "statistics" in spec and (not isinstance(spec["statistics"], dict) or set(spec["statistics"])-allowed):
                raise CombinationError("Unknown per-column statistics option.")
        for options in [self.statistics]+[spec.get("statistics", {}) for spec in self.columns]:
            if options.get("space", "magnitude") not in ("magnitude", "flux"):
                raise CombinationError("space must be 'magnitude' or 'flux'.")

    @classmethod
    def from_catacomb(cls, expressions, *, names=None, selection=None, **kwargs):
        """Parse supported CataComb expressions into a recipe, optionally providing output names and an object selection.
        
        Expressions are interpreted by the restricted expression engine; arbitrary Python is not executed."""
        parts = expressions.split(";")
        if any(not x.strip() for x in parts):
            raise CombinationError("Empty CataComb output expression.")
        names = names or [f"column_{i+1}" for i in range(len(parts))]
        if len(names) != len(parts):
            raise CombinationError("Supply one output name per semicolon-separated expression.")
        return cls([{"name": n, "expression": x.strip()} for n, x in zip(names, parts)], selection, **kwargs)

    def to_dict(self):
        """Return a JSON-compatible recipe definition; saving source-bound provenance requires save()."""
        return asdict(self)

    def _compile(self, associations):
        plans = []
        for spec in self.columns:
            if "expression" in spec:
                plans.append(ExpressionPlan(spec["expression"], associations, uncertainties=self.uncertainties))
            else:
                config = spec["photometry"]
                if not isinstance(config, dict):
                    raise CombinationError("photometry must be an object.")
                allowed = {"values", "errors", "comparable", "band", "system", "space", "sigma", "min_count",
                           "max_iter", "invalid_errors", "zero_point"}
                if set(config)-allowed:
                    raise CombinationError("Unknown photometry option.")
                values, errors = config.get("values"), config.get("errors")
                if not isinstance(values, list) or not values or not all(isinstance(x, str) for x in values):
                    raise CombinationError("Photometry values must be a nonempty reference list.")
                if errors is not None and (not isinstance(errors, list) or len(errors) != len(values)):
                    raise CombinationError("Supply one uncertainty reference per measurement.")
                vp = [ExpressionPlan(x, associations) for x in values]
                ep = [ExpressionPlan(x, associations) for x in errors] if errors is not None else []
                if any(p.node[0] != "column" for p in vp+ep):
                    raise CombinationError("Photometry lists require single physical column references.")
                plans.append((vp, ep))
        selection = ExpressionPlan(self.selection, associations, selection=True) if self.selection else None
        return plans, selection

    def inspect(self, associations, *, batch_size=None, working_memory_mb=None):
        """Validate expressions against associations and return planned columns/counts without collecting the full output.

        Objects per block come from ``batch_size`` when given; otherwise they are
        derived from ``working_memory_mb`` (default: catapack.set_working_memory or
        the automatic value). Both bound numeric evaluation buffers, not total process memory."""
        plans, selection = self._compile(associations)
        refs = set()
        numbers = selection is not None and selection.uses_numbers
        width = 1
        for plan in plans:
            children = [plan] if isinstance(plan, ExpressionPlan) else plan[0]+plan[1]
            for child in children:
                refs.update(child.references)
                numbers |= child.uses_numbers
                width += len(child.references)+1
        if selection:
            refs.update(selection.references)
        if batch_size is not None and (type(batch_size) is not int or batch_size < 1):
            raise CombinationError("batch_size must be a positive integer.")
        # Planning estimate for numeric temporaries. Object strings, libraries,
        # allocator overhead, resident inputs and collected outputs are separate.
        per_row = max(1024, 128*(width+len(self.columns)*10))
        if working_memory_mb is not None and (isinstance(working_memory_mb, bool) or
                not isinstance(working_memory_mb, (int, float)) or not np.isfinite(working_memory_mb) or working_memory_mb <= 0):
            raise CombinationError("working_memory_mb must be positive.")
        working_memory_mb = resolve_working_memory(working_memory_mb)
        if batch_size is None:
            batch_size = working_memory_settings()["rows_per_block"]
        if batch_size is None:
            batch_size = int(working_memory_mb*1024**2)//per_row
            if batch_size < 1:
                raise CombinationError("Working memory target is too small for even one object.")
        return {"objects": len(associations), "uses_catalog_numbers": numbers, "catalogs": list(associations.catalogs), "join": associations.join,
                "required_columns": {a: sorted(c for alias, c in refs if alias == a) for a in associations.catalogs},
                "batch_size": batch_size, "working_memory_mb": working_memory_mb,
                "estimated_numeric_workspace_bytes": per_row*min(batch_size, len(associations)),
                "resident_input_bytes": sum(int(c.table.memory_usage(deep=True).sum())+c.source_rows.nbytes for c in associations.catalogs.values())
                                        + int(associations.indices.memory_usage(deep=True).sum()),
                "memory_scope": "Inputs and association indices remain in RAM; estimate is not a hard process memory limit."}

    def iter_batches(self, associations, *, batch_size=None, working_memory_mb=None, cancel=None, limit=None):
        """Yield Catalog blocks. limit caps examined objects for previews only."""
        report = self.inspect(associations, batch_size=batch_size, working_memory_mb=working_memory_mb)
        batch_size = report["batch_size"]
        plans, selection = self._compile(associations)
        if limit is not None and (type(limit) is not int or limit < 0):
            raise CombinationError("Preview limit must be a nonnegative integer.")
        total = min(len(associations), limit) if limit is not None else len(associations)
        source_id = f"combination:{uuid4()}"
        starts = range(0, total, batch_size) if total else [0]
        for start in starts:
            if cancel and cancel():
                raise CancelledError("Combination cancelled.")
            stop = min(total, start+batch_size)
            frame = associations.provenance(start, stop)
            if not self.detail_columns:
                frame = frame.drop(columns=[c for c in frame if c.endswith(".__row")])
            units, diagnostics, propagated = {}, {}, {}
            for spec, plan in zip(self.columns, plans):
                name = spec["name"]
                try:
                    if isinstance(plan, ExpressionPlan):
                        value, stats = plan.evaluate(start, stop, options={**self.statistics, **spec.get("statistics", {})})
                        values, unit = value.data, value.unit
                        if value.error is not None and spec.get("uncertainty", True):
                            propagated[f"{name}_ERR"] = value.error
                        for label, item in stats.items():
                            for key, series in item["table"].items():
                                diagnostics[f"{name}.__{label}_{key}"] = series.to_numpy()
                                if item["unit"] is not None and key in ("value", "scatter", "error"):
                                    units[f"{name}.__{label}_{key}"] = str(item["unit"])
                            for i in range(item["used_mask"].shape[1]):
                                diagnostics[f"{name}.__{label}_used_{i+1}"] = item["used_mask"][:, i]
                    else:
                        vp, ep = plan
                        evaluator = Evaluator(associations, start, stop, {})
                        vv = [p.evaluate(start, stop)[0] for p in vp]
                        ee = [p.evaluate(start, stop)[0] for p in ep]
                        for value in vv+ee:
                            evaluator.numeric(value)
                            if value.unit is not None and not value.unit.is_equivalent(u.mag):
                                raise CombinationError("Photometry inputs must be magnitudes with magnitude uncertainties.")
                        array = np.column_stack([evaluator.numeric(v)*(v.unit.to(u.mag) if v.unit else 1.) for v in vv])
                        errors = np.column_stack([evaluator.numeric(v)*(v.unit.to(u.mag) if v.unit else 1.) for v in ee]) if ee else None
                        config = {k: v for k, v in spec["photometry"].items()
                                  if k not in ("values", "errors", "comparable", "band", "system")}
                        fit = combine_photometry(array, errors=errors, **{"sigma": None, **config})
                        values, unit = fit.table.value.to_numpy(), u.mag
                        if ee and spec.get("uncertainty", True):
                            propagated[f"{name}_ERR"] = fit.table.error.to_numpy()
                        diagnostics.update({f"{name}.__{key}": s.to_numpy() for key, s in fit.table.items() if key != "value"})
                        units.update({f"{name}.__{key}": "mag" for key in ("error", "scatter")})
                        for i in range(fit.used_mask.shape[1]):
                            diagnostics[f"{name}.__used_{i+1}"] = fit.used_mask[:, i]
                    dtype = plan.output_dtype if isinstance(plan, ExpressionPlan) else "float64"
                    value_unit = unit
                    if spec.get("unit"):
                        declared = u.Unit(spec["unit"])
                        if unit is not None:
                            factor = unit.to(declared)
                            if factor != 1:
                                values = np.array([np.nan if pd.isna(v) else float(v) for v in values])*factor
                                dtype = "float64"
                        unit = declared
                    values = pd.array(values, dtype=dtype) if dtype != "float64" else np.array(
                        [np.nan if pd.isna(v) else float(v) for v in values], dtype=float)
                    frame[name] = values
                    if unit is not None:
                        units[name] = str(unit)
                    if f"{name}_ERR" in propagated:
                        if f"{name}_ERR" in frame:
                            raise CombinationError(f"{name}_ERR is already an output column.")
                        error = np.array(propagated[f"{name}_ERR"], dtype=float)
                        if spec.get("unit") and unit is not None and value_unit is not None:
                            error = error*value_unit.to(unit)
                        frame[f"{name}_ERR"] = error
                        if unit is not None:
                            units[f"{name}_ERR"] = str(unit)
                except (ValueError, TypeError, KeyError) as exc:
                    raise CombinationError(f"Output {name!r}: {exc}") from exc
            if self.detail_columns:
                for key, value in diagnostics.items():
                    frame[key] = value
            units = {key: unit for key, unit in units.items() if key in frame}
            rows = np.arange(start, stop, dtype=np.int64)
            if selection:
                selected, _ = selection.evaluate(start, stop, options=self.statistics)
                mask = Evaluator(associations, start, stop, {}).truth(selected)
                frame, rows = frame.loc[mask].reset_index(drop=True), rows[mask]
            warnings = [w for plan in plans if isinstance(plan, ExpressionPlan) for w in plan.warnings]
            metadata = {"recipe": self.to_dict(), "units": units, "warnings": warnings,
                        "associations": {"reference": associations.reference,
                        "join": associations.join, "sources": {a: {"source_id": c.source_id, "metadata": c.metadata}
                                                               for a, c in associations.catalogs.items()}},
                        "uncertainty_note": "Formal weighted errors assume independent measurements; systematic errors are not inferred.",
                        "execution": report}
            yield Catalog(frame, "object_id", source_id=source_id, source_rows=rows, metadata=metadata)

    def execute(self, associations, **kwargs):
        """Collect all results. Use iter_batches when the output is large."""
        chunks = list(self.iter_batches(associations, **kwargs))
        frame = pd.concat([x.table for x in chunks], ignore_index=True)
        catalog = Catalog(frame, "object_id", source_id=chunks[0].source_id, source_rows=np.concatenate([c.source_rows for c in chunks]),
                          metadata=chunks[0].metadata)
        return CombinationResult(catalog, {"objects_input": len(associations), "objects_output": len(catalog),
                                          "columns": list(catalog.table), "execution": catalog.metadata["execution"]})

    def write_dataset(self, associations, directory, *, format="parquet", **kwargs):
        """Export blocks without collecting the full result; publish only on success.

        Each part is an ordinary CataPack export, with a manifest listing part
        order and row counts. The directory must be new, including on retry.
        Inputs and the association map still reside in memory.
        """
        suffixes = {"parquet": ".parquet", "csv": ".csv", "tsv": ".tsv", "txt": ".txt", "fits": ".fits", "hdf5": ".h5"}
        if format not in suffixes:
            raise CombinationError("Unsupported dataset part format.")
        directory = Path(directory).resolve()
        if directory.exists():
            raise FileExistsError(f"Dataset directory already exists: {directory}")
        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".catapack-", dir=directory.parent) as scratch:
            staged = Path(scratch)/"dataset"
            staged.mkdir()
            parts = []
            for index, block in enumerate(self.iter_batches(associations, **kwargs)):
                name = f"part-{index:06d}{suffixes[format]}"
                write_catalog(block, staged/name)
                parts.append({"path": name, "rows": len(block)})
            manifest = {"schema_version": 1, "complete": True, "format": format, "recipe": self.to_dict(),
                        "objects_input": len(associations), "objects_output": sum(p["rows"] for p in parts), "parts": parts}
            (staged/"manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            # os.rename on Windows refuses an existing destination directory.
            # Recheck also protects an empty directory on platforms that replace it.
            if directory.exists():
                raise FileExistsError(directory)
            os.rename(staged, directory)
        return manifest

    def save(self, path, associations=None, *, sources=None, overwrite=False):
        """Save definition, optionally binding row links and source read options.

        sources[alias] = {path, options: {...}, optional exported: true}.
        Paths are interpreted relative to the recipe. A bound recipe records
        content fingerprints; stale or differently ordered catalogs are rejected.
        In-memory catalogs can be supplied explicitly when loading the recipe.
        """
        payload = {"recipe": self.to_dict()}
        if associations is not None:
            if sources is not None and set(sources) != set(associations.catalogs):
                raise CombinationError("Source descriptors must cover every catalog alias.")
            payload["binding"] = {"reference": associations.reference, "join": associations.join,
                "aliases": list(associations.catalogs), "fingerprints": {a: _fingerprint(c) for a,c in associations.catalogs.items()},
                "indices": {a: s.tolist() for a,s in associations.indices.items()}, "sources": sources}
        serialized = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
        with Path(path).open("w" if overwrite else "x", encoding="utf-8") as stream:
            stream.write(serialized+"\n")
        return Path(path)

    @classmethod
    def load(cls, path, *, catalogs=None):
        """Return (recipe, bound AssociationSet or None). Never executes code."""
        path = Path(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or set(payload)-{"recipe", "binding"} or "recipe" not in payload:
            raise CombinationError("Invalid recipe document.")
        try:
            recipe = cls(**payload["recipe"])
        except TypeError as exc:
            raise CombinationError(f"Invalid recipe fields: {exc}") from exc
        binding = payload.get("binding")
        if binding is None:
            return recipe, None
        if catalogs is None:
            sources = binding.get("sources")
            if not sources or set(sources) != set(binding["aliases"]):
                raise CombinationError("This recipe requires explicit catalogs; no complete source descriptors were saved.")
            catalogs = {}
            for alias in binding["aliases"]:
                source = sources[alias]
                if set(source)-{"path", "options", "exported", "roles"} or "path" not in source:
                    raise CombinationError(f"Invalid source descriptor for {alias}.")
                source_path = Path(source["path"])
                if not source_path.is_absolute():
                    source_path = path.parent/source_path
                options = dict(source.get("options", {}))
                if isinstance(options.get("sky"), dict):
                    from .catalog import SkyColumns
                    options["sky"] = SkyColumns(**options["sky"])
                catalogs[alias] = read_export(source_path) if source.get("exported") else read_catalog(source_path, **options)
                if "roles" in source:
                    from .catalog import SkyColumns
                    roles = dict(source["roles"])
                    if isinstance(roles.get("sky"), dict):
                        roles["sky"] = SkyColumns(**roles["sky"])
                    catalogs[alias] = catalogs[alias].with_columns(**roles)
        if set(catalogs) != set(binding["aliases"]):
            raise CombinationError("Catalog aliases do not match saved recipe.")
        catalogs = {a: catalogs[a] for a in binding["aliases"]}
        for alias, cat in catalogs.items():
            if _fingerprint(cat) != binding["fingerprints"].get(alias):
                raise CombinationError(f"{alias}: source content, schema, units, epoch or row order changed; rebuild associations.")
        frame = pd.DataFrame(binding["indices"], columns=binding["aliases"])
        if not len(frame):
            frame = frame.astype(np.int64)
        associations = AssociationSet(catalogs, frame, binding["reference"], binding["join"])
        recipe._compile(associations)
        return recipe, associations
