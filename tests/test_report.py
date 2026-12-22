"""What catapack run and print(summary) show: tables that fill up, totals as median (min; max), levels of detail."""
import json
from itertools import pairwise

import pandas as pd
import pytest
from test_config import job as config_job
from test_project import SETTINGS, make_job

from catapack import ConfigError, Project, load_config
from catapack.cli import main
from catapack.project import Outcome, RunSummary
from catapack.report import RunReport, merged, position_notes, spread, totals

WARNING = "{}% of the initial candidate pairs were rejected; clipping is used."


def aligned(alias, pairs, rms, percent=35, seconds=4., **options):
    auto = {"settings": {"tolerance": .0126, "max_stars": 80, "rejection": "clip"}, "degree_reason": "degree 2: best",
            "attempts": [{"strategy": "auto", "max_stars": 60, "max_trials": 1500, "success": False, "error": "none"}],
            "degree_study": [{"degree": 1, "heldout_rms": .0043}, {"degree": 2, "heldout_rms": .0034}],
            "warnings": [WARNING.format(percent)]}
    return Outcome(f"{alias}.txt", alias, "align", "done", seconds=seconds, metrics={
        "pairs": pairs, "degree": 2, "unit": "arcsec", "rms_x": rms, "rms_y": 0., "auto_align": auto}, **options)


def matched(alias, pairs, seconds=.3):
    return Outcome(f"{alias}.txt", alias, "match", "done", seconds=seconds, metrics={
        "left_rows": 15000, "right_rows": 70000, "accepted_pairs": pairs, "matched_left_rows": pairs,
        "candidate_pairs": pairs+100, "ambiguous_candidate_pairs": 100, "median_distance": .0047, "unit": "arcsec",
        "coordinates": "aligned"})


OUTCOMES = [aligned("a", 1554, .0034, 31), aligned("b", 1574, .0037, 35, 5.), aligned("c", 1692, .0047, 36, 6.),
            matched("a", 2540), matched("b", 2550), matched("c", 2570)]


def test_spread():
    assert spread([1554, 1692, 1574], "count") == "1,574 (1,554; 1,692)"
    assert spread([.0034, .0037, .0047], "arcsec") == "3.7 (3.4; 4.7) mas"
    assert spread([.05, .06], "pixel") == "0.055 (0.05; 0.06) pixel"
    assert spread([16.9, 17.1, 25], "%") == "17.1 (16.9; 25.0)%"
    assert spread([5], "count") == "5"


def test_equal_texts_are_merged():
    texts = [WARNING.format(n) for n in (31, 35, 36)]
    assert merged([("a", t) for t in texts]) == [(["a", "a", "a"], WARNING.format("35 (31; 36)"))]
    assert merged([("a", "x 1"), ("b", "y 1"), ("c", "x 1")]) == [(["a", "c"], "x 1"), (["b"], "y 1")]


def test_tables_and_totals(tmp_path):
    text = RunSummary(OUTCOMES, [], tmp_path).report()
    lines = text.splitlines()
    assert text == str(RunSummary(OUTCOMES, [], tmp_path))
    head = next(line for line in lines if line.startswith("ALIGN"))
    assert head.split() == ["ALIGN", "pairs", "degree", "rms", "time"]
    row = next(line for line in lines if line.startswith("1/3  a"))
    assert row.split() == ["1/3", "a", "1,554", "2", "3.4", "mas", "4.0", "s"] and len(row) == len(head)
    assert "3 of 3 aligned in 15 s" in lines
    assert ("median (min; max): pairs 1,574 (1,554; 1,692), degree 2 (2; 2), rms 3.7 (3.4; 4.7) mas, "
            "time 5.0 (4.0; 6.0) s") in lines
    assert "3 of 3 matched in 0.9 s" in lines
    assert any("matched 2,550 (2,540; 2,570), of reference 17.0 (16.9; 17.1)%, median sep. 4.7 (4.7; 4.7) mas" in line
               for line in lines)
    assert "DONE  3 of 3 catalogs completed all steps" in lines
    assert "summary.json" in lines[-1] and "{" not in text and "rejected" not in text
    assert text.isascii() and max(map(len, lines[:-1])) <= 120


def test_failures_say_why_in_the_row_and_at_the_end():
    reason = "No reliable alignment. "+"Check the overlap and the roles. "*8
    outcomes = [aligned("a", 1500, .003), Outcome("b.txt", "b", "align", "failed", reason),
                matched("a", 2500), Outcome("b.txt", "b", "match", "excluded", f"alignment failed: {reason}")]
    summary = RunSummary(outcomes, [])
    lines = str(summary).splitlines()
    row = next(line for line in lines if line.startswith("2/2  b"))
    assert "FAILED  No reliable alignment." in row and len(row) <= 120 and row.endswith("...")
    assert "2/2  b         excluded  alignment failed" in lines
    assert "1 of 2 aligned in 4.0 s" in lines and "INCOMPLETE  1 of 2 catalogs completed all steps" in lines
    end = " ".join(" ".join(lines[lines.index("INCOMPLETE  1 of 2 catalogs completed all steps"):]).split())
    assert f"b: align failed. {reason.strip()}" in end and end.count("No reliable") == 1
    quiet = summary.report(0)
    assert "INCOMPLETE" in quiet and "b: align failed" in quiet and "ALIGN" not in quiet and "Pairs" not in quiet


