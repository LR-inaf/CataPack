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
    assert data["format"] == 1 and data["run"]["steps"] == ["align", "match", "combine"]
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


def test_toml_value_quotes_windows_paths():
    for value in ["C:\\a\\b", "it's", 'say "hi"\n', "", 1.5e-05, 3, True, ["a", 1], {"m 1": [99.999]}]:
        assert tomllib.loads(f"v = {toml_value(value)}")["v"] == value


def test_manual_page_lists_every_catalog_key():
    from pathlib import Path

    from catapack.config_schema import CATALOG_KEYS, READ_HELP, ROLE_HELP
    page = (Path(__file__).parents[1]/"docs"/"manual"/"configuration.md").read_text(encoding="utf-8")
    for key in [*CATALOG_KEYS, *READ_HELP, *ROLE_HELP]:
        assert f"`{key}" in page, key
