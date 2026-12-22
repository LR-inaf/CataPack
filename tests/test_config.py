"""Configuration files: one TOML file describes a whole job (catalogs, roles, settings, output)."""
import pytest

from catapack.config import _alias, config_from_options, load_config, parse_overrides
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


FIELD = """
[defaults]
roles.x = 'x'
roles.y = 'y'
roles.magnitude = 'mag'
read.null_values = { mag = [99.999] }

[profile.wfc3]
roles.band = 'F606W'

[profile.acs]
roles.magnitude = 'm814'
roles.band = 'F814W'
wcs.pixel_origin = 1

[[catalog]]
file = 'gaia_dr3.csv'
reference = true
roles.spatial = 'sky'

[[catalog]]
files = 'data/*_wfc3_*.txt'
profile = 'wfc3'

[[catalog]]
files = 'data/*_acs_*.txt'
profile = 'acs'
"""


def field(folder, extra="", body=FIELD):
    write(folder, REFERENCE, "gaia_dr3.csv")
    for i in (1, 2, 3):
        write(folder, "x y mag\n1 2 18.1\n3 4 99.999\n", f"data/f_wfc3_{i}.txt")
    for i in (1, 2):
        write(folder, "x y m814 mag\n1 2 18.1 0\n3 4 19.2 0\n", f"data/f_acs_{i}.txt")
    return write(folder, body + extra)


def test_wildcards_expand_in_order(tmp_path):
    config = load_config(field(tmp_path), inspect=False)
    assert [c.name for c in config.catalogs] == ["gaia_dr3.csv", "f_wfc3_1.txt", "f_wfc3_2.txt", "f_wfc3_3.txt",
                                                 "f_acs_1.txt", "f_acs_2.txt"]
    assert config.reference.name == "gaia_dr3.csv" and len(config.comparisons) == 5
    assert config.catalogs[1].path == (tmp_path/"data"/"f_wfc3_1.txt").resolve()


def test_layers_merge_and_record_origins(tmp_path):
    acs = load_config(field(tmp_path), inspect=False).catalogs[4]
    assert acs.roles["magnitude"] == "m814" and acs.origins["roles.magnitude"] == "profile acs"
    assert acs.roles["x"] == "x" and acs.origins["roles.x"] == "defaults"
    assert acs.settings == {"wcs.pixel_origin": 1} and acs.origins["wcs.pixel_origin"] == "profile acs"
    assert acs.roles["spatial"] == "xy"


def test_exception_block_inherits_the_profile(tmp_path):
    extra = "\n[[catalog]]\nfile = 'data/f_acs_2.txt'\nread.null_values = { m814 = -99.0 }\n"
    config = load_config(field(tmp_path, extra), inspect=False)
    assert [c.name for c in config.catalogs][-1] == "f_acs_2.txt"
    last = config.catalogs[-1]
    assert last.roles["band"] == "F814W"
    assert last.read["null_values"] == {"mag": [99.999], "m814": [-99.0]}
    assert last.origins["read.null_values.m814"] == "catalog #4"


def test_reference_is_not_taken_by_patterns(tmp_path):
    extra = "\n[[catalog]]\nfiles = '*.csv'\nroles.band = 'X'\n"
    config = load_config(field(tmp_path, extra), inspect=False)
    assert "band" not in config.reference.roles and len(config.catalogs) == 6
    assert any("reference" in note for note in config.reference.notes)


def test_same_file_twice_is_one_catalog(tmp_path):
    body = FIELD.replace("files = 'data/*_wfc3_*.txt'", "files = ['./data/*_wfc3_*.txt', 'data/f_wfc3_1.txt']")
    config = load_config(field(tmp_path, body=body), inspect=False)
    assert [c.name for c in config.catalogs].count("f_wfc3_1.txt") == 1 and len(config.catalogs) == 6
    excluded = FIELD.replace("profile = 'wfc3'", "profile = 'wfc3'\nexclude = '**/*_2.txt'")
    names = [c.name for c in load_config(field(tmp_path, body=excluded), inspect=False).catalogs]
    assert "f_wfc3_2.txt" not in names and "f_acs_2.txt" in names