def test_values_are_not_broken_and_attempts_are_a_detail():
    outcomes = [aligned(name, 123456789+i, 12.3456+i, seconds=3000.+i) for i, name in enumerate("abc")]
    total = str(RunSummary(outcomes, [])).split("median (min; max): ")[1].split("\n\n")[0]
    assert "\n  " in total and all(line.count("(") == line.count(")") for line in total.splitlines())
    summary = RunSummary([Outcome("b", "b", "align", "failed", "Nothing found. Attempts: auto: no.")], [])
    assert str(summary).splitlines()[-1] == "  b: align failed. Nothing found. (-v lists the attempts)"
    assert "Attempts: auto: no." in summary.report(2)


def test_levels_of_detail(tmp_path):
    summary = RunSummary(OUTCOMES, [], tmp_path)
    one, two, three = (summary.report(n) for n in (1, 2, 3))
    assert "Warning (all 3 catalogs): 35 (31; 36)% of the initial candidate pairs were rejected" in " ".join(two.split())
    assert "tolerance 12.6 mas, 80 stars, clip" in two and "degree 2: best" in two and "ambiguous" in two
    assert "attempt" not in two and "attempt 1" in three and "held-out rms" in three
    assert len(one) < len(two) < len(three) and len(summary.report(0).splitlines()) <= 3


def test_long_and_repeated_notes_are_short_by_default():
    names = "The catalogs changed since the previous run in this folder: 1 added, 9 removed. "+"M:/data/x.txt, "*30
    notes = [f"{n}.txt: mag: 99.999 treated as missing ({k} rows)" for n, k in (("a", 28), ("b", 30), ("c", 35))]+[names]
    summary = RunSummary(OUTCOMES, notes)
    lines = str(summary).splitlines()
    assert "Note (all 3 catalogs): mag: 99.999 treated as missing (30 (28; 35) rows)" in lines
    assert ("Note: The catalogs changed since the previous run in this folder: 1 added, 9 removed. "
            "(-v shows the rest)") in lines
    assert " ".join(summary.report(2).split()).count("M:/data/x.txt") == 30 and "a.txt: mag: 99.999" in summary.report(2)


def test_combination_warnings_are_always_shown():
    outcome = Outcome("combined", "combined", "combine", "done", "without b: alignment failed", seconds=1., metrics={
        "objects": 2000, "columns": ["V", "V_ERR"], "catalogs": ["r", "a"], "warnings": ["few points"]})
    text = str(RunSummary([outcome], []))
    row = next(line for line in text.splitlines() if line.startswith("1/1"))
    assert row.split() == ["1/1", "combined", "2,000", "2", "2", "1.0", "s"]
    assert "Warning: few points" in text and "without b: alignment failed" in text and "DONE" in text


def test_wcs_table_uses_the_residual_of_the_positions_in_use():
    def outcome(alias, status):
        return Outcome(alias, alias, "wcs", "done", metrics={"status": status, "pairs": 100, "before_arcsec": .02,
                       "after_arcsec": .01, "p_value": .5, "shift_arcsec": .001})
    lines = str(RunSummary([outcome("a", "refined"), outcome("b", "consistent")], [])).splitlines()
    assert next(line for line in lines if line.startswith("1/2")).split()[2:6] == ["refined", "100", "10.0", "mas"]
    assert next(line for line in lines if line.startswith("2/2")).split()[2:6] == ["consistent", "100", "20.0", "mas"]


def test_rows_appear_while_the_job_runs(tmp_path):
    path, _ = make_job(tmp_path, SETTINGS, names=("one", "two"))
    project, lines, seen = Project.from_config(path), [], []
    report = RunReport(lines.append, project=project)

    class Watch:
        def started(self, step, total):
            report.started(step, total)
            seen.append(("started", step, len(lines)))

        def __call__(self, *options):
            report(*options)
            seen.append((options[0].step, options[1], len(lines)))
    summary = project.run(["align", "match"], progress=Watch())
    report.finish(summary)
    assert [s[:2] for s in seen] == [("started", "align"), ("align", 1), ("align", 2),
                                     ("started", "match"), ("match", 1), ("match", 2)]
    assert all(a[2] < b[2] for a, b in pairwise(seen))
    text = "\n".join(lines)
    assert text.startswith("CataPack run: job.toml") and "ref.csv (250 rows)" in text and "Comparisons  2 catalogs" in text
    assert "Steps        align, match" in text


