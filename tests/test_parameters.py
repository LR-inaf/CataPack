"""The single parameter list: one default for the CLI, the Python API and the GUI."""
import inspect

import pandas as pd
import pytest

from catapack import (
    AssociationSet,
    Catalog,
    CombinationRecipe,
    align,
    combine_photometry,
)
from catapack.cli import build_parser, main
from catapack.parameters import (
    DEFAULTS,
    PARAMETERS,
    ParameterError,
    default,
    field_text,
    parameter,
    section,
)
from catapack.registration import register_catalogs
from catapack.tuning import DEFAULT_MAX_DEGREE


def test_every_parameter_is_complete_and_accepts_its_own_values():
    assert len({p.key for p in PARAMETERS}) == len(PARAMETERS)
    for p in PARAMETERS:
        assert p.help and p.describe()
        assert not (p.required and p.default is not None), p.key
        for value in (p.default, p.initial):
            if value is not None:
                assert p.validate(value) == value, p.key
        if p.choices:
            assert all(p.validate(c) == c for c in p.choices)


def test_validation_messages():
    with pytest.raises(ParameterError, match="did you mean 'align.max_stars'"):
        parameter("align.max_star")
    with pytest.raises(ParameterError, match="integer from 1 to 9"):
        parameter("align.degree").validate(10)
    with pytest.raises(ParameterError, match="one of clip, ransac"):
        parameter("align.rejection").validate("median")
    with pytest.raises(ParameterError, match="requires a value"):
        parameter("align.tolerance").validate(None)
    with pytest.raises(ParameterError):
        parameter("align.degree").validate(2.5)
    with pytest.raises(ParameterError):
        parameter("align.tolerance").validate(0)
    assert parameter("align.degree").validate("3") == 3
    assert parameter("combine.sigma").validate("  ") is None
    assert parameter("align.tolerance").validate("0.5") == 0.5
    with pytest.raises(ParameterError, match="section"):
        section("alignment")


def test_unified_defaults():
    """Values decided for 1.0; before, API, CLI and GUI disagreed on several of them."""
    assert DEFAULTS["align.max_stars"] == 80 and DEFAULTS["align.max_trials"] == 3000
    assert DEFAULTS["combine.sigma"] is None and DEFAULTS["combine.min_count"] == 1
    assert DEFAULTS["performance.working_memory_mb"] is None  # automatic, see test_resources.py
    assert DEFAULTS["performance.rows_per_block"] is None
    assert DEFAULTS["wcs.max_stars"] == 100


def test_python_api_defaults_come_from_the_list():
    signature = inspect.signature(align).parameters
    for name in ("degree", "max_stars", "max_trials"):
        assert signature[name].default == default(f"align.{name}")
    signature = inspect.signature(combine_photometry).parameters
    for name in ("space", "sigma", "min_count"):
        assert signature[name].default == default(f"combine.{name}")
    assert inspect.signature(register_catalogs).parameters["max_degree"].default == default("align.max_degree")
    assert DEFAULT_MAX_DEGREE == default("align.max_degree")


def test_solve_wcs_uses_the_wcs_section(monkeypatch):
    from catapack import astrometry
    seen = {}

    def capture(*args, **options):
        seen.update(options)
        raise RuntimeError("stop")

    monkeypatch.setattr(astrometry, "register_catalogs", capture)
    reference = Catalog.from_dataframe(pd.DataFrame({"ra": [1.], "dec": [2.]}))
    from catapack import SkyColumns
    reference = reference.with_columns(sky=SkyColumns("ra", "dec", "icrs"))
    with pytest.raises(RuntimeError, match="stop"):
        astrometry.solve_wcs(Catalog.from_dataframe(pd.DataFrame({"x": [1.], "y": [2.]})), reference,
                             pixel_origin=0, tolerance=1.)
    assert seen["max_stars"] == default("wcs.max_stars") and seen["strategy"] == default("wcs.strategy")