def test_reference_must_be_unique(tmp_path):
    with pytest.raises(ConfigError, match="none found"):
        load_config(field(tmp_path, body=FIELD.replace("reference = true\n", "")), inspect=False)
    extra = "\n[[catalog]]\nfile = 'data/f_acs_1.txt'\nreference = true\n"
    with pytest.raises(ConfigError, match="found 2: gaia_dr3.csv, f_acs_1.txt"):
        load_config(field(tmp_path, extra), inspect=False)


def test_empty_pattern_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match=r"#4.*found no file"):
        load_config(field(tmp_path, "\n[[catalog]]\nfiles = 'data/*.fits'\n"), inspect=False)
    with pytest.raises(ConfigError, match=r"#4.*file not found"):
        load_config(field(tmp_path, "\n[[catalog]]\nfile = 'data/none.txt'\n"), inspect=False)


def test_unknown_profile_suggests(tmp_path):
    with pytest.raises(ConfigError, match="did you mean 'acs'"):
        load_config(field(tmp_path, body=FIELD.replace("profile = 'acs'", "profile = 'acss'")), inspect=False)


def test_alias_rules(tmp_path):
    write(tmp_path, REFERENCE, "2mass-J.csv")
    catalogs = "[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfile = '2mass-J.csv'\n"
    config = load_config(job(tmp_path, catalogs=catalogs), inspect=False)
    assert [c.alias for c in config.catalogs] == ["ref", "c2mass_J"]
    clash = catalogs + "alias = 'ref'\n"
    with pytest.raises(ConfigError, match="alias 'ref'"):
        load_config(job(tmp_path, catalogs=clash), inspect=False)
    with pytest.raises(ConfigError, match="must start with a letter"):
        load_config(job(tmp_path, catalogs=catalogs + "alias = '1x'\n"), inspect=False)
    with pytest.raises(ConfigError, match="use file ="):
        load_config(field(tmp_path, body=FIELD.replace("profile = 'wfc3'", "profile = 'wfc3'\nname = 'w'")),
                    inspect=False)


def test_catalog_settings_are_checked(tmp_path):
    with pytest.raises(ConfigError, match=r"\[profile.acs\].*align.degree"):
        load_config(field(tmp_path, body=FIELD.replace("wcs.pixel_origin = 1", "align.degree = 0")),
                    inspect=False)
    with pytest.raises(ConfigError, match=r"\[defaults\].*\[align\]"):
        load_config(field(tmp_path, body=FIELD.replace("[defaults]\n", "[defaults]\nalign.degree = 2\n")),
                    inspect=False)


def test_inherited_role_missing_in_file_is_dropped(tmp_path):
    config = load_config(field(tmp_path))
    reference = config.reference
    assert "x" not in reference.roles and "magnitude" in reference.roles
    assert any("roles.x = 'x' (from defaults) is not a column of gaia_dr3.csv" in n for n in reference.notes)
    assert "null_values" not in reference.read
    assert config.catalogs[1].roles["x"] == "x"


def test_explicit_role_missing_is_an_error(tmp_path):
    extra = "\n[[catalog]]\nfile = 'data/f_acs_1.txt'\nroles.error = 'm814_err'\n"
    with pytest.raises(ConfigError, match="f_acs_1.txt: roles.error names 'm814_err', which is not a column"):
        load_config(field(tmp_path, extra))
    with pytest.raises(ConfigError, match="not a column") as error:
        load_config(field(tmp_path, body=FIELD.replace("roles.spatial = 'sky'", "roles.spatial = 'sky'\nid = 'n'")))
    assert "_catapack" not in str(error.value)


