"""linear tests. PixInsight isn't needed: the program is replaced by a fake that does what linear.js would."""
import json, os, sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import linear  # noqa: E402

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


def master(folder, flt, exp=600, crop=True):
    name = f"masterLight_BIN-1_8x8_EXPOSURE-{exp}.00s_FILTER-{flt}_mono"
    for n in [name, name + "_autocrop"][:2 if crop else 1]:
        write_xisf(os.path.join(folder, "master", n + ".xisf"), IMAGETYP="'Master Light'", FILTER=f"'{flt}'")


@pytest.fixture
def data(tmp_path):
    """A WBPP output folder with H, O, S, R, G, B masters, and a PixInsight installation with its curve library."""
    wb = str(tmp_path / "Target wbpp")
    for f in "HOS":
        master(wb, f)
    for f in "RGB":
        master(wb, f, 60)
    write_xisf(os.path.join(wb, "master", "LN_Reference_H.xisf"), FILTER="'H'")
    pi = tmp_path / "PixInsight"
    (pi / "bin").mkdir(parents=True)
    (pi / "library").mkdir()
    (pi / "bin" / "PixInsight.sh").write_text("")
    (pi / "library" / "filters.xspd").write_text(
        '<xspd><Filter name="Sony IMX411/455/461/533/571" channel="Q" data="400,0.7,700,0.5"/>'
        '<Filter name="Acme R" channel="R" data="600,0,620,1"/><Filter name="Acme G" channel="G" data="500,0,520,1"/>'
        '<Filter name="Acme B" channel="B" data="400,0,420,1"/></xspd>')
    (pi / "library" / "white-references.xspd").write_text(
        '<xspd><WhiteRef name="Photon Flux" data="300,1,1100,1"/><WhiteRef name="Average Spiral Galaxy" data="300,1,1100,2"/></xspd>')
    return dict(wb=wb, exe=str(pi / "bin" / "PixInsight.sh"), tmp=tmp_path)


class FakePixInsight:
    """Stands in for subprocess.Popen: does what linear.js does, with empty files."""
    calls, jobs = [], []
    fail = ()               # step names (start of) that fail
    result = True

    def __init__(self, cmd, **kw):
        type(self).calls.append(cmd)
        script, jobarg = cmd[-1][3:].split(",")
        assert os.path.isfile(script)
        with open(jobarg.split("=", 1)[1], encoding="utf-8") as f:
            job = json.load(f)
        type(self).jobs.append(job)
        res = dict(finished=True, error=None, steps=[], outputs=[])

        def step(name, files):
            ok = not any(name.startswith(x) for x in self.fail)
            res["steps"].append(dict(name=name, ok=ok, seconds=1, note="" if ok else "Error: boom"))
            for kind, f in files if ok else []:
                p = os.path.join(job["tmp"], *f.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "wb").close()
                res["outputs"].append(dict(file=f, kind=kind, width=N, height=N, channels=1, median=[0.01], mad=[0.001],
                                           solved=True))
            return ok
        for m in job["masters"]:
            step(f"{m['filter']}: BlurXTerminator, correct only",
                 [("master", m["file"]), ("preview", "preview/" + m["file"][:-5] + ".jpg")])
        for c in job["colour"]:
            n = c["name"]
            if step(f"{n}: combine", []) and step(f"{n}: SPCC", [("colour", n + ".xisf"), ("preview", f"preview/{n}.jpg")]):
                if c["stars"] == "remove":
                    step(f"{n}: remove stars", [("starless", n + "_starless.xisf")])
                else:
                    step(f"{n}: extract stars", [("stars", n + "_stars.xisf")])
        with open(os.path.join(job["tmp"], "linear.log"), "w") as f:
            f.write("12:00:00 done\n")
        if self.result:
            with open(job["result"], "w") as f:
                json.dump(res, f)

    def wait(self, timeout=None):
        return 0

    def terminate(self):
        pass


@pytest.fixture
def fake():
    FakePixInsight.calls, FakePixInsight.jobs, FakePixInsight.fail, FakePixInsight.result = [], [], (), True
    return FakePixInsight


