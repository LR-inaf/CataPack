"""Thin command-line client of the public Python API."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

from astropy import units as u

from . import (Catalog, CataPackError, SkyColumns, crossmatch, read_catalog, write_catalog,
               align, transform, project_sky, combine_photometry)
from .parameters import add_options
from .resources import set_working_memory, working_memory_settings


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


class _DefaultConfig(argparse.Action):
    """catapack -d [FILE]: print, or write to a new FILE, the commented default configuration."""

    def __call__(self, parser, namespace, values, option_string=None):
        from .config_text import default_config_text
        text = default_config_text()
        if values == "-":
            _write_text(text)
        else:
            path = Path(values)
            if path.exists():
                parser.error(f"{path} already exists; choose a new file name.")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode("utf-8"))
            except OSError as exc:
                parser.error(f"cannot write {path}: {exc.strerror or exc}")
            print(f"Wrote {path}. Check it with: catapack config show {path}", file=sys.stderr)
        parser.exit(0)


def _write_text(text):
    """Print text: UTF-8 bytes when redirected (configuration files are read as UTF-8) or when the
    console code page cannot show a character."""
    stream = sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    redirected = not (hasattr(stream, "isatty") and stream.isatty())
    try:
        text.encode(encoding)
        fits = True
    except UnicodeEncodeError:
        fits = False
    if (redirected or not fits) and hasattr(stream, "buffer") and encoding.lower().replace("-", "") != "utf8":
        stream.flush()
        stream.buffer.write(text.encode("utf-8"))
        stream.buffer.flush()
        return
    stream.write(text if fits else text.encode(encoding, "replace").decode(encoding))


def _add_levels(parser):
    """-q, -v, -vv and --verbosity."""
    level = parser.add_mutually_exclusive_group()
    level.add_argument("-q", "--quiet", action="store_const", const=0, dest="verbosity",
                       help="Show only what did not complete and the final outcome")
    level.add_argument("-v", "--verbose", action="count", dest="verbose",
                       help="Also show the choices of Auto-align, warnings and whole notes; -vv everything")
    level.add_argument("--verbosity", type=int, choices=range(4), dest="verbosity",
                       help="Level of detail: 0 is -q, 1 the default, 2 is -v, 3 is -vv (default: that of the job file)")


def _level(args, default):
    """The level of detail asked for on the command line, or the default."""
    if args.verbose:
        return min(1+args.verbose, 3)
    return default if args.verbosity is None else args.verbosity


def _writer(stream):
    """Write lines at once; characters that the console cannot show are replaced."""
    def write(line):
        encoding = getattr(stream, "encoding", None) or "utf-8"
        print(line.encode(encoding, "replace").decode(encoding), file=stream, flush=True)
    return write


def build_parser():
    """Command-line parser; processing options come from the parameter list (parameters.py)."""
    parser = argparse.ArgumentParser(prog="catapack", description="CataPack: sky or common-plane catalog matching (no epoch propagation)")
    parser.add_argument("-d", "--default-config", nargs="?", const="-", metavar="FILE", action=_DefaultConfig,
                        help="Print the commented default configuration file, or write it to a new FILE")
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
    add_options(match, ["match.radius_arcsec", "match.policy", "match.false_matches"],
                required={"match.radius_arcsec": False})
    match.add_argument("--right-mag", help="Probabilistic policy: comparison magnitude column (σ is fitted per magnitude)")
    add_options(match, ["match.max_candidates"])
    match.add_argument("--output", required=True)
    match.add_argument("--results-format", choices=["csv", "txt"], default="csv",
                       help="Result tables as CSV or as space-aligned plain text with a '#' header")
    match.add_argument("--overwrite", action="store_true")
    match.add_argument("--disk", action="store_true", help="Stream sources and results to a new directory")
    add_options(match, ["performance.working_memory_mb", "performance.rows_per_block", "performance.workers"])
    match.add_argument("--plane",action="store_true",help="Match columns already in a common native/registered plane")
    add_options(match, ["match.radius", "match.unit"], required={"match.radius": False})
    for side in ("left","right"):
        match.add_argument(f"--{side}-x",default="x")
        match.add_argument(f"--{side}-y",default="y")
    gui = commands.add_parser("gui", help="Open the CataPack desktop interface")
    given = gui.add_mutually_exclusive_group()
    given.add_argument("file", nargs="?", help="Job file (.toml) to open: its catalogs, roles and settings; the results are not read")
    given.add_argument("--demo", action="store_true", help="Preselect the supplied catalogs in the working directory")
    recipe_cmd = commands.add_parser("run-recipe", help="Run a saved, source-bound combination recipe")
    recipe_cmd.add_argument("recipe")
    recipe_cmd.add_argument("output", nargs="?", help="Catalog file, or new directory with --stream")
    recipe_cmd.add_argument("--inspect", action="store_true", help="Validate sources and print the execution plan")
    recipe_cmd.add_argument("--preview", type=int, help="Only examine the first N associated objects")
    add_options(recipe_cmd, ["performance.rows_per_block", "performance.working_memory_mb"])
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
        add_options(cmd, ["performance.working_memory_mb", "performance.rows_per_block"])
    combine.add_argument("--columns", nargs="+", required=True, help="Comparable magnitude columns")
    combine.add_argument("--errors", nargs="+")
    add_options(combine, ["combine.space", "combine.sigma", "combine.min_count"])
    for side in ("moving", "reference"):
        alignment.add_argument(side)
        alignment.add_argument(f"--{side}-id")
        alignment.add_argument(f"--{side}-profile", choices=["hugs"])
        alignment.add_argument(f"--{side}-x", default="x")
        alignment.add_argument(f"--{side}-y", default="y")
        alignment.add_argument(f"--{side}-priority", help="Optional brightness/priority column; lower first")
    alignment.add_argument("--reference-sky", action="store_true", help="Interpret reference X/Y as ICRS degrees, project TAN in arcsec")
    add_options(alignment, ["align.tolerance", "align.initial_tolerance", "align.degree", "align.max_stars",
                            "align.max_trials"])
    alignment.add_argument("--output", required=True)
    alignment.add_argument("--model")
    alignment.add_argument("--pairs")
    alignment.add_argument("--overwrite", action="store_true")
    add_options(alignment, ["align.strategy", "align.rejection", "performance.workers"])
    alignment.add_argument("--disk", action="store_true", help="Refine source catalogs in a new disk result directory")
    add_options(alignment, ["performance.working_memory_mb", "performance.rows_per_block"])
    alignment.add_argument("--initial-model", help="Saved PlateTransform JSON, required by --strategy icp")
    alignment.add_argument("--auto", action="store_true",
                           help="Two-pass Auto-align: the initial tolerance (or --tolerance) is the initial search radius; "
                                "degree, tolerance, sample and rejection are chosen from the data (in memory only)")
    add_options(alignment, ["align.max_degree"])
    wcs = commands.add_parser("solve-wcs", help="Calibrate pixel positions against a supplied ICRS catalog")
    wcs.add_argument("moving"); wcs.add_argument("reference"); wcs.add_argument("output")
    wcs.add_argument("--moving-profile", choices=["hugs"])
    wcs.add_argument("--moving-priority"); wcs.add_argument("--reference-priority")
    add_options(wcs, ["wcs.max_stars"])
    wcs.add_argument("--moving-x", default="x"); wcs.add_argument("--moving-y", default="y")
    wcs.add_argument("--reference-ra", default="ra"); wcs.add_argument("--reference-dec", default="dec")
    add_options(wcs, ["wcs.pixel_origin", "wcs.tolerance", "wcs.sip_degree", "wcs.validation_threshold", "wcs.strategy",
                      "performance.working_memory_mb", "performance.rows_per_block"])
    config = commands.add_parser("config", help="Check a configuration file (catapack -d writes one)")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    show = config_commands.add_parser(
        "show", help="Print every catalog and value after the layers, with where each one came from")
    show.add_argument("file", help="Configuration file (TOML)")
    show.add_argument("--set", dest="overrides", action="append", default=[], metavar="SECTION.NAME=VALUE",
                      help="Change a parameter for this command, e.g. align.degree=3 (repeatable)")
    show.add_argument("--no-inspect", action="store_true",
                      help="Do not open the catalogs: no column checks and no proposed roles")
    job = commands.add_parser(
        "run", help="Run a job on many catalogs: align, match, wcs and combine",
        description="Run the job of a configuration file (catapack -d writes one), or one given by --reference and "
                    "--comparisons. Exit code: 0 all catalogs completed, 1 some failed, 2 nothing was run.")
    job.add_argument("file", nargs="?", help="Job file (TOML)")
    job.add_argument("--steps", metavar="STEP[,STEP...]",
                     help="Steps to run, in order: align, match, wcs, combine. Later steps use the results in the folder")
    job.add_argument("--set", dest="overrides", action="append", default=[], metavar="SECTION.NAME=VALUE",
                     help="Change a parameter for this run, e.g. align.degree=3 (repeatable)")
    job.add_argument("--reference", help="Reference catalog: a file, or a catalog of the job file")
    job.add_argument("--comparisons", nargs="+", metavar="PATH", help="Comparison catalogs, without a job file; wildcards are allowed")
    job.add_argument("--output", help="Results folder (default: that of the job file, or results)")
    job.add_argument("--overwrite", action="store_true", help="Replace the results of the steps already run")
    _add_levels(job)
    job.add_argument("--json", action="store_true",
                     help="Print the summary as JSON on standard output, and the report on standard error")
    add_options(job, ["performance.working_memory_mb", "performance.rows_per_block"])
    shown = commands.add_parser("summary", help="Show again the report of the last run in a results folder",
                                description="Show again the report of the last run in a results folder, as catapack run "
                                            "printed it.")
    shown.add_argument("path", nargs="?", default="results",
                       help="Results folder, or the job file that names it (default: results)")
    _add_levels(shown)
    from .documentation import TOPICS
    docs = commands.add_parser("docs", help="Open the versioned offline manual")
    docs.add_argument("topic", nargs="?", default="index", choices=sorted(TOPICS))
    docs.add_argument("--list", action="store_true", help="List available topic identifiers")
    docs.add_argument("--path", action="store_true", help="Print the HTML path without opening a browser")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "working_memory_mb"):
        return _run(args)
    # Memory and block size of this command only: restore the caller's settings afterwards.
    previous = working_memory_settings()
    set_working_memory(args.working_memory_mb, rows_per_block=args.rows_per_block)
    try:
        return _run(args)
    finally:
        set_working_memory(previous["working_memory_mb"], rows_per_block=previous["rows_per_block"])


def _show_summary(args):
    """catapack summary: the report of the last run in a results folder."""
    from .config import output_of
    from .project import RunSummary
    from .results import Results
    path, level = Path(args.path), 1
    if path.suffix.lower() == ".toml":
        path, level = output_of(path)
    summary = RunSummary.load(path)
    write = _writer(sys.stdout)
    for line in summary.report(_level(args, level)).split("\n"):
        write(line)
    if summary.job and Results(summary.directory).changed_after(summary.job["finished"]):
        print("Note: the results in this folder changed after this summary was written.", file=sys.stderr)
    return 0


def _run_job(args):
    """catapack run: the report on stdout; with --json the summary on stdout and the report on stderr."""
    from .config import config_from_options, load_config, parse_overrides
    from .project import Project
    from .report import RunReport
    overrides = parse_overrides(args.overrides)
    for name in ("working_memory_mb", "rows_per_block"):
        if getattr(args, name) is not None:
            overrides[f"performance.{name}"] = getattr(args, name)
    if args.file is None:
        if not args.reference or not args.comparisons:
            raise CataPackError("Give a job file, or both --reference and --comparisons.")
        config = config_from_options(args.reference, args.comparisons, overrides=overrides, output=args.output)
    elif args.comparisons:
        raise CataPackError("--comparisons is for jobs without a job file: list the catalogs in the file.")
    else:
        config = load_config(args.file, overrides=overrides, reference=args.reference, output=args.output)
    project = Project.from_config(config)
    report = RunReport(_writer(sys.stderr if args.json else sys.stdout), _level(args, config.verbosity), project=project)
    steps = None if args.steps is None else [step.strip() for step in args.steps.split(",")]
    summary = project.run(steps, overwrite=True if args.overwrite else None, progress=report)
    report.finish(summary)
    if args.json:
        print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.ok else 1


def _run(args):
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
            if args.file is not None:
                from .config import load_config
                load_config(args.file)  # what is wrong is said here, not in a window that opens and stays empty
            gui_main(demo=args.demo, session=args.file)
        except (CataPackError, OSError) as exc:
            print(f"catapack: {exc}", file=sys.stderr)
            return 2
        except ImportError as exc:
            if "tkinter" not in str(exc): raise
            print("The GUI requires Tkinter/Tcl/Tk from your Python distributor (Linux: python3-tk). API and CLI remain available.",file=sys.stderr)
            return 2
        return 0
    try:
        if args.command == "config":
            from .config import load_config, parse_overrides
            from .config_text import format_config
            config = load_config(args.file, overrides=parse_overrides(args.overrides), inspect=not args.no_inspect)
            _write_text(format_config(config))
            return 0
        if args.command == "run":
            return _run_job(args)
        if args.command == "summary":
            return _show_summary(args)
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
            options = {"batch_size": args.rows_per_block, "working_memory_mb": args.working_memory_mb}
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
                if args.initial_tolerance is not None:
                    raise CataPackError("--initial-tolerance applies to in-memory alignment; --disk refines with --tolerance.")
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
            # As in the GUI: Auto-align starts from the initial tolerance; a plain fit searches with it first.
            initial = {} if args.initial_tolerance is None else (
                {} if args.auto else {"initial_tolerance": args.initial_tolerance})
            if args.auto and args.initial_tolerance is not None:
                args.tolerance = args.initial_tolerance
            from .alignment import PlateTransform
            registered = register_catalogs(moving, reference,
                moving_columns=(args.moving_x, args.moving_y), reference_columns=(args.reference_x, args.reference_y),
                reference_sky=args.reference_sky, tolerance=args.tolerance, degree=args.degree,
                max_stars=args.max_stars, max_trials=args.max_trials, strategy=args.strategy,
                rejection=args.rejection, workers=args.workers,
                initial_model=PlateTransform.load(args.initial_model) if args.initial_model else None,
                moving_priority=_priority(moving, args.moving_priority),
                reference_priority=_priority(reference, args.reference_priority),
                auto_align=args.auto, max_degree=args.max_degree, **initial)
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