def test_cli_levels_and_json(tmp_path, capsys):
    path, _ = make_job(tmp_path, SETTINGS+"[run]\nsteps = ['align', 'match']\n", names=("one", "two"))
    command = ["run", str(path), "--overwrite"]

    def shown(*options):
        assert main([*command, *options]) == 0
        return capsys.readouterr()
    normal = shown()
    assert "ALIGN" in normal.out and "median (min; max)" in normal.out and "{" not in normal.out and not normal.err
    quiet = shown("-q").out
    assert "DONE" in quiet and "ALIGN" not in quiet
    assert "ambiguous" in shown("-v").out and shown("-vvv").out.count("files: ") == 4
    assert "ambiguous" in shown("--verbosity", "2").out
    result = shown("--json")
    assert json.loads(result.out)["ok"] is True and "ALIGN" in result.err
    path.write_text(path.read_text().replace("[run]\n", "[run]\nverbosity = 0\n"))
    assert "ALIGN" not in shown().out and "ALIGN" in shown("--verbosity", "1").out
    with pytest.raises(SystemExit):
        main([*command, "-q", "-v"])
    with pytest.raises(SystemExit):
        main([*command, "--verbosity", "7"])


def test_verbosity_in_the_file(tmp_path):
    assert load_config(config_job(tmp_path, "[run]\nverbosity = 2\n"), inspect=False).verbosity == 2
    assert load_config(config_job(tmp_path, ""), inspect=False).verbosity == 1
    for wrong in ("5", "-1", "true", "'high'"):
        with pytest.raises(ConfigError, match="verbosity"):
            load_config(config_job(tmp_path, f"[run]\nverbosity = {wrong}\n"), inspect=False)


# -- catapack summary ----------------------------------------------------------------------------

def test_summary_command_repeats_the_text_of_the_run(tmp_path, capsys, monkeypatch):
    body = SETTINGS+"[run]\nverbosity = 2\n[combine]\noutputs = { m = 'AVE(one.mag)' }\n"
    path, _ = make_job(tmp_path, body, names=("one", "two", "three"), noise=("three",))
    monkeypatch.chdir(tmp_path)
    for level in ("0", "1", "2", "3"):
        assert main(["run", str(path), "--overwrite", "--verbosity", level]) == 1
        live = capsys.readouterr().out
        assert live.startswith("INCOMPLETE" if level == "0" else "CataPack run: job.toml")
        for where in ("results", "job.toml", "results/summary.json", "results/catapack-run.toml"):
            assert main(["summary", where, "--verbosity", level]) == 0
            shown = capsys.readouterr()
            assert shown.out == live and not shown.err, (level, where)
    assert main(["summary", "job.toml"]) == 0  # the level of the file
    assert capsys.readouterr().out.count("candidates") == 2
    assert main(["summary"]) == 0 and "ALIGN" in capsys.readouterr().out  # results, in the current folder
    assert main(["run", str(path), "--overwrite", "--steps", "combine", "-v"]) == 0
    live = capsys.readouterr().out
    assert main(["summary", "results", "-v"]) == 0 and capsys.readouterr().out == live
    assert RunSummary.load("results").report(2) == live.rstrip("\n")


def test_summary_of_a_moved_folder(tmp_path, capsys, monkeypatch):
    path, _ = make_job(tmp_path, SETTINGS, names=("one",))
    summary = Project.from_config(path).run(["align"])
    (tmp_path/"results").rename(tmp_path/"elsewhere")
    again = RunSummary.load(tmp_path/"elsewhere")
    assert again.directory == tmp_path/"elsewhere" and again.outcomes[0].path == tmp_path/"elsewhere"/"alignment"/"one"
    assert again.outcomes[0].metrics == json.loads(json.dumps(summary.outcomes[0].metrics))
    assert again.report().replace("elsewhere", "results") == summary.report()


def test_summary_that_is_missing_wrong_or_old(tmp_path, capsys):
    assert main(["summary", str(tmp_path)]) == 2
    assert "summary.json" in capsys.readouterr().err
    (tmp_path/"summary.json").write_text('{"mine": 1}')
    assert main(["summary", str(tmp_path)]) == 2
    assert "not written by CataPack" in capsys.readouterr().err
    path, _ = make_job(tmp_path/"b", SETTINGS, names=("one",))
    project = Project.from_config(path)
    project.run(["align"])
    project.match_all()  # changes the results, without a new summary
    assert main(["summary", str(path)]) == 0
    shown = capsys.readouterr()
    assert "ALIGN" in shown.out and "MATCH" not in shown.out and "changed after this summary" in shown.err


def test_totals_and_notes_are_those_of_the_report(tmp_path):
    path, _ = make_job(tmp_path)
    frame = pd.read_csv(tmp_path/"data"/"one.csv")
    frame.loc[:2, "x"] = float("nan")
    frame.to_csv(tmp_path/"data"/"one.csv", index=False)
    summary = Project.from_config(path).run(["align", "match"])
    lines = str(summary).splitlines()
    for step in ("align", "match"):
        found = totals([o for o in summary.outcomes if o.step == step])
        assert found[0].startswith("3 of 3 ") and found[1].startswith("median (min; max): pairs " if step == "align"
                                                                      else "median (min; max): matched ")
        assert set(found) <= set(lines)
    notes = position_notes("ref.csv", summary.outcomes)
    assert notes == ["one.csv: 3 rows have no position: left out of the pairs, kept in the results"]
    assert notes[0] in summary.notes