def test_missing_roles_are_proposed(tmp_path):
    reference = load_config(field(tmp_path)).reference
    assert reference.roles["ra"] == "ra" and reference.origins["roles.ra"] == "proposed"
    assert reference.roles["magnitude"] == "gmag" and reference.origins["roles.magnitude"] == "proposed"
    assert reference.roles["spatial"] == "sky"
    # A role cleared on purpose is not proposed again.
    body = FIELD.replace("roles.spatial = 'sky'", "roles.spatial = 'sky'\nroles.magnitude = ''")
    assert load_config(field(tmp_path, body=body)).reference.roles["magnitude"] == ""


def test_scalar_null_value_becomes_a_list(tmp_path):
    body = FIELD.replace("read.null_values = { mag = [99.999] }", "read.null_values = { mag = 99.999 }")
    assert load_config(field(tmp_path, body=body)).catalogs[1].read["null_values"] == {"mag": [99.999]}


def test_unreadable_file_only_with_inspect(tmp_path):
    write(tmp_path, "", "data/broken.fits")
    extra = "\n[[catalog]]\nfile = 'data/broken.fits'\n"
    assert load_config(field(tmp_path, extra), inspect=False).catalogs[-1].name == "broken.fits"
    with pytest.raises(ConfigError, match="broken.fits: cannot read"):
        load_config(field(tmp_path, extra))
    text_option = "\n[[catalog]]\nfile = 'data/broken.fits'\nread.delimiter = ','\n"
    with pytest.raises(ConfigError, match="broken.fits"):
        load_config(field(tmp_path, text_option))


# -- Found in review ---------------------------------------------------------------------------

def fits_reference(folder, name="ref.fits"):
    from astropy.table import Table
    path = folder/name
    path.parent.mkdir(parents=True, exist_ok=True)
    Table({"ra": [10.0, 10.1], "dec": [-5.0, -5.1], "gmag": [18.1, 18.2]}).write(path)
    return path


def test_text_options_are_skipped_for_binary_files(tmp_path):
    fits_reference(tmp_path)
    write(tmp_path, "# x y mag\n1 2 18.1\n3 4 19.2\n", "data/a_1.txt")
    body = ("[defaults]\nread.comment = '#'\nread.format = 'whitespace'\nread.skip_lines = 0\n"
            "[[catalog]]\nfile = 'ref.fits'\nreference = true\n[[catalog]]\nfiles = 'data/*.txt'\n")
    config = load_config(write(tmp_path, body))
    assert config.reference.read == {} and config.reference.roles["ra"] == "ra"
    assert any("read.comment" in n and "FITS" in n for n in config.reference.notes)
    assert config.comparisons[0].read == {"comment": "#", "format": "whitespace", "skip_lines": 0}
    explicit = body.replace("reference = true\n", "reference = true\nread.delimiter = ','\n")
    with pytest.raises(ConfigError, match="ref.fits.*read.delimiter.*FITS"):
        load_config(write(tmp_path, explicit), inspect=False)
    with pytest.raises(ConfigError, match="read.hdu.*text"):
        load_config(write(tmp_path, body + "read.hdu = 1\n"), inspect=False)


def test_show_with_set_and_a_catalog_setting_round_trips(tmp_path):
    from catapack.config_text import format_config
    write(tmp_path, REFERENCE, "other.csv")
    catalogs = ("[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
                "[[catalog]]\nfile = 'other.csv'\nalign.degree = 2\n")
    config = load_config(job(tmp_path, catalogs=catalogs), overrides={"align.degree": 3}, inspect=False)
    text = format_config(config)
    assert "align.degree = 2" not in text
    again = load_config(write(tmp_path, text, "shown.toml"), inspect=False)
    assert again.value("align.degree", again.comparisons[0]) == 3


