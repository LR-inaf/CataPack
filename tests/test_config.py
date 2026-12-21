"""Configuration files: one TOML file describes a whole job (catalogs, roles, settings, output)."""
import pytest

from catapack.config import load_config, parse_overrides
from catapack.config_schema import ConfigError

REFERENCE = "ra,dec,gmag\n10.0,-5.0,18.1\n10.1,-5.1,18.2\n"


def write(folder, text, name="job.toml"):
    path = folder/name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def job(folder, body="", catalogs=None):
    """A job with one reference catalog, plus whatever body adds."""
    write(folder, REFERENCE, "ref.csv")
    blocks = catalogs if catalogs is not None else "[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
    return write(folder, body + "\n" + blocks)


def test_unknown_key_suggests_the_right_one(tmp_path):
    with pytest.raises(ConfigError, match="did you mean 'align'"):
        load_config(job(tmp_path, "[algin]\ndegree = 2\n"), inspect=False)
    with pytest.raises(ConfigError, match=r"\[align\].*did you mean 'degree'"):
        load_config(job(tmp_path, "[align]\ndegre = 2\n"), inspect=False)


def test_values_are_checked_by_the_parameter_list(tmp_path):
    with pytest.raises(ConfigError, match="align.degree"):
        load_config(job(tmp_path, "[align]\ndegree = 12\n"), inspect=False)
    with pytest.raises(ConfigError, match="match.coordinates"):
        load_config(job(tmp_path, "[match]\ncoordinates = 'plane'\n"), inspect=False)


def test_newer_format_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="format 2"):
        load_config(job(tmp_path, "format = 2\n"), inspect=False)
    config = load_config(job(tmp_path, "catapack_version = '0.0.1'\n"), inspect=False)
    assert any("0.0.1" in note for note in config.notes)


def test_windows_backslash_path_gets_a_hint(tmp_path):
    write(tmp_path, REFERENCE, "ref.csv")
    with pytest.raises(ConfigError, match="single quotes"):
        load_config(write(tmp_path, '[[catalog]]\nfile = "C:\\dati\\a.txt"\nreference = true\n'), inspect=False)
    # "\n" and "\b" are valid escapes: the path silently holds control characters.
    with pytest.raises(ConfigError, match="single quotes"):
        load_config(write(tmp_path, '[[catalog]]\nfile = "C:\\new\\b.txt"\nreference = true\n'), inspect=False)


def test_bom_is_accepted(tmp_path):
    path = job(tmp_path, "[align]\ndegree = 2\n")
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert load_config(path, inspect=False).value("align.degree") == 2


def test_include_brings_profiles_only(tmp_path):
    write(tmp_path, "[profile.acs]\nroles.band = 'F814W'\n", "instruments.toml")
    catalogs = "[[catalog]]\nfile = 'ref.csv'\nreference = true\nprofile = 'acs'\n"
    config = load_config(job(tmp_path, "include = 'instruments.toml'\n", catalogs), inspect=False)
    assert config.reference.roles["band"] == "F814W"
    write(tmp_path, "[align]\ndegree = 2\n", "bad.toml")
    with pytest.raises(ConfigError, match=r"bad.toml.*only \[profile"):
        load_config(job(tmp_path, "include = 'bad.toml'\n"), inspect=False)
    with pytest.raises(ConfigError, match=r"instruments.toml.*job.toml|job.toml.*instruments.toml"):
        load_config(job(tmp_path, "include = 'instruments.toml'\n[profile.acs]\nroles.band = 'F606W'\n",
                        catalogs), inspect=False)


def test_steps_and_output_defaults(tmp_path):
    config = load_config(job(tmp_path), inspect=False)
    assert config.steps == ("align", "match", "combine")
    assert config.output == {"directory": tmp_path/"results", "format": "parquet", "overwrite": False}
    with pytest.raises(ConfigError, match=r"\[run\]"):
        load_config(job(tmp_path, "[run]\nsteps = ['align', 'align']\n"), inspect=False)
    with pytest.raises(ConfigError, match=r"\[output\]"):
        load_config(job(tmp_path, "[output]\nformat = 'xlsx'\n"), inspect=False)


def test_combine_outputs_are_checked(tmp_path):
    bad = "[combine]\noutputs = { F606W = 'WAVE(@F606W)', F606W_ERR = 'a.mag' }\n"
    with pytest.raises(ConfigError, match=r"\[combine\]"):
        load_config(job(tmp_path, bad), inspect=False)
    with pytest.raises(ConfigError, match=r"\[combine\].*recipe"):
        load_config(job(tmp_path, "[combine]\nrecipe = 'r.json'\noutputs = { m = 'a.m' }\n"), inspect=False)
    config = load_config(job(tmp_path, "[combine]\njoin = 'outer'\noutputs = { m = 'WAVE(@V)' }\n"), inspect=False)
    assert config.value("combine.join") == "outer" and config.combine["outputs"] == {"m": "WAVE(@V)"}


def test_value_precedence(tmp_path):
    write(tmp_path, REFERENCE, "other.csv")
    catalogs = ("[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
                "[[catalog]]\nfile = 'other.csv'\nalign.degree = 3\n")
    path = job(tmp_path, "[align]\ndegree = 2\n", catalogs)
    config = load_config(path, inspect=False)
    other = config.comparisons[0]
    assert config.value("align.degree", other) == 3 and config.value("align.degree", config.reference) == 2
    assert config.value("align.max_trials") == 3000
    forced = load_config(path, overrides={"align.degree": 4}, inspect=False)
    assert forced.value("align.degree", forced.comparisons[0]) == 4


def test_parse_overrides():
    assert parse_overrides(["align.degree=3", "wcs.sip_degree="]) == {"align.degree": 3, "wcs.sip_degree": None}
    with pytest.raises(ConfigError, match="section.name=value"):
        parse_overrides(["align.degree"])
    with pytest.raises(ConfigError, match="did you mean"):
        parse_overrides(["align.degre=3"])
