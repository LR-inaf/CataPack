"""Results already in the folder: never lost, never used silently with other settings, described by the record."""
import json
import tomllib

import pandas as pd
import pytest
from test_project import SETTINGS, make_job
from test_project_run import BAND, COMBINE, combined, job
from test_project_wcs import make_job as make_wcs_job

from catapack import ConfigError, Project

WCS = "[wcs]\npixel_origin = 1\nrefine_radius_arcsec = 1.0\n[match]\nradius_arcsec = 0.2\n"


def run(path, *steps, output=None, overwrite=True, **overrides):
    overrides = {key.replace("__", "."): value for key, value in overrides.items()}
    return Project.from_config(path, overrides=overrides, output=output).run(list(steps) or None, overwrite=overwrite)


def record_of(summary):
    return tomllib.loads((summary.directory/"catapack-run.toml").read_text(encoding="utf-8"))


def pairs(summary, step):
    return {o.name: o.metrics.get("pairs", o.metrics.get("accepted_pairs")) for o in summary.outcomes if o.step == step}


# -- files of the user ---------------------------------------------------------------------------

@pytest.mark.parametrize("which", ["reference", "comparison", "initial"])
def test_overwrite_never_removes_an_input(tmp_path, which):
    outputs = COMBINE+"ra = 'ref.ra'\ndec = 'ref.dec'\n"
    first = run(job(tmp_path, SETTINGS+outputs))
    source = {"reference": first.directory/"combination"/"combined.parquet",
              "comparison": first.directory/"alignment"/"one"/"aligned.parquet",
              "initial": first.directory/"alignment"/"one"/"aligned.parquet"}[which]
    before = source.read_bytes()
    reference = source if which == "reference" else tmp_path/"ref.csv"
    comparison = source if which == "comparison" else tmp_path/"data"/"two.csv"
    path = tmp_path/"second.toml"
    initial = f"wcs.initial = '{source.as_posix()}'\n" if which == "initial" else ""
    path.write_text(f"{SETTINGS}[combine.outputs]\nm = 'N_PRESENT'\n"
                    f"[[catalog]]\nfile = '{reference.as_posix()}'\nreference = true\nalias = 'r'\n"
                    "roles.ra = 'ra'\nroles.dec = 'dec'\n"
                    + f"[[catalog]]\nfile = '{comparison.as_posix()}'\nalias = 'c'\n{initial}")
    with pytest.raises(ConfigError, match=rf"{source.name}.*input of this job.*another output folder"):
        run(path)
    assert source.read_bytes() == before


def test_a_foreign_summary_is_kept(tmp_path):
    path = job(tmp_path)
    (tmp_path/"summary.json").write_text('{"mine": "precious"}')
    summary = run(path, output=tmp_path)
    assert json.loads((tmp_path/"summary.json").read_text()) == {"mine": "precious"}
    assert any("summary.json" in note and "kept" in note for note in summary.notes)
    again = run(path, output=tmp_path/"other")
    assert run(path, output=again.directory).ok  # its own summary is replaced
    assert json.loads((again.directory/"summary.json").read_text(encoding="utf-8"))["ok"] is True


# -- the record describes the results --------------------------------------------------------------

def same_again(summary, tmp_path):
    """Run the record in a new folder: the same pairs in every step."""
    again = Project.from_config(summary.directory/"catapack-run.toml", output=tmp_path/"again").run()
    for step in ("alignment", "matching"):
        for file in sorted((summary.directory/step).glob("*/*.csv")):
            assert file.read_bytes() == (again.directory/file.relative_to(summary.directory)).read_bytes(), file
    return again


def test_record_keeps_the_settings_of_saved_steps(tmp_path):
    path = job(tmp_path)
    run(path)
    summary = run(path, "combine", match__radius_arcsec=.004)
    assert any("match.radius_arcsec = 0.2 (now 0.004)" in note for note in summary.notes), summary.notes
    record = record_of(summary)
    assert record["match"]["radius_arcsec"] == .2 and record["run"]["steps"] == ["align", "match", "combine"]
    again = same_again(summary, tmp_path)
    pd.testing.assert_frame_equal(combined(summary.directory), combined(again.directory))


def test_record_keeps_the_degree_of_a_saved_alignment(tmp_path):
    path = job(tmp_path)
    run(path)
    summary = run(path, "match", "combine", align__degree=3)
    assert any("align.degree = 1 (now 3)" in note for note in summary.notes)
    assert record_of(summary)["align"]["degree"] == 1
    same_again(summary, tmp_path)