def test_profiles_come_before_every_block(tmp_path):
    for i in (1, 2):
        write(tmp_path, "x y m1 mq\n1 2 3 4\n", f"data/a_{i}.txt")
    catalogs = ("[profile.q]\nroles.magnitude = 'mq'\n"
                "[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
                "[[catalog]]\nfiles = 'data/a_*.txt'\nroles.magnitude = 'm1'\n"
                "[[catalog]]\nfile = 'data/a_2.txt'\nprofile = 'q'\n")
    last = load_config(job(tmp_path, catalogs=catalogs)).catalogs[-1]
    assert last.roles["magnitude"] == "m1" and last.origins["roles.magnitude"] == "catalog #2"


def test_cleared_role_round_trips(tmp_path):
    from catapack.config_text import format_config
    write(tmp_path, "ra,dec,gmag,x,y\n1,2,3,4,5\n", "ref.csv")
    path = write(tmp_path, "[[catalog]]\nfile = 'ref.csv'\nreference = true\nroles.x = ''\nroles.y = ''\n")
    config = load_config(path)
    assert not config.reference.roles["x"] and config.reference.roles["spatial"] == "sky"
    again = load_config(write(tmp_path, format_config(config), "shown.toml"))
    assert again.reference.roles == config.reference.roles


def test_wildcards_in_a_folder_with_brackets(tmp_path):
    folder = tmp_path/"proj[1]"
    write(folder, REFERENCE, "data/a.csv")
    config = load_config(job(folder, catalogs="[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
                                              "[[catalog]]\nfiles = 'data/*.csv'\n"), inspect=False)
    assert [c.name for c in config.comparisons] == ["a.csv"]


def test_utf16_files_from_windows_powershell_are_read(tmp_path):
    path = job(tmp_path, "[align]\ndegree = 2\n")
    path.write_bytes(path.read_text(encoding="utf-8").encode("utf-16"))
    assert load_config(path, inspect=False).value("align.degree") == 2


def test_empty_read_format_means_automatic(tmp_path):
    body = "[defaults]\nread.format = 'csv'\n[[catalog]]\nfile = 'ref.csv'\nreference = true\nread.format = ''\n"
    write(tmp_path, REFERENCE, "ref.csv")
    reference = load_config(write(tmp_path, body)).reference
    assert reference.read["format"] is None and reference.roles["ra"] == "ra"


def test_wrong_values_give_config_errors(tmp_path):
    fits_reference(tmp_path)
    for body in ("[[catalog]]\nfile = 'ref.fits'\nreference = true\nread.hdu = 7\n",
                 "[[catalog]]\nfile = 'ref.fits'\nreference = true\nread.hdu = 'NOPE'\n"):
        with pytest.raises(ConfigError, match="ref.fits"):
            load_config(write(tmp_path, body))
    with pytest.raises(ConfigError, match=r"\[run\]"):
        load_config(job(tmp_path, "[run]\nsteps = [['align']]\n"), inspect=False)


def test_exclude_by_file_name_and_unused_exclude(tmp_path):
    for name in ("a_06.csv", "a_07.csv"):
        write(tmp_path, REFERENCE, f"data/{name}")
    catalogs = "[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfiles = 'data/*.csv'\n"
    config = load_config(job(tmp_path, catalogs=catalogs + "exclude = '*_07.csv'\n"), inspect=False)
    assert [c.name for c in config.comparisons] == ["a_06.csv"]
    config = load_config(job(tmp_path, catalogs=catalogs + "exclude = '*_99.csv'\n"), inspect=False)
    assert any("*_99.csv" in note and "removed no file" in note for note in config.notes)


def test_combine_keys_are_checked_without_outputs(tmp_path):
    for line in ("selection = 5", "uncertainties = 3", "detail_columns = 'x'", "columns = 3"):
        with pytest.raises(ConfigError, match=r"\[combine\]"):
            load_config(job(tmp_path, f"[combine]\n{line}\n"), inspect=False)