def run(data, *extra, popen=None, running=lambda exe: False, paths=None):
    return linear.main(list(paths or [data["wb"]]) + ["--pixinsight", data["exe"], *extra],
                       popen=popen or FakePixInsight, poll=0.01, running=running)


def test_canonical():
    assert [linear.canonical(x) for x in ("H", "'Ha'", "OIII", "s2", "Lum", "Red", "g", " B ", "X", None)] == \
        ["H", "H", "O", "S", "L", "R", "G", "B", None, None]


def test_find_masters_takes_autocrop(data):
    m = linear.find_masters([data["wb"]])
    assert sorted(m) == ["B", "G", "H", "O", "R", "S"]
    assert all(p.endswith("_autocrop.xisf") for p in m.values())
    assert not any("autocrop" in p for p in linear.find_masters([data["wb"]], autocrop=False).values())


def test_two_masters_for_one_filter(data, fake, capsys):
    master(data["wb"], "H", 1200)
    assert run(data) == 2
    assert "two masters for filter H" in capsys.readouterr().err
    assert not fake.calls


def test_dry_run_changes_nothing(data, fake, capsys):
    assert run(data, "-n") == 0
    out = capsys.readouterr().out
    assert "SHO: combine S, H, O" in out and "RGB: combine R, G, B" in out and "would run" in out
    assert not fake.calls and not os.path.exists(os.path.join(data["wb"], "linear"))


def test_run_writes_and_is_idempotent(data, fake, capsys):
    assert run(data, "--name", "Tgt") == 0
    out = os.path.join(data["wb"], "linear")
    for f in ("Tgt_H.xisf", "Tgt_O.xisf", "Tgt_S.xisf", "Tgt_R.xisf", "Tgt_G.xisf", "Tgt_B.xisf", "Tgt_SHO.xisf",
              "Tgt_SHO_starless.xisf", "Tgt_RGB.xisf", "Tgt_RGB_stars.xisf", "preview/Tgt_SHO.jpg", "linear.log",
              "linear-run.json"):
        assert os.path.isfile(os.path.join(out, *f.split("/"))), f
    assert not os.path.exists(os.path.join(out, "_tmp"))
    job = fake.jobs[0]
    sho, rgb = job["colour"]
    assert sho["channels"] == ["S", "H", "O"] and sho["narrowband"] and sho["stars"] == "remove"
    assert sho["wavelength"] == [671.6, 656.3, 500.7] and sho["bandwidth"] == [4.5, 3.5, 4.5]
    assert sho["white"]["name"] == "Photon Flux"
    assert rgb["stars"] == "extract" and rgb["white"]["name"] == "Average Spiral Galaxy"
    assert rgb["curves"][0]["name"] == "touptek-lrgb R" and rgb["curves"][0]["data"].startswith("390,0,")
    assert rgb["qe"]["data"] == "400,0.7,700,0.5"
    assert fake.calls[0][1:4] == ["-n", "--automation-mode", "--force-exit"]
    capsys.readouterr()
    assert run(data, "--name", "Tgt") == 0
    assert "up to date" in capsys.readouterr().out and len(fake.calls) == 1
    assert run(data, "--name", "Tgt", "--force") == 0 and len(fake.calls) == 2
    assert run(data, "--name", "Tgt", "--bandwidth", "H=7") == 0 and len(fake.calls) == 3      # a setting changed


def test_palette_and_settings(data, fake):
    out = str(data["tmp"] / "o")
    assert run(data, "--palette", "HOO", "--bandwidth", "H=7", "O=6.5", "--rgb-filters", "Acme", "--out", out) == 0
    hoo, rgb = fake.jobs[0]["colour"]
    assert hoo["name"] == "HOO" and hoo["channels"] == ["H", "O", "O"] and hoo["bandwidth"] == [7, 6.5, 6.5]
    assert [c["name"] for c in rgb["curves"]] == ["Acme R", "Acme G", "Acme B"] and rgb["curves"][2]["data"] == "400,0,420,1"
    assert os.path.isfile(os.path.join(out, "HOO_starless.xisf"))
    assert run(data, "--palette", "none", "--out", out) == 0
    assert [c["name"] for c in fake.jobs[1]["colour"]] == ["RGB"]


