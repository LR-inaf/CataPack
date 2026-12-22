"""The default configuration file and the effective configuration, as TOML text."""
import re
import tomllib

import pytest
from test_config import field, write

from catapack.config import load_config
from catapack.config_text import default_config_text, format_config, toml_value
from catapack.parameters import PARAMETERS


def section_text(text, name):
    found = re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", text, re.DOTALL | re.MULTILINE)
    assert found, name
    return found.group(1)


def test_default_file_is_valid_toml_and_complete():
    text = default_config_text()
    assert text.isascii()  # safe through any console code page (catapack -d > job.toml)
    data = tomllib.loads(text)
    # The default steps stay a comment: written, they would ask for a combination without outputs.
    assert data["format"] == 1 and "steps" not in data["run"]
    assert "# steps = ['align', 'match', 'combine']" in text
    for p in PARAMETERS:
        assert re.search(rf"^#? ?{p.name} =", section_text(text, p.section), re.MULTILINE), p.key
    assert "roles.magnitude" in text and "read.null_values" in text and "[[catalog]]" in text


def test_default_file_plus_one_catalog_loads(tmp_path):
    write(tmp_path, "ra,dec,mag\n1,2,3\n", "ref.csv")
    text = default_config_text() + "\n[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
    # [[catalog]] after [performance] is valid TOML: an array of tables may come anywhere.
    config = load_config(write(tmp_path, text))
    assert config.reference.roles["ra"] == "ra"
    assert config.value("align.degree") == 1 and config.output["format"] == "parquet"


@pytest.mark.parametrize("inspect", [False, True])
def test_show_round_trips(tmp_path, inspect):
    extra = ("\n[[catalog]]\nfile = 'data/f_acs_2.txt'\nread.null_values = { m814 = -99.0 }\nalign.degree = 3\n"
             "\n[align]\ndegree = 2\n[combine]\noutputs = { F814W = 'WAVE(@F814W)' }\n")
    config = load_config(field(tmp_path, extra), overrides={"match.radius_arcsec": 0.5}, inspect=inspect)
    text = format_config(config)
    again = load_config(write(tmp_path, text, "shown.toml"), inspect=inspect)
    assert [(c.name, c.alias, c.path, c.reference, c.read, c.roles, c.settings) for c in again.catalogs] == \
        [(c.name, c.alias, c.path, c.reference, c.read, c.roles, c.settings) for c in config.catalogs]
    for c, d in zip(config.catalogs, again.catalogs):
        for p in PARAMETERS:
            assert again.value(p.key, d) == config.value(p.key, c), p.key
    assert again.steps == config.steps and again.output == config.output and again.combine == config.combine
    assert "# --set" in text and "# profile acs" in text and "# catalog #4" in text


def test_record_text_fixes_proposals(tmp_path):
    """The record of a run gives the same catalogs even if later versions propose other roles or markers."""
    config = load_config(field(tmp_path, "\n[combine]\noutputs = { F814W = 'WAVE(@F814W)' }\n"))
    results = tmp_path/"results"
    results.mkdir()
    text = format_config(config, base=results, record=True)
    data = tomllib.loads(text)
    assert data["output"]["directory"] == "." and data["catalog"][0]["file"] == "../gaia_dr3.csv"
    assert data["catalog"][0]["roles"]["error"] == "" and data["catalog"][0]["read"]["find_null_values"] is False
    again = load_config(write(results, text, "catapack-run.toml"))
    for c, d in zip(config.catalogs, again.catalogs, strict=True):
        assert {k: v for k, v in d.roles.items() if v} == {k: v for k, v in c.roles.items() if v}
        assert (d.path, d.read, d.settings) == (c.path, c.read, c.settings) and not d.find_null_values
        assert "proposed" not in d.origins.values()
    assert again.output["directory"] == results


def test_shown_steps_and_marker_search(tmp_path):
    body = "\n[[catalog]]\nfile = 'data/f_acs_2.txt'\nread.find_null_values = false\n"
    config = load_config(field(tmp_path, body), inspect=False)
    text = format_config(config)
    again = load_config(write(tmp_path, text, "shown.toml"), inspect=False)
    assert not again.steps_given and again.steps == config.steps
    assert [c.find_null_values for c in again.catalogs] == [c.find_null_values for c in config.catalogs]


def test_toml_value_quotes_windows_paths():
    for value in ["C:\\a\\b", "it's", 'say "hi"\n', "", 1.5e-05, 3, True, ["a", 1], {"m 1": [99.999]}]:
        assert tomllib.loads(f"v = {toml_value(value)}")["v"] == value


def test_manual_page_lists_every_catalog_key():
    from pathlib import Path

    from catapack.config_schema import CATALOG_KEYS, READ_HELP, ROLE_HELP
    page = (Path(__file__).parents[1]/"docs"/"manual"/"configuration.md").read_text(encoding="utf-8")
    for key in [*CATALOG_KEYS, *READ_HELP, *ROLE_HELP]:
        assert f"`{key}" in page, key


def test_session_file_has_only_what_is_not_the_default(tmp_path):
    from dataclasses import replace

    from catapack.config_text import SESSION_START, format_session
    for name in ("a.csv", "b.csv"):
        (tmp_path/name).write_text("star,x,y\n1,2,3\n2,3,4\n")
    path = write(tmp_path, "[align]\ntolerance = 0.2\ndegree = 1\ninitial_tolerance = 3\n[[catalog]]\nfile = 'a.csv'\n"
                 "reference = true\n[[catalog]]\nfile = 'b.csv'\nalign.degree = 2\n")
    config = load_config(path)
    b = config.comparisons[0]
    config = replace(config, catalogs=(config.reference, replace(b, settings={**b.settings, "align.initial_tolerance": None})))
    text = format_session(config, view={"catalog": "b.csv"})
    assert text.startswith(SESSION_START)
    data = tomllib.loads(text)
    assert data["align"] == {"tolerance": .2, "initial_tolerance": 3.0} and data["view"] == {"catalog": "b.csv"}
    assert not {"match", "wcs", "combine", "output", "performance"} & set(data)
    again = load_config(write(tmp_path, text, "again.toml"))
    assert again.value("align.degree", again.comparisons[0]) == 2
    assert again.value("align.initial_tolerance", again.comparisons[0]) is None  # none for this catalog, 3 for the others