def test_initial_wcs_file_must_exist_and_set_is_relative_to_the_current_folder(tmp_path, monkeypatch):
    with pytest.raises(ConfigError, match="image.fits"):
        load_config(job(tmp_path, "[wcs]\ninitial = 'image.fits'\n"), inspect=False)
    fits_reference(tmp_path/"here", "image.fits")
    monkeypatch.chdir(tmp_path/"here")
    config = load_config(job(tmp_path), overrides=parse_overrides(["wcs.initial=image.fits"]), inspect=False)
    assert config.value("wcs.initial") == str((tmp_path/"here"/"image.fits").resolve())


# -- keys and rules needed to run a job -----------------------------------------------------------

def test_alias_starts_with_a_letter(tmp_path):
    """AssociationSet refuses _field; aux and nul are not folder names on Windows."""
    write(tmp_path, REFERENCE, "_field.csv")
    catalogs = "[[catalog]]\nfile = 'ref.csv'\nreference = true\n"
    config = load_config(job(tmp_path, catalogs=catalogs + "[[catalog]]\nfiles = '_*.csv'\n"),
                         inspect=False)
    assert [c.alias for c in config.catalogs] == ["ref", "c_field"]
    assert [_alias(stem) for stem in ("_1", "2mass-J", "con", "COM1", "console")] == \
        ["c_1", "c2mass_J", "ccon", "cCOM1", "console"]
    for alias in ("_x", "Nul"):
        with pytest.raises(ConfigError, match="must start with a letter|not a folder name"):
            load_config(job(tmp_path, catalogs=catalogs + f"[[catalog]]\nfile = '_field.csv'\nalias = '{alias}'\n"),
                        inspect=False)


def test_aliases_differ_by_more_than_case(tmp_path):
    write(tmp_path, REFERENCE, "A.csv")
    write(tmp_path, REFERENCE, "sub/a.csv")
    catalogs = ("[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfile = 'A.csv'\n"
                "[[catalog]]\nfile = 'sub/a.csv'\n")
    with pytest.raises(ConfigError, match="alias") as error:
        load_config(job(tmp_path, catalogs=catalogs), inspect=False)
    assert str(tmp_path/"A.csv") in str(error.value) and str(tmp_path/"sub"/"a.csv") in str(error.value)
    assert len(load_config(job(tmp_path, catalogs=catalogs + "alias = 'other'\n"), inspect=False).catalogs) == 3


def test_wildcards_skip_the_output_folder(tmp_path):
    for name in ("data/one.csv", "results/alignment/one/aligned.csv", "results/old.csv"):
        write(tmp_path, REFERENCE, name)
    catalogs = "[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfiles = '**/*.csv'\n"
    config = load_config(job(tmp_path, catalogs=catalogs), inspect=False)
    assert [c.name for c in config.comparisons] == ["one.csv"]
    assert any("output folder" in note and "2 files" in note for note in config.notes)
    # Results beside the data: only the folders written by the steps are left out.
    config = load_config(job(tmp_path, "[output]\ndirectory = '.'\n", catalogs), inspect=False)
    assert [c.name for c in config.comparisons] == ["one.csv", "aligned.csv", "old.csv"]
    write(tmp_path, REFERENCE, "alignment/one/aligned2.csv")
    config = load_config(job(tmp_path, "[output]\ndirectory = '.'\n", catalogs), inspect=False)
    assert "aligned2.csv" not in [c.name for c in config.comparisons]
    # A folder given on the command line counts, and is relative to the current folder.
    config = load_config(job(tmp_path, catalogs=catalogs), output=tmp_path/"data", inspect=False)
    assert "one.csv" not in [c.name for c in config.comparisons]
    assert config.output["directory"] == tmp_path/"data"


