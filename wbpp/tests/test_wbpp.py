"""wbpp tests. PixInsight isn't needed: the program is replaced by a fake that writes a log and masters."""
import json, os, sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wbpp  # noqa: E402

N = 8


def write_xisf(path, **kw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = np.zeros((N, N), "<u2").tobytes()
    keys = "".join(f'<FITSKeyword name="{k}" value="{v}" comment=""/>' for k, v in kw.items())

    def xml(off):
        return (f'<?xml version="1.0" encoding="UTF-8"?><xisf version="1.0"><Image geometry="{N}:{N}:1" '
                f'sampleFormat="UInt16" colorSpace="Gray" location="attachment:{off:010d}:{len(data)}">'
                f'{keys}</Image></xisf>').encode()
    off = 16 + len(xml(0))
    with open(path, "wb") as f:
        f.write(b"XISF0100" + len(xml(off)).to_bytes(4, "little") + b"\0" * 4 + xml(off) + data)


def light(root, night, flt, exp, i):
    write_xisf(os.path.join(root, f"NIGHT_{night}", "LIGHT", f"{night}_{flt}_{exp}s_{i:04d}.xisf"),
               IMAGETYP="'LIGHT'", FILTER=f"'{flt}'", EXPTIME=str(exp))


def flat(root, night, flt):
    write_xisf(os.path.join(root, f"NIGHT_{night}", "FLAT", f"MasterFlat_{night}_{flt}_10s.xisf"),
               IMAGETYP="'Master Flat'", FILTER=f"'{flt}'", EXPTIME="10")


def dark(root, exp):
    write_xisf(os.path.join(root, f"masterDark_{exp}s.xisf"), IMAGETYP="'Master Dark'", EXPTIME=str(exp))


@pytest.fixture
def data(tmp_path):
    """Two nights of H at 600 s, one of O at 600 s and 1200 s, flats and darks for all."""
    sel = str(tmp_path / "Target" / "_selected")
    for i in range(3):
        light(sel, "2026-12-01", "H", 600, i)
        light(sel, "2026-12-02", "H", 600, 10 + i)
        light(sel, "2026-12-02", "O", 600, 20 + i)
        light(sel, "2026-12-02", "O", 1200, 30 + i)
    flat(sel, "2026-12-01", "H")
    flat(sel, "2026-12-02", "H")
    flat(sel, "2026-12-02", "O")
    darks = str(tmp_path / "Darks -10C" / "master")
    for e in (600, 1200):
        dark(darks, e)
    exe = tmp_path / "PixInsight" / "bin" / "PixInsight.sh"
    script = tmp_path / "PixInsight" / "src" / "scripts" / "BatchPreprocessing" / "WBPP.js"
    for p in (exe, script):
        p.parent.mkdir(parents=True)
        p.write_text("")
    return dict(sel=sel, darks=darks, exe=str(exe), script=str(script), tmp=tmp_path)


class FakePixInsight:
    """Stands in for subprocess.Popen: 'runs' WBPP by writing a log and masters into outputDirectory."""
    masters = ("masterLight_BIN-1_FILTER-H_mono.xisf", "masterLight_BIN-1_FILTER-H_mono_autocrop.xisf",
               "masterLight_BIN-1_FILTER-O_mono.xisf")
    log = "WBPP 3.3.1\n** Warning: something small\n* WeightedBatchPreprocessing: 12 s\n"
    calls = []

    def __init__(self, cmd, **kw):
        type(self).calls.append(cmd)
        args = cmd[-1].split(",")
        out = [a.split("=", 1)[1] for a in args if a.startswith("outputDirectory=")][0]
        if self.log is not None:
            os.makedirs(os.path.join(out, "logs"), exist_ok=True)
            with open(os.path.join(out, "logs", "20261228.log"), "w") as f:
                f.write(self.log)
        for m in self.masters:
            os.makedirs(os.path.join(out, "master"), exist_ok=True)
            with open(os.path.join(out, "master", m), "w") as f:
                f.write("x")

    def wait(self, timeout=None):
        return 0

    def terminate(self):
        pass


@pytest.fixture
def fake():
    class P(FakePixInsight):
        calls = []
    return P


def run(data, *extra, popen=None):
    return wbpp.main([data["sel"], "--darks", data["darks"], "--pixinsight", data["exe"], *extra],
                     popen=popen, poll=0.01)


def script_args(cmd):
    return cmd[-1].split(",")


def test_pi_path_wsl_and_native():
    if os.name != "nt":
        assert wbpp.pi_path("/mnt/d/Astro/My Target", True) == "D:/Astro/My Target"
        assert wbpp.pi_path("/mnt/c", True) == "C:/"
        with pytest.raises(ValueError):
            wbpp.pi_path("/home/me/data", True)
        assert wbpp.pi_path("/home/me/data", False) == "/home/me/data"
    else:
        assert wbpp.pi_path(r"D:\Astro\My Target", True) == "D:/Astro/My Target"


def test_find_wbpp(data):
    assert wbpp.find_wbpp(data["exe"]) == data["script"]
    assert wbpp.find_pixinsight(data["exe"]) == data["exe"]
    assert wbpp.find_wbpp(os.path.join(data["sel"], "nothing")) is None


def test_scan_and_summary(data):
    frames = wbpp.scan([data["sel"], data["darks"]])
    assert sum(f["kind"] == "light" for f in frames) == 12
    assert sum(f["kind"] == "flat" and f["master"] for f in frames) == 3
    assert sum(f["kind"] == "dark" for f in frames) == 2
    assert {f["night"] for f in frames if f["kind"] == "light"} == {"2026-12-01", "2026-12-02"}
    lines, groups = wbpp.summary(frames, merge=False)
    assert groups == 3                                     # H 600, O 600, O 1200
    assert any(line.split()[:4] == ["H", "600", "2", "6"] for line in lines)
    lines, groups = wbpp.summary(frames, merge=True)
    assert groups == 2
    assert any(line.split()[:2] == ["O", "600+1200"] for line in lines)
    assert wbpp.problems(frames, True, 10) == []


def test_problems(data):
    os.remove(os.path.join(data["sel"], "NIGHT_2026-12-01", "FLAT", "MasterFlat_2026-12-01_H_10s.xisf"))
    os.remove(os.path.join(data["darks"], "masterDark_1200s.xisf"))
    light(data["sel"] + "_borderline", "2026-12-02", "H", 600, 10)       # same file name as a good sub
    frames = wbpp.scan([data["sel"], data["sel"] + "_borderline", data["darks"]])
    probs = wbpp.problems(frames, True, 10)
    assert any("no flat for night 2026-12-01, filter H (3 lights)" in p for p in probs)
    assert any("no dark within 10 s of 1200 s (3 lights)" in p for p in probs)
    assert any("listed twice" in p for p in probs)
    # without NIGHT grouping, any night's H flat serves
    assert not any("no flat" in p for p in wbpp.problems(frames, False, 10))
    assert wbpp.problems([f for f in frames if f["kind"] != "light"], True, 10) == ["no light frames found"]


def test_master_and_raw_flats_together(data):
    write_xisf(os.path.join(data["sel"], "NIGHT_2026-12-02", "FLAT", "raw_O_0001.xisf"),
               IMAGETYP="'FLAT'", FILTER="'O'", EXPTIME="10")
    probs = wbpp.problems(wbpp.scan([data["sel"], data["darks"]]), True, 10)
    assert probs == ["both a master flat and raw flats for night 2026-12-02, filter O: WBPP gets both"]


def test_output_inside_input_is_refused(data, fake, capsys):
    assert run(data, "--out", os.path.join(data["sel"], "stack"), popen=fake) == 2
    assert "inside the input folder" in capsys.readouterr().err
    assert wbpp.is_inside(os.path.join(data["sel"], "a"), data["sel"])
    assert not wbpp.is_inside(data["sel"] + "_wbpp", data["sel"])
    assert fake.calls == []


def test_dry_run_changes_nothing(data, fake, capsys):
    assert run(data, "-n", popen=fake) == 0
    out = capsys.readouterr().out
    assert "would run:" in out and "automationMode=true" in out and "keywords=NIGHT" in out
    assert fake.calls == []
    assert not os.path.exists(data["sel"] + "_wbpp")


def test_run_reports_and_is_idempotent(data, fake, capsys):
    assert run(data, popen=fake) == 0
    out_dir = data["sel"] + "_wbpp"
    cmd = fake.calls[0]
    assert cmd[:4] == [data["exe"], "-n", "--automation-mode", "--force-exit"]
    args = script_args(cmd)
    assert args[0] == "-r=" + data["script"].replace("\\", "/")
    assert "automationMode=true" in args and "keywords=NIGHT" in args
    assert "outputDirectory=" + out_dir.replace("\\", "/") in args
    assert [a for a in args if a.startswith("dir=")] == ["dir=" + data["sel"].replace("\\", "/"),
                                                         "dir=" + data["darks"].replace("\\", "/")]
    assert not any(a.startswith("lightExposureTolerancePost") for a in args)
    out = capsys.readouterr().out
    assert "(1 warnings)" in out
    assert out.count("master: ") == 3
    assert "expected 3 master lights, found 2" in out           # O 1200 s is missing from the fake masters
    manifest = json.load(open(os.path.join(out_dir, wbpp.MANIFEST)))
    assert len(manifest["masters"]) == 3

    assert run(data, popen=fake) == 0                            # nothing changed
    out = capsys.readouterr().out
    assert "up to date" in out and out.count("master: ") == 3 and "(1 warnings)" in out
    assert len(fake.calls) == 1

    assert run(data, "--force", popen=fake) == 0
    assert len(fake.calls) == 2

    light(data["sel"], "2026-12-02", "H", 600, 99)               # a new sub
    assert run(data, popen=fake) == 0
    assert len(fake.calls) == 3

    assert run(data, "--merge-exposures", popen=fake) == 0       # a changed setting
    assert len(fake.calls) == 4
    assert f"lightExposureTolerancePost={wbpp.MERGE_TOLERANCE}" in script_args(fake.calls[-1])


def test_settings_and_keywords_pass_through(data, fake):
    assert run(data, "--set", "rejection_4=8", "--set", "autocrop=false", "--keywords", "NIGHT;PANEL post",
               popen=fake) == 0
    args = script_args(fake.calls[0])
    assert "rejection_4=8" in args and "autocrop=false" in args and "keywords=NIGHT;PANEL post" in args
    assert args.index("rejection_4=8") < min(i for i, a in enumerate(args) if a.startswith("dir="))


def test_no_keywords(data, fake):
    os.remove(os.path.join(data["sel"], "NIGHT_2026-12-01", "FLAT", "MasterFlat_2026-12-01_H_10s.xisf"))
    assert run(data, "--keywords", "none", popen=fake) == 0          # the other night's H flat serves
    assert not any(a.startswith("keywords=") for a in script_args(fake.calls[0]))


def test_missing_flat_stops_the_run(data, fake, capsys):
    os.remove(os.path.join(data["sel"], "NIGHT_2026-12-01", "FLAT", "MasterFlat_2026-12-01_H_10s.xisf"))
    assert run(data, popen=fake) == 1
    assert "PROBLEM: no flat for night 2026-12-01, filter H" in capsys.readouterr().out
    assert fake.calls == []
    assert run(data, "--allow-missing", popen=fake) == 0
    assert len(fake.calls) == 1


def test_skip_missing_leaves_those_lights_out(data, fake, capsys):
    os.remove(os.path.join(data["sel"], "NIGHT_2026-12-01", "FLAT", "MasterFlat_2026-12-01_H_10s.xisf"))
    assert run(data, "--skip-missing", popen=fake) == 0
    out = capsys.readouterr().out
    assert "left out: 3 light(s), no flat for night 2026-12-01, filter H" in out
    assert "PROBLEM" not in out and "lights left out" in out
    dirs = [a[4:] for a in script_args(fake.calls[0]) if a.startswith("dir=")]
    staged = os.path.join(data["sel"] + "_wbpp", wbpp.STAGE, "0__selected")
    assert dirs[0] == staged.replace("\\", "/") and dirs[1] == data["darks"].replace("\\", "/")
    names = sorted(f for _, _, fs in os.walk(staged) for f in fs)
    assert len(names) == 11 and not any(n.startswith("2026-12-01_H") for n in names)      # 9 lights, 2 flats
    assert len(os.listdir(os.path.join(data["sel"], "NIGHT_2026-12-01", "LIGHT"))) == 3   # the input is untouched
    assert run(data, "--skip-missing", popen=fake) == 0 and len(fake.calls) == 1          # up to date


def test_skip_missing_without_a_dark(data, fake, capsys):
    os.remove(os.path.join(data["darks"], "masterDark_1200s.xisf"))
    assert run(data, "--skip-missing", popen=fake) == 0
    assert "left out: 3 light(s), no dark within 10 s of 1200 s" in capsys.readouterr().out
    assert run(data, "--force", popen=fake) == 1                                            # without the flag it still stops


def test_skip_missing_changes_nothing_when_all_is_there(data, fake, capsys):
    assert run(data, "--skip-missing", popen=fake) == 0
    out = capsys.readouterr().out
    assert "left out" not in out and "hard-linked copy" not in out


def test_comma_in_path_is_staged(data, fake, capsys):
    darks = str(data["tmp"] / "Darks -10C, Gain 100" / "master")
    for e in (600, 1200):
        dark(darks, e)
    with open(os.path.join(darks, "notes.txt"), "w") as f:
        f.write("not an image")
    assert wbpp.main([data["sel"], "--darks", darks, "--pixinsight", data["exe"]], popen=fake, poll=0.01) == 0
    args = script_args(fake.calls[0])                             # split at commas: none may be inside a value
    dirs = [a[4:] for a in args if a.startswith("dir=")]
    assert len(dirs) == 2 and all("," not in d for d in dirs)
    staged = os.path.join(data["sel"] + "_wbpp", wbpp.STAGE, "1_master")
    assert dirs[1] == staged.replace("\\", "/")
    assert sorted(os.listdir(staged)) == ["masterDark_1200s.xisf", "masterDark_600s.xisf"]
    assert "comma in path" in capsys.readouterr().out


def test_comma_in_output_or_setting_is_refused(data, fake, capsys):
    assert run(data, "--out", str(data["tmp"] / "out, put"), popen=fake) == 2
    assert run(data, "--set", "referenceImage=a,b", popen=fake) == 2
    assert run(data, "--set", "novalue", popen=fake) == 2
    assert fake.calls == []


def test_failed_runs(data, fake, capsys):
    fake.log = "WBPP 3.3.1\n*** Error: WeightedBatchPreprocessing has stopped: out of disk\n"
    assert run(data, popen=fake) == 1
    out = capsys.readouterr().out
    assert "FAILED: WBPP stopped with an error" in out and "out of disk" in out
    assert not os.path.exists(os.path.join(data["sel"] + "_wbpp", wbpp.MANIFEST))

    fake.log, fake.masters = "WBPP 3.3.1\n", ("masterFlat_BIN-1_FILTER-H_mono.xisf",)
    assert run(data, "--out", str(data["tmp"] / "o2"), popen=fake) == 1
    assert "no master light was written" in capsys.readouterr().out

    fake.log, fake.masters = None, ()
    assert run(data, "--out", str(data["tmp"] / "o3"), popen=fake) == 1
    assert "no WBPP log was written" in capsys.readouterr().out


def test_failed_step_gives_exit_code_3(data, fake, capsys):
    fake.log = ("[2026-12-28 13:07:50] *** Error: The catalog server answered with HTTP status 404\n"
                "[2026-12-28 13:07:50] ** Warning: Astrometric solution failed: D:/out/master/masterLight_H.xisf\n"
                "[2026-12-28 13:07:51] *** Error: The catalog server answered with HTTP status 404\n"
                "[2026-12-28 13:07:52] ** Warning: Execution summary: 1 operation(s) failed, "
                "0 canceled or not executed, 2 frame(s) excluded; see the log file for details.\n")
    assert run(data, popen=fake) == 3
    out = capsys.readouterr().out
    assert "INCOMPLETE: 1 step(s) failed, 0 not executed" in out
    assert "2 frame(s) excluded by WBPP" in out
    assert out.count("HTTP status 404") == 1                     # repeated lines are printed once
    assert "Astrometric solution failed" in out
    assert run(data, popen=fake) == 3                            # up to date: the last result again
    out = capsys.readouterr().out
    assert "up to date" in out and "INCOMPLETE: 1 step(s) failed" in out and out.count("master: ") == 3
    assert len(fake.calls) == 1


def test_frames_excluded_for_low_weight(data, fake, capsys):
    g = "D:/out/calibrated/Light_BIN-1_8x8_EXPOSURE-600.00s_FILTER-H_mono_NIGHT-2026-12-0"
    line = "[2026-12-28 13:07:5%d] ** Warning: frame rejected [%s_c.xisf - %s < 0.050 | rejected]: %s/%s_c.xisf\n"
    fake.log = (line % (0, "a", "0.013", g + "1", "a") + line % (1, "b", "0.022", g + "1", "b")
                + line % (2, "c", "0.049", g + "2", "c")
                + line % (3, "a", "0.013", g + "1", "a")         # WBPP repeats them in its report
                + "[2026-12-28 13:07:54] ** Warning: Execution summary: 0 operation(s) failed, "
                  "0 canceled or not executed, 3 frame(s) excluded; see the log file for details.\n")
    assert run(data, popen=fake) == 0                            # excluded frames are not a failure
    out = capsys.readouterr().out
    assert "3 frame(s) excluded by WBPP" in out
    assert "2 with weight 0.013 to 0.022, below 0.050: Light_BIN-1_8x8_EXPOSURE-600.00s_FILTER-H_mono_NIGHT-2026-12-01" in out
    assert "1 with weight 0.049 to 0.049, below 0.050: Light_BIN-1_8x8_EXPOSURE-600.00s_FILTER-H_mono_NIGHT-2026-12-02" in out
    assert "INCOMPLETE" not in out


def test_gradient_correction_flag(data, fake):
    assert run(data, "--gradient-correction", popen=fake) == 0
    assert "localNormalizationGradientCorrection=true" in script_args(fake.calls[0])
    assert run(data, "--set", "localNormalizationGradientCorrection=true", popen=fake) == 0
    assert len(fake.calls) == 1                                  # the same settings: up to date


def test_ln_reference_is_not_a_master_light(data, fake, capsys):
    fake.masters = ("LN_Reference_Light_BIN-1_FILTER-H_mono.xisf",)
    assert run(data, popen=fake) == 1
    assert "no master light was written" in capsys.readouterr().out


def test_pixinsight_not_found(data, fake, capsys, monkeypatch):
    monkeypatch.delenv("PIXINSIGHT", raising=False)
    monkeypatch.setattr(wbpp, "PIXINSIGHT_PLACES", ())
    assert wbpp.main([data["sel"], "--darks", data["darks"]], popen=fake) == 2
    assert "PixInsight not found" in capsys.readouterr().err
    assert wbpp.main([data["sel"], "--darks", data["darks"], "-n"], popen=fake) == 0     # a dry run still works
    assert wbpp.main([os.path.join(data["sel"], "nope"), "--darks", data["darks"]], popen=fake) == 2