@pytest.mark.parametrize("argv, section_name", [
    (["align", "m.csv", "r.csv", "--tolerance", "1", "--output", "o.csv"], "align"),
    (["solve-wcs", "m.csv", "r.csv", "out", "--tolerance", "1", "--pixel-origin", "1"], "wcs"),
    (["combine", "i.csv", "o.csv", "--columns", "m1"], "combine"),
    (["match", "l.csv", "r.csv", "--output", "o"], "match"),
])
def test_cli_defaults_come_from_the_list(argv, section_name):
    args = vars(build_parser().parse_args(argv))
    checked = [p for p in section(section_name) if p.name in args and not p.required]
    assert checked
    for p in checked:
        assert args[p.name] == p.default, p.key


def test_cli_validates_and_keeps_old_option_names(capsys):
    parser = build_parser()
    args = parser.parse_args(["run-recipe", "r.json", "--batch-size", "500"])
    assert args.rows_per_block == 500 and args.working_memory_mb is None
    assert parser.parse_args(["run-recipe", "r.json"]).rows_per_block is None
    with pytest.raises(SystemExit):
        parser.parse_args(["align", "m", "r", "--tolerance", "1", "--output", "o", "--degree", "10"])
    assert "integer from 1 to 9" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        parser.parse_args(["align", "m", "r", "--tolerance", "-1", "--output", "o"])


def test_cli_initial_tolerance_is_in_memory_only(tmp_path, capsys):
    for name in ("m.csv", "r.csv"):
        (tmp_path/name).write_text("x,y\n1,2\n", encoding="utf-8")
    code = main(["align", str(tmp_path/"m.csv"), str(tmp_path/"r.csv"), "--tolerance", "1",
                 "--initial-tolerance", "5", "--disk", "--output", str(tmp_path/"out")])
    assert code == 2 and "--initial-tolerance applies to in-memory" in capsys.readouterr().err


def test_gui_fields_start_from_the_list():
    assert field_text("align.tolerance") == "0.2" and field_text("align.max_stars") == "80"
    assert field_text("align.initial_tolerance") == "" and field_text("combine.sigma") == ""
    assert field_text("match.radius_arcsec") == "0.3" and field_text("performance.working_memory_mb") == ""
    assert field_text("performance.rows_per_block") == ""


def test_rows_per_block_derive_from_memory_unless_given():
    cats = {alias: Catalog.from_dataframe(pd.DataFrame({"id": ["a", "b", "c"], "mag": [10., 11., 12.]}),
                                          id_column="id") for alias in ("a", "b")}
    assoc = AssociationSet.from_ids(cats)
    recipe = CombinationRecipe.from_catacomb("AVE(mag)")
    automatic = recipe.inspect(assoc)["batch_size"]
    assert automatic == recipe.inspect(assoc, working_memory_mb=default("performance.working_memory_mb"))["batch_size"]
    assert recipe.inspect(assoc, working_memory_mb=1)["batch_size"] < automatic
    assert recipe.inspect(assoc, batch_size=2, working_memory_mb=1)["batch_size"] == 2
    blocks = list(recipe.iter_batches(assoc, batch_size=2))
    assert [len(b) for b in blocks] == [2, 1]
    pd.testing.assert_frame_equal(recipe.execute(assoc).table, recipe.execute(assoc, batch_size=1).table)


@pytest.mark.parametrize("key, value, choices", [
    ("align.tangent_plane", True, None),
    ("align.auto", False, None),
    ("match.coordinates", "auto", ("auto", "sky", "aligned", "native")),
    ("wcs.mode", "auto", ("auto", "solve", "refine")),
    ("wcs.initial", None, None),
    ("wcs.refine_radius_arcsec", 1.0, None),
    ("combine.join", "reference", ("reference", "common", "outer")),
    ("combine.link", "matching", ("matching", "alignment", "ids")),
])
def test_configuration_keys_are_in_the_list(key, value, choices):
    p = parameter(key)
    assert p.default == value and p.choices == choices
    if choices:
        with pytest.raises(ParameterError):
            p.validate("other")
    assert parameter("wcs.initial").optional
    assert parameter("wcs.refine_radius_arcsec").unit == "arcsec"