def test_reference_from_the_command_line(tmp_path, monkeypatch):
    path = field(tmp_path)
    for text in ("f_acs_1.txt", "f_acs_1", str(tmp_path/"data"/"f_acs_1.txt"), "data/f_acs_1.txt"):
        config = load_config(path, reference=text, inspect=False)
        assert config.reference.name == "f_acs_1.txt" and len(config.comparisons) == 5
        assert config.reference.roles["band"] == "F814W"  # its wildcard block still applies
    assert not config.catalogs[0].reference
    monkeypatch.chdir(tmp_path/"data")
    assert load_config(path, reference="f_wfc3_2.txt", inspect=False).reference.alias == "f_wfc3_2"
    assert load_config(field(tmp_path, body=FIELD.replace("reference = true\n", "")), reference="gaia_dr3",
                       inspect=False).reference.name == "gaia_dr3.csv"
    with pytest.raises(ConfigError, match="reference 'f_acs_9.txt'.*did you mean 'f_acs"):
        load_config(path, reference="f_acs_9.txt", inspect=False)


def test_steps_given(tmp_path):
    assert not load_config(job(tmp_path), inspect=False).steps_given
    config = load_config(job(tmp_path, "[run]\nsteps = ['align', 'match', 'combine']\n"), inspect=False)
    assert config.steps_given


def test_find_null_values_is_not_a_reading_option(tmp_path):
    body = FIELD.replace("[profile.wfc3]", "read.find_null_values = false\n\n[profile.wfc3]")
    config = load_config(field(tmp_path, "\n[[catalog]]\nfile = 'data/f_acs_1.txt'\nread.find_null_values = true\n",
                               body))
    assert [c.find_null_values for c in config.catalogs] == [False, False, False, False, True, False]
    assert all("find_null_values" not in c.read for c in config.catalogs)
    assert load_config(job(tmp_path), inspect=False).reference.find_null_values
    with pytest.raises(ConfigError, match="find_null_values"):
        load_config(job(tmp_path, "[defaults]\nread.find_null_values = 'no'\n"), inspect=False)


def test_config_from_options(tmp_path, monkeypatch):
    field(tmp_path)
    write(tmp_path, REFERENCE, "odd[1].csv")
    monkeypatch.chdir(tmp_path)
    config = config_from_options("gaia_dr3.csv", ["data/*_acs_*.txt", "odd[1].csv", "gaia_dr3.csv"],
                                 overrides={"align.degree": 2})
    assert config.reference.name == "gaia_dr3.csv" and config.reference.roles["ra"] == "ra"
    assert [c.name for c in config.comparisons] == ["f_acs_1.txt", "f_acs_2.txt", "odd[1].csv"]
    assert config.value("align.degree") == 2 and config.output["directory"] == tmp_path/"results"
    assert not config.steps_given
    assert config_from_options("gaia_dr3.csv", ["data/*"], output="out").output["directory"] == tmp_path/"out"
    for reference, comparisons in (("none.csv", ["data/*"]), ("gaia_dr3.csv", ["none.csv"]),
                                   ("gaia_dr3.csv", ["none*.csv"])):
        with pytest.raises(ConfigError, match="not found: none|'none.*found no file") as error:
            config_from_options(reference, comparisons)
        assert "[[catalog]]" not in str(error.value)
    with pytest.raises(ConfigError, match="comparison"):
        config_from_options("gaia_dr3.csv", [])


def test_proposed_roles_belong_together(tmp_path):
    """The error of another magnitude is never proposed: it would weight averages silently."""
    write(tmp_path, "x,y,mag,magerr,m814\n1,2,18,0.1,17\n", "two.csv")
    blocks = "[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfile = 'two.csv'\n"

    def roles(extra=""):
        return load_config(job(tmp_path, catalogs=blocks+extra)).comparisons[0].roles
    assert roles()["error"] == "magerr" and roles("roles.magnitude = 'mag'\n")["error"] == "magerr"
    assert "error" not in roles("roles.magnitude = 'm814'\n") and "error" not in roles("roles.magnitude = ''\n")
    assert "y" not in roles("roles.x = ''\n") and roles("roles.x = ''\n")["spatial"] == "none"