def test_hoo_without_s_and_no_rgb(tmp_path, data, fake, capsys):
    wb = str(tmp_path / "two")
    master(wb, "H")
    master(wb, "O")
    master(wb, "R", 60)
    assert run(data, paths=[wb]) == 0
    out = capsys.readouterr().out
    assert [c["name"] for c in fake.jobs[0]["colour"]] == ["HOO"]
    assert "no RGB: needs masters for B, G" in out
    assert [m["filter"] for m in fake.jobs[0]["masters"]] == ["H", "O", "R"]


def test_folder_without_autocrop_masters(tmp_path, data, fake):
    wb = str(tmp_path / "plain")
    master(wb, "H", crop=False)
    assert run(data, paths=[wb]) == 0
    assert fake.jobs[0]["masters"][0]["path"].endswith("FILTER-H_mono.xisf") and fake.jobs[0]["colour"] == []


def test_files_as_input_need_out(data, fake, capsys):
    files = [os.path.join(data["wb"], "master", f"masterLight_BIN-1_8x8_EXPOSURE-600.00s_FILTER-{f}_mono.xisf") for f in "HO"]
    assert run(data, paths=files) == 2
    assert "--out is needed" in capsys.readouterr().err
    assert run(data, "--out", str(data["tmp"] / "o"), paths=files) == 0
    assert [m["filter"] for m in fake.jobs[0]["masters"]] == ["H", "O"]


def test_failed_step_gives_exit_code_3(data, fake, capsys):
    fake.fail = ("RGB: SPCC",)
    assert run(data) == 3
    out = capsys.readouterr().out
    assert "FAILED" in out and "RGB: SPCC" in out and "not written: RGB.xisf, RGB_stars.xisf" in out
    d = os.path.join(data["wb"], "linear")
    assert os.path.isfile(os.path.join(d, "SHO_starless.xisf")) and not os.path.exists(os.path.join(d, "RGB.xisf"))
    assert not os.path.exists(os.path.join(d, "linear-run.json"))
    fake.fail = ()
    assert run(data) == 0 and len(fake.calls) == 2          # not "up to date" after a failed run


def test_no_result_is_a_failure(data, fake, capsys):
    fake.result = False
    assert run(data) == 1
    assert "wrote no result" in capsys.readouterr().out


def test_refuses_when_pixinsight_is_open(data, fake, capsys):
    assert run(data, running=lambda exe: True) == 1
    assert "already open" in capsys.readouterr().err and not fake.calls
    assert run(data, "--allow-running", running=lambda exe: True) == 0


def test_bad_arguments(data, fake, capsys):
    assert run(data, "--bandwidth", "X=3") == 2
    assert run(data, "--rgb-filters", "Nobody") == 2
    assert 'no curve "Nobody R"' in capsys.readouterr().err
    assert run(data, "--qe", "No sensor") == 2
    assert run(data, "--out", str(data["tmp"] / "a,b")) == 2
    assert run(data, "--name", "a/b") == 2
    assert not fake.calls


def test_pixinsight_not_found(data, fake, capsys, monkeypatch):
    monkeypatch.setattr(linear, "find_pixinsight", lambda given=None: None)
    assert run(data) == 2
    assert "PixInsight not found" in capsys.readouterr().err


def test_curve_file():
    c = linear.file_curves(linear.CURVES)
    assert [x["name"] for x in c] == ["touptek-lrgb R", "touptek-lrgb G", "touptek-lrgb B"]
    v = [float(x) for x in c[1]["data"].split(",")]
    wl, t = v[0::2], v[1::2]
    assert wl[0] == 390 and max(t) > 0.95 and t[wl.index(540)] > 0.9 and t[wl.index(600)] == 0
