"""pipeline tests: the four tools are replaced by fakes that record their arguments."""
import json, os, struct, sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import pipeline  # noqa: E402

N = 16


def write_master(path, flt, sigma, seed=1):
    """A Float32 XISF master light with Gaussian noise of the given sigma (in 16-bit ADU) and one star pixel."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = (0.01 + np.random.default_rng(seed).normal(0, sigma / 65535, (N, N))).astype("<f4")
    img[N // 2, N // 2] = 0.11                           # the star: 0.1 above the background whatever the noise
    data = img.tobytes()

    def xml(off):
        return (f'<?xml version="1.0" encoding="UTF-8"?><xisf version="1.0"><Image geometry="{N}:{N}:1" '
                f'sampleFormat="Float32" bounds="0:1" colorSpace="Gray" location="attachment:{off:010d}:{len(data)}">'
                f'<FITSKeyword name="FILTER" value="\'{flt}\'" comment=""/></Image></xisf>').encode()
    off = 16 + len(xml(0))
    with open(path, "wb") as f:
        f.write(b"XISF0100" + struct.pack("<I", len(xml(off))) + b"\0" * 4 + xml(off) + data)


class Tools:
    """Fakes for the four tools. wbpp writes two masters and the big folders; subselect makes _selected."""

    def __init__(self, tmp):
        self.calls, self.codes, self.sigma, self.tmp = [], {}, 2.0, tmp

    def tool(self, name):
        def main(argv):
            self.calls.append((name, list(argv)))
            if name == "subselect" and "--copy" in argv:
                os.makedirs(os.path.join(argv[0], "_selected"), exist_ok=True)
                os.makedirs(os.path.join(argv[0], "_selected_borderline"), exist_ok=True)
            if name == "wbpp" and "-n" not in argv and self.codes.get(name, 0) in (0, 3):
                out = argv[argv.index("--out") + 1]
                for f in "HO":
                    write_master(os.path.join(out, "master", f"masterLight_FILTER-{f}_mono_autocrop.xisf"), f, self.sigma)
                for d in ("calibrated", "registered"):
                    os.makedirs(os.path.join(out, d), exist_ok=True)
                    with open(os.path.join(out, d, "x.xisf"), "wb") as fh:
                        fh.write(b"0" * 1000)
            if name == "subselect" and self.codes.get(name) == "exit":
                sys.exit("no light frames found")
            return self.codes.get(name, 0)
        return main

    def all(self):
        return {n: self.tool(n) for n in ("masterflats", "subselect", "wbpp", "linear")}

    def names(self):
        return [n for n, _ in self.calls]

    def args(self, name):
        return [a for n, a in self.calls if n == name][-1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    target = tmp_path / "Heart Nebula"
    (target / "NIGHT_2026-12-01" / "LIGHT").mkdir(parents=True)
    monkeypatch.setattr(pipeline.linear, "pixinsight_running", lambda exe: False)
    t = Tools(tmp_path)
    return dict(target=str(target), darks=str(tmp_path / "darks"), out=str(tmp_path / "out"), tools=t, tmp=tmp_path)


def run(env, *extra):
    return pipeline.main([env["target"], "--darks", env["darks"], "--out", env["out"], *extra], tools=env["tools"].all())


def test_runs_the_four_steps_in_order(env, capsys):
    assert run(env) == 0
    t = env["tools"]
    assert t.names() == ["masterflats", "subselect", "wbpp", "linear"]
    assert t.args("masterflats") == [env["target"], "--darks", env["darks"]]
    assert t.args("subselect") == [env["target"], "--darks", env["darks"], "--copy"]
    w = t.args("wbpp")
    sel = os.path.join(env["target"], "_selected")
    assert w[:2] == [sel, sel + "_borderline"]
    assert w[w.index("--out") + 1] == os.path.join(env["out"], "wbpp")
    assert {"--merge-exposures", "--skip-missing", "--gradient-correction"} <= set(w) and "--force" not in w
    lin = t.args("linear")
    assert lin[0] == os.path.join(env["out"], "wbpp") and lin[lin.index("--out") + 1] == env["out"]
    assert lin[lin.index("--name") + 1] == "Heart_Nebula"
    out = capsys.readouterr().out
    assert "master H: noise" in out and "summary" in out
    assert os.path.isdir(os.path.join(env["out"], "wbpp", "calibrated"))        # kept without --clean


def test_noise_is_compared_with_the_last_run(env, capsys):
    assert run(env) == 0
    with open(os.path.join(env["out"], "pipeline-run.json")) as f:
        first = json.load(f)["noise"]
    assert 1.3 < first["H"] < 2.7                       # sigma 2 ADU, from 16 x 16 pixels
    env["tools"].sigma = 1.0
    capsys.readouterr()
    assert run(env) == 0
    out = capsys.readouterr().out
    assert "master H: noise" in out and "(was " in out and "-5" in out      # about -50 %
    assert "for the same star signal" in out


def test_noise_comparison_ignores_the_scale_of_the_master(tmp_path):
    a, b = str(tmp_path / "a" / "m.xisf"), str(tmp_path / "b" / "m.xisf")
    write_master(a, "H", 2.0)
    write_master(b, "H", 2.0)
    with open(b, "r+b") as f:                              # the same image at twice the scale
        raw = f.read()
        off = len(raw) - N * N * 4
        f.seek(off)
        f.write((np.frombuffer(raw[off:], "<f4") * 2).astype("<f4").tobytes())
    (n1, s1), (n2, s2) = pipeline.noise_and_signal(a), pipeline.noise_and_signal(b)
    assert abs(n2 / n1 - 2) < 0.01 and abs((n2 / s2) / (n1 / s1) - 1) < 0.01


def test_options_pass_through(env):
    extra = str(env["tmp"] / "extra")
    os.makedirs(os.path.join(extra, "_selected_borderline"))        # left over from an earlier run without --good-only
    assert run(env, "--good-only", "--also", extra, "--no-gradient-correction", "--set", "rejection_4=8",
               "--name", "X", "--palette", "HOO", "--bandwidth", "H=7", "O=7", "--rgb-filters", "Acme", "--force",
               "--pixinsight", "pi.exe") == 0
    t = env["tools"]
    assert t.args("masterflats")[:2] == [env["target"], extra]
    assert [a[0] for n, a in t.calls if n == "subselect"] == [env["target"], extra]
    assert t.args("subselect")[-2:] == ["--copy", "--good-only"]
    w = t.args("wbpp")
    assert w[:3] == [os.path.join(env["target"], "_selected"), os.path.join(extra, "_selected"), "--darks"]
    assert "--gradient-correction" not in w and w[w.index("--set") + 1] == "rejection_4=8" and "--force" in w
    assert w[w.index("--pixinsight") + 1] == "pi.exe"
    lin = t.args("linear")
    assert lin[lin.index("--name") + 1] == "X" and lin[lin.index("--palette") + 1] == "HOO"
    assert lin[lin.index("--bandwidth") + 1:lin.index("--bandwidth") + 3] == ["H=7", "O=7"]
    assert lin[lin.index("--rgb-filters") + 1] == "Acme" and "--force" in lin


def test_dry_run_copies_nothing(env, capsys):
    assert run(env, "-n") == 0
    t = env["tools"]
    assert t.names() == ["masterflats", "subselect"]            # nothing copied yet, so nothing to stack
    assert "-n" in t.args("masterflats") and "--copy" not in t.args("subselect")
    assert not os.path.exists(env["out"])
    os.makedirs(os.path.join(env["target"], "_selected"))
    assert run(env, "-n") == 0
    assert t.names()[2:] == ["masterflats", "subselect", "wbpp"] and "-n" in t.args("wbpp")
    assert "would run linear.py" in capsys.readouterr().out


def test_no_select_and_no_linear(env):
    os.makedirs(os.path.join(env["target"], "_selected"))
    assert run(env, "--no-select", "--no-linear") == 0
    assert env["tools"].names() == ["wbpp"]


def test_no_selected_folder(env, capsys):
    assert run(env, "--no-select") == 1
    assert env["tools"].names() == []


def test_wbpp_failure_stops(env, capsys):
    env["tools"].codes["wbpp"] = 1
    assert run(env) == 1
    assert env["tools"].names() == ["masterflats", "subselect", "wbpp"]
    assert "WBPP wrote no masters" in capsys.readouterr().err


def test_failed_steps_give_exit_code_3_and_no_clean(env, capsys):
    env["tools"].codes["wbpp"] = 3
    assert run(env, "--clean") == 3
    assert env["tools"].names()[-1] == "linear"
    assert os.path.isdir(os.path.join(env["out"], "wbpp", "calibrated"))
    assert "skipped: a step had failures" in capsys.readouterr().out
    env["tools"].codes = {"linear": 3}
    assert run(env) == 3
    env["tools"].codes = {"linear": 1}
    assert run(env) == 1


def test_clean_after_a_clean_run(env, capsys):
    assert run(env, "--clean") == 0
    wb = os.path.join(env["out"], "wbpp")
    assert not os.path.exists(os.path.join(wb, "calibrated")) and not os.path.exists(os.path.join(wb, "registered"))
    assert os.path.isdir(os.path.join(wb, "master")) and "freed" in capsys.readouterr().out


def test_grading_exit_stops(env, capsys):
    env["tools"].codes["subselect"] = "exit"
    assert run(env) == 1
    assert "no light frames found" in capsys.readouterr().err and "wbpp" not in env["tools"].names()


def test_refuses_when_pixinsight_is_open(env, capsys, monkeypatch):
    monkeypatch.setattr(pipeline.linear, "pixinsight_running", lambda exe: True)
    monkeypatch.setattr(pipeline.wbpp, "find_pixinsight", lambda given=None: "PixInsight.exe")
    assert run(env) == 1
    assert "already open" in capsys.readouterr().err and env["tools"].names() == []
    assert run(env, "--allow-running") == 0


def test_bad_arguments(env, capsys):
    assert pipeline.main([str(env["tmp"] / "nope"), "--darks", "d", "--out", env["out"]], tools=env["tools"].all()) == 2
    assert pipeline.main([env["target"], "--darks", "d", "--out", os.path.join(env["target"], "o")], tools=env["tools"].all()) == 2
    assert pipeline.main([env["target"], "--darks", "d", "--out", env["out"], "--also", str(env["tmp"] / "nope")],
                         tools=env["tools"].all()) == 2
    assert env["tools"].names() == []
