"""Thin command-line client of the public Python API."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

from astropy import units as u

from . import (Catalog, CataPackError, SkyColumns, crossmatch, read_catalog, write_catalog,
               align, transform, project_sky, combine_photometry)


def _measurements(catalog, columns):
    """Float values of these columns, repeated missing-value markers (99.999 ...) as NaN; notes on stderr."""
    from .gui_roles import describe_placeholders, mask_placeholders
    masked, found = mask_placeholders(catalog, columns)
    for note in describe_placeholders(found):
        print(note, file=sys.stderr)
    return masked.table[list(columns)].to_numpy(float, na_value=np.nan)


def _priority(catalog, column):
    return _measurements(catalog, [column])[:, 0] if column else None


def _probabilistic_arguments(args, comparison):
    """alpha and model options for --policy probabilistic (nothing otherwise)."""
    if args.policy != "probabilistic":
        if args.right_mag:
            raise CataPackError("--right-mag applies to --policy probabilistic only.")
        return {}
    if not 0 < args.false_matches < 100:
        raise CataPackError("--false-matches must be a percentage between 0 and 100.")
    options = {}
    if args.right_mag:
        if args.right_mag not in comparison.table:
            raise CataPackError(f"Unknown comparison magnitude column: {args.right_mag}")
        options["comparison_mag"] = comparison.table[args.right_mag].to_numpy(float, na_value=np.nan)
    return {"alpha": args.false_matches/100, "probabilistic": options}


def build_parser():
    parser = argparse.ArgumentParser(prog="catapack", description="CataPack: sky or common-plane catalog matching (no epoch propagation)")
    commands = parser.add_subparsers(dest="command", required=True)
    match = commands.add_parser("match", help="Associate explicitly declared ICRS coordinates")
    for side in ("left", "right"):
        match.add_argument(side)
        match.add_argument(f"--{side}-id", help="Optional external ID; otherwise use local row indices")
        match.add_argument(f"--{side}-ra", default="ra")
        match.add_argument(f"--{side}-dec", default="dec")
        match.add_argument(f"--{side}-ra-unit", default="deg")
        match.add_argument(f"--{side}-dec-unit", default="deg")
        match.add_argument(f"--{side}-epoch", help="Informational position epoch; no propagation")
        match.add_argument(f"--{side}-profile", choices=["hugs"])
        match.add_argument(f"--{side}-format", choices=["csv", "tsv", "whitespace", "fits", "parquet", "hdf5"])
        match.add_argument(f"--{side}-hdu", help="FITS table name or index")
        match.add_argument(f"--{side}-dataset", help="HDF5 table/group path")
    match.add_argument("--frame", choices=["icrs"], help="Explicit interpretation of both coordinate systems")
    match.add_argument("--radius-arcsec", type=float)
    match.add_argument("--policy", choices=["unique", "greedy", "all", "probabilistic"], default="unique",
                       help="probabilistic: accept one-to-one pairs at --false-matches percent (left = reference); "
                            "the radius is then the initial search radius")
    match.add_argument("--false-matches", type=float, default=1.,
                       help="Probabilistic policy: largest expected false-match fraction, in percent (default 1)")
    match.add_argument("--right-mag", help="Probabilistic policy: comparison magnitude column (σ is fitted per magnitude)")
    match.add_argument("--max-candidates", type=int, default=1_000_000)
    match.add_argument("--output", required=True)
    match.add_argument("--results-format", choices=["csv", "txt"], default="csv",
                       help="Result tables as CSV or as space-aligned plain text with a '#' header")
    match.add_argument("--overwrite", action="store_true")
    match.add_argument("--disk", action="store_true", help="Stream sources and results to a new directory")
    match.add_argument("--working-memory-mb", type=float, default=256)
    match.add_argument("--workers", type=int, default=1)
    match.add_argument("--plane",action="store_true",help="Match columns already in a common native/registered plane")
    match.add_argument("--radius",type=float,help="Planar radius in --unit")
    match.add_argument("--unit",default="pixel")
    for side in ("left","right"):
        match.add_argument(f"--{side}-x",default="x")
        match.add_argument(f"--{side}-y",default="y")
    gui = commands.add_parser("gui", help="Open the CataPack desktop interface")
    gui.add_argument("--demo", action="store_true", help="Preselect the supplied catalogs in the working directory")
    recipe_cmd = commands.add_parser("run-recipe", help="Run a saved, source-bound combination recipe")
    recipe_cmd.add_argument("recipe")
    recipe_cmd.add_argument("output", nargs="?", help="Catalog file, or new directory with --stream")
    recipe_cmd.add_argument("--inspect", action="store_true", help="Validate sources and print the execution plan")
    recipe_cmd.add_argument("--preview", type=int, help="Only examine the first N associated objects")
    recipe_cmd.add_argument("--batch-size", type=int, default=10000)
    recipe_cmd.add_argument("--working-memory-mb", type=float, help="Numeric workspace target; inputs still reside in RAM")
    recipe_cmd.add_argument("--stream", action="store_true", help="Write a dataset of result blocks without collecting the output")
    recipe_cmd.add_argument("--part-format", choices=["csv", "tsv", "txt", "parquet", "fits", "hdf5"], default="parquet")
    recipe_cmd.add_argument("--expression", help="Override output with semicolon-separated CataComb expressions")
    recipe_cmd.add_argument("--names", nargs="+", help="Output names for --expression")
    recipe_cmd.add_argument("--selection", help="Override presence/quality selection expression")
    recipe_cmd.add_argument("--overwrite", action="store_true")
    convert = commands.add_parser("convert", help="Convert catalogs, preserving metadata in supported formats")
    combine = commands.add_parser("combine", help="Combine same-band magnitude columns of a table")
    alignment = commands.add_parser("align", help="Find a planar transform by triangles; right/moving to left/reference")
    for cmd in (convert, combine):
        cmd.add_argument("input")
        cmd.add_argument("output")
        cmd.add_argument("--id")
        cmd.add_argument("--profile", choices=["hugs"])
        cmd.add_argument("--hdu")
        cmd.add_argument("--dataset")
        cmd.add_argument("--overwrite", action="store_true")
    combine.add_argument("--columns", nargs="+", required=True, help="Comparable magnitude columns")
    combine.add_argument("--errors", nargs="+")
    combine.add_argument("--space", choices=["magnitude", "flux"], default="magnitude")
    combine.add_argument("--sigma", type=float, default=None, help="Symmetric clipping; disabled by default")
    combine.add_argument("--min-count", type=int, default=2)
    for side in ("moving", "reference"):
        alignment.add_argument(side)
        alignment.add_argument(f"--{side}-id")
        alignment.add_argument(f"--{side}-profile", choices=["hugs"])
        alignment.add_argument(f"--{side}-x", default="x")
        alignment.add_argument(f"--{side}-y", default="y")
        alignment.add_argument(f"--{side}-priority", help="Optional brightness/priority column; lower first")
    alignment.add_argument("--reference-sky", action="store_true", help="Interpret reference X/Y as ICRS degrees, project TAN in arcsec")
    alignment.add_argument("--tolerance", type=float, required=True, help="Reference-plane units (arcsec with --reference-sky)")
    alignment.add_argument("--degree", type=int, default=1, choices=range(1, 10), metavar="1-9",
                           help="Polynomial degree of the plate model (1 = affine)")
    alignment.add_argument("--max-stars", type=int, default=80)
    alignment.add_argument("--max-trials", type=int, default=3000)
    alignment.add_argument("--output", required=True)
    alignment.add_argument("--model")
    alignment.add_argument("--pairs")
    alignment.add_argument("--overwrite", action="store_true")
    alignment.add_argument("--strategy", choices=["triangles", "local", "auto", "icp"], default="triangles")
    alignment.add_argument("--rejection", choices=["clip", "ransac"], default="clip")
    alignment.add_argument("--workers", type=int, default=1)
    alignment.add_argument("--disk", action="store_true", help="Refine source catalogs in a new disk result directory")
    alignment.add_argument("--working-memory-mb", type=float, default=256)
    alignment.add_argument("--initial-model", help="Saved PlateTransform JSON, required by --strategy icp")
    alignment.add_argument("--auto", action="store_true",
                           help="Two-pass Auto-align: --tolerance is the initial search radius; degree, tolerance, "
                                "sample and rejection are chosen from the data (in memory only)")
    alignment.add_argument("--max-degree", type=int, default=7, choices=range(1, 10), metavar="1-9",
                           help="Highest degree Auto-align considers (default 7)")
    wcs = commands.add_parser("solve-wcs", help="Calibrate pixel positions against a supplied ICRS catalog")
    wcs.add_argument("moving"); wcs.add_argument("reference"); wcs.add_argument("output")
    wcs.add_argument("--moving-profile", choices=["hugs"])
    wcs.add_argument("--moving-priority"); wcs.add_argument("--reference-priority")
    wcs.add_argument("--max-stars",type=int,default=100)
    wcs.add_argument("--moving-x", default="x"); wcs.add_argument("--moving-y", default="y")
    wcs.add_argument("--reference-ra", default="ra"); wcs.add_argument("--reference-dec", default="dec")
    wcs.add_argument("--pixel-origin", type=int, choices=[0, 1], required=True)
    wcs.add_argument("--tolerance", type=float, required=True, help="Arcsec discovery tolerance")
    wcs.add_argument("--sip-degree", type=int, choices=[2, 3, 4, 5],
                     help="TAN-SIP distortion order (independent of the alignment degree, which may reach 9)")
    wcs.add_argument("--validation-threshold", type=float, help="Holdout p95 limit in arcsec")
    wcs.add_argument("--strategy", choices=["triangles", "local", "auto"], default="auto")
    from .documentation import TOPICS
    docs = commands.add_parser("docs", help="Open the versioned offline manual")
    docs.add_argument("topic", nargs="?", default="index", choices=sorted(TOPICS))
    docs.add_argument("--list", action="store_true", help="List available topic identifiers")
    docs.add_argument("--path", action="store_true", help="Print the HTML path without opening a browser")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "docs":
        from .documentation import TOPICS, documentation_path, open_documentation
        try:
            if args.list:
                print("\n".join(sorted(TOPICS)))
            elif args.path:
                print(documentation_path(args.topic))
            else:
                open_documentation(args.topic)
            return 0
        except (RuntimeError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if args.command == "gui":
        try:
            from .gui import main as gui_main
            gui_main(demo=args.demo)
        except ImportError as exc:
            if "tkinter" not in str(exc): raise
            print("The GUI requires Tkinter/Tcl/Tk from your Python distributor (Linux: python3-tk). API and CLI remain available.",file=sys.stderr)
            return 2
        return 0
    try:
        if args.command == "solve-wcs":
            from . import solve_wcs
            moving = read_catalog(args.moving, profile=args.moving_profile)
            reference = read_catalog(args.reference, sky=SkyColumns(args.reference_ra, args.reference_dec, "icrs"))
            solution = solve_wcs(moving, reference, pixel_origin=args.pixel_origin,
                moving_columns=(args.moving_x, args.moving_y), tolerance=args.tolerance,
                sip_degree=args.sip_degree, validation_threshold=args.validation_threshold, strategy=args.strategy,
                max_stars=args.max_stars,
                moving_priority=_priority(moving, args.moving_priority),
                reference_priority=_priority(reference, args.reference_priority))
            solution.write(args.output)
            write_catalog(solution.transform(moving), Path(args.output)/"calibrated.parquet")
            print(json.dumps(solution.validation, indent=2))
            return 0
        if args.command == "run-recipe":
            from .combination import CombinationRecipe
            recipe, associations = CombinationRecipe.load(args.recipe)
            if associations is None:
                raise CataPackError("Recipe has no bound sources or associations.")
            if args.expression:
                recipe = CombinationRecipe.from_catacomb(args.expression, names=args.names,
                            selection=args.selection if args.selection is not None else recipe.selection,
                            statistics=recipe.statistics)
            elif args.names:
                raise CataPackError("--names requires --expression.")
            elif args.selection is not None:
                recipe = CombinationRecipe(recipe.columns, args.selection, recipe.statistics)
            options = {"batch_size": args.batch_size, "working_memory_mb": args.working_memory_mb}
            if args.inspect:
                print(json.dumps(recipe.inspect(associations, **options), indent=2))
                return 0
            if not args.output:
                raise CataPackError("Supply an output file/directory, or --inspect.")
            if args.preview is not None:
                options["limit"] = args.preview
            if args.stream:
                if args.overwrite:
                    raise CataPackError("Streamed datasets require a new directory; --overwrite is not supported.")
                summary = recipe.write_dataset(associations, args.output, format=args.part_format, **options)
            else:
                result = recipe.execute(associations, **options)
                result.write(args.output, overwrite=args.overwrite)
                summary = result.summary
            print(json.dumps(summary, indent=2))
            return 0
        if args.command in ("convert", "combine"):
            kwargs = {"id_column": args.id, "profile": args.profile}
            if args.hdu is not None: kwargs["hdu"] = int(args.hdu) if args.hdu.isdigit() else args.hdu
            if args.dataset: kwargs["dataset"] = args.dataset
            catalog = read_catalog(args.input, **kwargs)
            if args.command == "combine":
                if args.errors and len(args.errors) != len(args.columns):
                    raise CataPackError("Supply one error column per magnitude column.")
                result = combine_photometry(_measurements(catalog, args.columns),
                         errors=_measurements(catalog, args.errors) if args.errors else None,
                         space=args.space, sigma=args.sigma, min_count=args.min_count)
                table = result.table.copy()
                table.insert(0, "id", catalog.table[catalog.id_column].to_numpy())
                catalog = Catalog(table, "id", source_id=catalog.source_id, source_rows=catalog.source_rows,
                                  metadata={**catalog.metadata, "photometry": result.config,
                                            "units": {c: "mag" for c in ("value", "error", "scatter")}})
            write_catalog(catalog, args.output, overwrite=args.overwrite)
            print(json.dumps(catalog.summary(), indent=2))
            return 0
        if args.command == "align":
            if args.disk and args.auto:
                raise CataPackError("Auto-align runs in memory; use it on a sample, then --disk with the chosen settings.")
            if args.disk:
                from . import open_catalog, register_sources, PlateTransform
                if args.overwrite: raise CataPackError("Disk results require a new directory; --overwrite is unavailable.")
                sources = [open_catalog(getattr(args,side),id_column=getattr(args,side+"_id"),
                    profile=getattr(args,side+"_profile"),
                    sky=SkyColumns(args.reference_x,args.reference_y,"icrs") if side == "reference" and args.reference_sky else None)
                    for side in ("moving","reference")]
                result=register_sources(*sources,args.output,tolerance=args.tolerance,degree=args.degree,
                    moving_columns=(args.moving_x,args.moving_y),reference_columns=(args.reference_x,args.reference_y),
                    reference_sky=args.reference_sky,strategy=args.strategy,
                    initial_model=PlateTransform.load(args.initial_model) if args.initial_model else None,
                    moving_priority=args.moving_priority,reference_priority=args.reference_priority,
                    workers=args.workers,working_memory_mb=args.working_memory_mb)
                print(json.dumps(result.summary(),indent=2));return 0
            if not args.model or not args.pairs: raise CataPackError("In-memory alignment requires --model and --pairs.")
            paths = [Path(args.output), Path(args.model), Path(args.pairs)]
            if len({str(p.resolve()) for p in paths}) != 3:
                raise CataPackError("Output, model and pairs must be distinct paths.")
            if not args.overwrite and any(p.exists() or Path(str(p)+".catapack.json").exists() for p in paths):
                raise FileExistsError("An alignment output already exists.")
            catalogs = []
            for side in ("moving", "reference"):
                sky = None
                if side == "reference" and args.reference_sky:
                    sky = SkyColumns(args.reference_x, args.reference_y, "icrs")
                catalogs.append(read_catalog(getattr(args, side), id_column=getattr(args, side+"_id"),
                                              profile=getattr(args, side+"_profile"), sky=sky))
            moving, reference = catalogs
            from . import register_catalogs
            from .alignment import PlateTransform
            registered = register_catalogs(moving, reference,
                moving_columns=(args.moving_x, args.moving_y), reference_columns=(args.reference_x, args.reference_y),
                reference_sky=args.reference_sky, tolerance=args.tolerance, degree=args.degree,
                max_stars=args.max_stars, max_trials=args.max_trials, strategy=args.strategy,
                rejection=args.rejection, workers=args.workers,
                initial_model=PlateTransform.load(args.initial_model) if args.initial_model else None,
                moving_priority=_priority(moving, args.moving_priority),
                reference_priority=_priority(reference, args.reference_priority),
                auto_align=args.auto, max_degree=args.max_degree)
            result, output = registered.alignment, registered.catalog
            write_catalog(output, args.output, overwrite=args.overwrite)
            result.model.save(args.model, overwrite=args.overwrite)
            result.pairs.to_csv(args.pairs, index=False)
            print(json.dumps(result.summary(), indent=2))
            return 0
        if args.plane:
            from . import crossmatch_planar
            from . import open_catalog,crossmatch_planar_to_disk
            if args.disk and args.overwrite: raise CataPackError("Disk results require a new directory.")
            reader=open_catalog if args.disk else read_catalog
            if args.radius is None: raise CataPackError("Planar matching requires --radius in the declared --unit.")
            catalogs=[reader(getattr(args,side),id_column=getattr(args,side+"_id"),profile=getattr(args,side+"_profile"),
                         format=getattr(args,side+"_format"),
                         **({"hdu":int(getattr(args,side+"_hdu")) if getattr(args,side+"_hdu").isdigit() else getattr(args,side+"_hdu")} if getattr(args,side+"_hdu") else {}),
                         **({"dataset":getattr(args,side+"_dataset")} if getattr(args,side+"_dataset") else {})) for side in ("left","right")]
            if args.disk:
                result=crossmatch_planar_to_disk(*catalogs,args.output,radius=args.radius,unit=args.unit,
                    left_columns=(args.left_x,args.left_y),right_columns=(args.right_x,args.right_y),policy=args.policy,
                    max_candidates=args.max_candidates,workers=args.workers,working_memory_mb=args.working_memory_mb)
                print(json.dumps(result.summary(),indent=2));return 0
            result=crossmatch_planar(*catalogs,radius=args.radius,unit=args.unit,
                left_columns=(args.left_x,args.left_y),right_columns=(args.right_x,args.right_y),policy=args.policy,
                max_candidates=args.max_candidates,workers=args.workers,context={"frame":"native"},
                **_probabilistic_arguments(args,catalogs[1]))
            result.write(args.output,overwrite=args.overwrite,format=getattr(args,"results_format","csv"));print(json.dumps(result.summary(),indent=2));return 0
        if args.frame is None or args.radius_arcsec is None: raise CataPackError("Sky matching requires --frame icrs and --radius-arcsec. For common X/Y use --plane --radius with explicit units.")
        catalogs = []
        for side in ("left", "right"):
            extra = {}
            hdu = getattr(args, side + "_hdu")
            if hdu is not None:
                extra["hdu"] = int(hdu) if hdu.isdigit() else hdu
            if getattr(args, side + "_dataset"):
                extra["dataset"] = getattr(args, side + "_dataset")
            from .io import open_catalog
            reader = open_catalog if args.disk else read_catalog
            catalogs.append(reader(getattr(args, side), id_column=getattr(args, side + "_id"),
                            profile=getattr(args, side + "_profile"), format=getattr(args, side + "_format"),
                            sky=SkyColumns(getattr(args, side + "_ra"), getattr(args, side + "_dec"), args.frame,
                                           getattr(args, side + "_ra_unit"), getattr(args, side + "_dec_unit"),
                                           getattr(args, side + "_epoch")), **extra))
        if args.disk:
            from . import crossmatch_to_disk
            if args.overwrite: raise CataPackError("Disk results require a new directory; --overwrite is unavailable.")
            result=crossmatch_to_disk(*catalogs,args.output,radius=args.radius_arcsec*u.arcsec,policy=args.policy,
                max_candidates=args.max_candidates,working_memory_mb=args.working_memory_mb,workers=args.workers)
            print(json.dumps(result.summary(),indent=2));return 0
        result = crossmatch(*catalogs, radius=args.radius_arcsec * u.arcsec,
                            policy=args.policy, max_candidates=args.max_candidates, workers=args.workers,
                            **_probabilistic_arguments(args, catalogs[1]))
        result.write(args.output, overwrite=args.overwrite, format=args.results_format)
        print(json.dumps(result.summary(), indent=2))
        return 0
    except (CataPackError, OSError, KeyError, ValueError) as exc:
        print(f"CataPack: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