def test_record_keeps_settings_of_one_catalog(tmp_path):
    path = make_job(tmp_path, SETTINGS+COMBINE, extra=BAND+"[[catalog]]\nfile = 'data/one.csv'\nalign.degree = 2\n")[0]
    run(path)
    summary = run(path, "combine", align__degree=3)
    record = record_of(summary)
    degrees = {c["alias"]: c.get("align", {}).get("degree", record["align"]["degree"])
               for c in record["catalog"] if not c.get("reference")}
    assert degrees == {"one": 2, "two": 1, "three": 1}
    same_again(summary, tmp_path)


def test_record_of_automatic_alignment(tmp_path):
    path = job(tmp_path)
    project = Project.from_config(path)
    project.align_all(auto=True)
    assert record_of(project.run(["match"]))["align"]["auto"] is True


def test_record_lists_steps_that_are_up_to_date_in_the_order_they_were_run(tmp_path):
    path = job(tmp_path)
    run(path)
    summary = run(path, "align")
    assert record_of(summary)["run"]["steps"] == ["align"]
    assert any("match, combine" in note and "out of date" in note for note in summary.notes), summary.notes
    assert record_of(run(path, "match"))["run"]["steps"] == ["align", "match"]
    assert record_of(run(path, "combine"))["run"]["steps"] == ["align", "match", "combine"]
    summary = run(path, "align", "match")
    assert record_of(summary)["run"]["steps"] == ["align", "match"]
    same_again(summary, tmp_path)


def test_changed_expressions_make_the_combination_out_of_date(tmp_path):
    path = job(tmp_path)
    run(path)
    path.write_text(path.read_text().replace("WAVE(@F606W)", "AVE(@F606W)"))
    assert record_of(run(path, "match"))["run"]["steps"] == ["align", "match"]


def test_record_run_in_place_with_other_values(tmp_path):
    record = run(job(tmp_path)).directory/"catapack-run.toml"
    summary = run(record, match__radius_arcsec=.004)
    assert record_of(summary)["match"]["radius_arcsec"] == .004
    same_again(summary, tmp_path)


def test_record_after_matching_on_the_sky_and_aligning_later(tmp_path):
    """The matching did not use the later alignment, and must not when the record is run."""
    path = make_wcs_job(tmp_path, {"good": (0., 0.)}, body=SETTINGS)
    run(path, "match")
    summary = run(path, "align")
    record = record_of(summary)
    assert record["run"]["steps"] == ["match", "align"] and record["match"]["coordinates"] == "sky"
    same_again(summary, tmp_path)
    again = run(summary.directory/"catapack-run.toml")  # in its own folder, where the alignment is there already
    assert {o.metrics["coordinates"] for o in again.outcomes if o.step == "match"} == {"sky"}


# -- which positions are matched -------------------------------------------------------------------

def test_wcs_of_this_run_wins_over_an_older_alignment(tmp_path):
    path = make_wcs_job(tmp_path, {"shifted": (.1, .05)}, body=WCS+"[align]\ntolerance = 0.1\n")
    run(path, "align", "match")
    summary = run(path, "wcs", "match")
    assert [o.metrics.get("coordinates") for o in summary.outcomes] == [None, "sky"]
    assert pairs(summary, "match")["shifted.csv"] > 180
    same_again(summary, tmp_path)
    # One step at a time, the positions computed last are used, as in a single run.
    assert run(path, "match").outcomes[0].metrics["coordinates"] == "sky"
    run(path, "align")
    assert run(path, "match").outcomes[0].metrics["coordinates"] == "aligned"
    assert run(path, "align", "wcs", "match").outcomes[-1].metrics["coordinates"] == "sky"
    assert run(path, "wcs", "align", "match").outcomes[-1].metrics["coordinates"] == "aligned"


def test_a_failed_alignment_excludes_until_it_is_done_again(tmp_path):
    """Also from steps run later, that do not use the alignment."""
    path = make_wcs_job(tmp_path, {"good": (0., 0.)}, body=WCS+"[align]\ntolerance = 0.1\n")
    failed = run(path, "align", align__tolerance=1e-7)
    assert failed.outcomes[0].status == "failed"
    summary = run(path, "wcs", "match")
    assert [o.status for o in summary.outcomes] == ["excluded", "excluded"]
    assert all(o.message.startswith("alignment failed: ") for o in summary.outcomes)
    assert run(path, "align").ok
    summary = run(path, "wcs", "match")
    assert summary.ok, summary.outcomes
    same_again(summary, tmp_path)


def test_changed_wcs_settings_are_reported(tmp_path):
    path = make_wcs_job(tmp_path, {"good": (0., 0.)}, body=WCS)
    run(path, "wcs", "match")
    summary = run(path, "match", wcs__sip_degree=2)
    assert any("wcs.sip_degree" in note and "now 2" in note for note in summary.notes), summary.notes
    assert "sip_degree" not in record_of(summary)["wcs"]
