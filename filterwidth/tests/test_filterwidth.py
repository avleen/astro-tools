"""Tests for filterwidth.py: synthetic star lists with a known filter width, no ASTAP and no PixInsight."""
import math
import os
import re
import sys
import zlib

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import filterwidth as fw  # noqa: E402

LIB = """<?xml version="1.0"?>
<xspd>
<Filter name="Box R" channel="R" data="{R}"/>
<Filter channel="G" name="Box G" data="{G}"/>
<Filter name="Box B" channel="B" data="{B}"/>
<Filter name="Box L" channel="L" data="{L}"/>
<Filter name="Flat sensor" channel="Q" data="300,0.8,1000,0.8"/>
<Filter name="Tilted sensor" channel="Q" data="300,0.9,1000,0.4"/>
</xspd>
"""


def box(lo, hi, top=0.95):
    return f"{lo - 1},0,{lo},{top},{hi},{top},{hi + 1},0"


BOXES = dict(R=(590, 700), G=(500, 580), B=(400, 515), L=(400, 700))


@pytest.fixture
def lib(tmp_path):
    d = tmp_path / "library"
    d.mkdir()
    (d / "filters.xspd").write_text(LIB.format(**{k: box(*v) for k, v in BOXES.items()}), encoding="utf-8")
    return str(d)


def model(qe="300,0.8,1000,0.8"):
    return fw.Model({k: fw.pairs(box(*v)) for k, v in BOXES.items()}, fw.pairs(qe))


def sub(m, k, night, teff=5200.0, width=4.0, X=1.2, cloud=1.0, n=600, faint=None, noise=0.01, seed=0):
    """A sub's star list: n stars over 5 magnitudes, with the signal filter k gives for stars of temperature teff."""
    rng = np.random.default_rng(1)                       # the same stars in every sub
    keys = np.sort(rng.choice(10 ** 12, n, replace=False).astype(np.int64))
    bright = 10 ** (-0.4 * rng.uniform(0, 5, n))
    per = m.line(k, teff, X) * width if k in "HOS" else m.broad(k, teff, X)
    rate = bright * per * cloud * np.exp(np.random.default_rng(seed + zlib.crc32(f"{k} {night}".encode()) % 1000).normal(0, noise, n))
    keep = np.ones(n, bool) if faint is None else rate > np.quantile(rate, faint)   # a shallow sub loses its faint stars
    return dict(filter=k, night=night, X=X, keys=keys[keep], rate=rate[keep], path=f"{k}_{night}.xisf")


def widths(est):
    return {(e["nb"], e["ref"]): e["width"] for e in est}


# ---------------------------------------------------------------- the method
def test_recovers_width_and_star_colour():
    m = model()
    subs = [sub(m, k, "2026-01-01") for k in "RGB"] + [sub(m, "H", "2026-01-01", width=3.5), sub(m, "O", "2026-01-01", width=4.5),
                                                       sub(m, "S", "2026-01-01", width=6.0)]
    est, teff, fitted, rms = fw.analyse(subs, m)
    w = widths(est)
    assert fitted and abs(teff - 5200) < 60 and rms < 0.01
    assert w[("H", "R")] == pytest.approx(3.5, rel=0.01) and w[("S", "R")] == pytest.approx(6.0, rel=0.01)
    assert w[("O", "G")] == pytest.approx(4.5, rel=0.02) and w[("O", "B")] == pytest.approx(4.5, rel=0.02)
    assert ("H", "G") not in w and ("O", "R") not in w            # a filter that doesn't pass the line is not a reference
    assert all(e["same"] for e in est)


def test_l_filter_is_a_reference_for_all_three():
    m = model()
    subs = [sub(m, "L", "n1")] + [sub(m, k, "n1", width=5.0) for k in "HOS"]
    est, teff, fitted, _ = fw.analyse(subs, m, teff=5200.0)
    assert not fitted and {(e["nb"], e["ref"]) for e in est} == {("H", "L"), ("O", "L"), ("S", "L")}
    assert all(e["width"] == pytest.approx(5.0, rel=0.01) for e in est)


def test_one_broadband_filter_assumes_a_colour():
    m = model()
    est, teff, fitted, rms = fw.analyse([sub(m, "R", "n1", teff=5750.0), sub(m, "H", "n1", teff=5750.0, width=7.0)], m)
    assert not fitted and teff == fw.T_DEFAULT and rms is None
    assert widths(est)[("H", "R")] == pytest.approx(7.0, rel=0.01)


def test_shallow_narrowband_sub_does_not_bias_the_ratio():
    """The narrowband sub has only the brightest 40 % of the stars; the answer must not move."""
    m = model()
    subs = [sub(m, "R", "n1"), sub(m, "H", "n1", width=3.5, faint=0.6, noise=0.05)]
    est, *_ = fw.analyse(subs, m, teff=5200.0)
    assert widths(est)[("H", "R")] == pytest.approx(3.5, rel=0.02)


def test_cloudy_sub_is_not_used():
    m = model()
    subs = [sub(m, "R", "n1"), sub(m, "R", "n1", cloud=0.7, seed=5),
            sub(m, "H", "n1", width=3.5), sub(m, "H", "n1", width=3.5, cloud=0.6, seed=7)]
    est, *_ = fw.analyse(subs, m, teff=5200.0)
    assert widths(est)[("H", "R")] == pytest.approx(3.5, rel=0.01)
    assert sorted(round(s["clear"], 1) for s in subs if s["filter"] == "R") == [0.7, 1.0]


def test_patchy_sub_is_left_out():
    """A sub that has lost a third of the stars at every brightness (cloud over part of the frame) is dropped."""
    m = model()
    good, patchy = sub(m, "R", "n1"), sub(m, "R", "n2", cloud=1.2, seed=3)
    keep = np.random.default_rng(9).random(len(patchy["keys"])) > 0.33
    patchy["keys"], patchy["rate"] = patchy["keys"][keep], patchy["rate"][keep]
    kept, lost = fw.rank_subs([good, patchy], 0.1)
    assert kept == [good] and lost == [patchy]
    assert fw.coverage(patchy, good) < fw.COVER < fw.coverage(good, good)


def test_same_night_preferred_and_falls_back_to_best():
    m = model()
    r1, r2 = sub(m, "R", "n1"), sub(m, "R", "n2", cloud=0.8, seed=2)
    h2, h3 = sub(m, "H", "n2", width=3.5), sub(m, "H", "n3", width=3.5, cloud=0.9, seed=4)
    for group in ([r1, r2], [h2, h3]):
        fw.rank_subs(group, 0.1)
    # n2 has both filters, but R was not clear that night: clearest against clearest instead
    assert [(a["night"], b["night"], same) for a, b, same in fw.sub_pairs([h2, h3], [r1, r2])] == [("n2", "n1", False)]
    r2b = sub(m, "R", "n2", cloud=0.99, seed=2)
    fw.rank_subs([r1, r2b], 0.1)
    assert [(a["night"], b["night"], same) for a, b, same in fw.sub_pairs([h2, h3], [r1, r2b])] == [("n2", "n2", True)]


def test_airmass_is_taken_out():
    m = model()
    subs = [sub(m, "R", "n1", X=1.05), sub(m, "H", "n2", width=3.5, X=1.9)]
    est, *_ = fw.analyse(subs, m, teff=5200.0)
    assert widths(est)[("H", "R")] == pytest.approx(3.5, rel=0.01)


def test_complete_part_drops_saturated_and_faint_ends():
    keys = np.arange(1000, dtype=np.int64)
    a = dict(keys=keys, rate=np.linspace(1000, 1, 1000))
    b = dict(keys=keys[150:620], rate=np.ones(470))             # b has neither a's brightest 150 nor its faintest 380
    part = fw.complete_part(a, b)
    assert part.min() == 200 and part.max() == 599 and len(part) == 400


def test_star_ratio_needs_enough_stars():
    a = dict(keys=np.arange(30, dtype=np.int64), rate=np.ones(30))
    assert fw.star_ratio(a, a) is None


def est(nb, ref, width, same=True):
    return dict(nb=nb, ref=ref, width=width, same=same, ratio=0.03, stars=500, pairs=1)


def test_combine_prefers_same_night_within_a_field():
    a = [est("O", "G", 4.6, same=False), est("O", "B", 4.1), est("H", "R", 3.3, same=False)]
    final = fw.combine([(a, False)])
    assert final["O"] == (4.1, [4.1], False) and final["H"] == (3.3, [3.3], False)
    assert [e["use"] for e in a] == [False, True, True]


def test_combine_leaves_out_a_doubted_field_when_another_measured_the_filter():
    good, bad = [est("H", "R", 3.3)], [est("H", "R", 3.9), est("S", "R", 4.6)]
    final = fw.combine([(good, False), (bad, True)])
    assert final["H"] == (3.3, [3.3], False)
    assert final["S"] == (4.6, [4.6], True)                       # nobody else measured SII


def test_combine_ignores_widths_that_are_not_narrowband():
    final = fw.combine([([est("H", "R", 95.0), est("O", "G", 4.0), est("O", "B", 4.2)], False)])
    assert "H" not in final and final["O"][0] == pytest.approx(4.1)


def test_main_reports_a_field_whose_broadband_filters_disagree(target, lib, capsys):
    """The G subs were taken through cloud on the only night they were shot: said so, and OIII comes from B."""
    m = model()
    plain = fake_measure(m, dict(H=3.5, O=4.5))

    def cloudy_g(path):
        r = plain(path)
        if fw.linear.canonical(os.path.basename(os.path.dirname(path))) == "G":
            r["rate"] = [0.85 * x for x in r["rate"]]
        return r
    assert fw.main([target, "--filters", "Box", "--qe", "Flat sensor", "--library", lib], measure_fn=cloudy_g) == 0
    out = capsys.readouterr().out
    assert "the broadband filters disagree by more than 0.05 mag" in out and "in doubt, see above" in out
    assert fw.main([target, "--filters", "Box", "--qe", "Flat sensor", "--library", lib], measure_fn=plain) == 0
    assert "disagree" not in capsys.readouterr().out


# ---------------------------------------------------------------- pieces
def test_star_key_round_trip():
    ra, dec = np.array([0.0, 81.612345, 359.99999]), np.array([-89.5, 42.85, 89.99999])
    r2, d2 = fw.key_radec(fw.star_key(ra, dec))
    assert np.allclose(r2, ra, atol=1e-5) and np.allclose(d2, dec, atol=1e-5)
    assert len(set(fw.star_key(ra, dec))) == 3


def test_pairs_scales_percent():
    assert fw.pairs("400,0,500,95")[:, 1].max() == pytest.approx(0.95)
    assert fw.pairs("500,0.9,400,0.1")[0, 0] == 400


def test_read_curve_file(tmp_path):
    p = tmp_path / "f.txt"
    p.write_text("# my filters\nwavelength,R,G,B,L\n400,0,0,90,95\n500,0,90,90,95\n600,90,0,0,95\n700,90,0,0,95\n", encoding="utf-8")
    got = fw.read_curve_file(str(p))
    assert sorted(got) == ["B", "G", "L", "R"] and got["L"][:, 1].max() == pytest.approx(0.95)
    q = tmp_path / "qe.csv"
    q.write_text("400;0.6\n500;0.8\n600;0.7\n700;0.5\n", encoding="utf-8")
    assert list(fw.read_curve_file(str(q))) == ["Q"]
    sp = tmp_path / "spaces.txt"
    sp.write_text("nm   QE\n400  60\n500\t80\n600 , 70\n700  50\n", encoding="utf-8")
    assert fw.read_curve_file(str(sp))["Q"][:, 1].tolist() == [0.6, 0.8, 0.7, 0.5]
    bad = tmp_path / "bad.txt"
    bad.write_text("1,2,3\n4,5,6\n7,8,9\n1,1,1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        fw.read_curve_file(str(bad))


def test_model_passes_and_extinction():
    m = model()
    assert m.passes("R", "H") and m.passes("R", "S") and m.passes("G", "O") and m.passes("B", "O") and m.passes("L", "O")
    assert not m.passes("G", "H") and not m.passes("R", "O")
    assert 0.05 < m.k_ext("R") < m.k_ext("G") < m.k_ext("B") < 0.4
    assert m.k_ext(None, nb="H") == pytest.approx(m.k_ext("R"), abs=0.03)


def test_match_stars_matches_and_drops_blends():
    """Stars drawn at catalogue positions are matched and measured; a pair inside one aperture is dropped."""
    h = w = 400
    wcs = dict(CRPIX1=200.5, CRPIX2=200.5, CRVAL1=80.0, CRVAL2=40.0, CD1_1=-3.6e-4, CD1_2=0.0, CD2_1=0.0, CD2_2=3.6e-4)
    rng = np.random.default_rng(3)
    gx, gy = np.meshgrid(np.arange(40, 380, 34.0), np.arange(40, 380, 34.0))
    x, y = gx.ravel() + rng.uniform(-3, 3, gx.size), gy.ravel() + rng.uniform(-3, 3, gx.size)
    dec = 40.0 + (y + 1 - 200.5) * 3.6e-4
    ra = 80.0 - (x + 1 - 200.5) * 3.6e-4 / np.cos(np.radians(40.0))
    px, py, front = fw.subdepth.world_to_pixel(wcs, ra, dec)
    flux = 10 ** rng.uniform(4.0, 5.0, len(px))
    yy, xx = np.mgrid[:h, :w]
    img = np.full((h, w), 500.0) + rng.normal(0, 3, (h, w))
    for sx, sy, f in zip(px, py, flux):
        img += f / (2 * math.pi * 1.5 ** 2) * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * 1.5 ** 2))
    stars, _ = fw.find_stars(img)
    assert len(stars) >= 0.9 * len(px)
    mag = np.full(len(px), 12.0)
    keys, rate, fwhm = fw.match_stars(img, stars, wcs, ra, dec, mag, 10.0)
    assert len(keys) >= 0.9 * len(px) and 3.0 < fwhm < 4.2
    truth = dict(zip(fw.star_key(ra, dec), flux / 10.0))
    got = np.array([r / truth[k] for k, r in zip(keys, rate)])
    assert np.median(got) == pytest.approx(1.0, abs=0.03)
    # a second catalogue star 3 px from every star: all are blends now
    keys2, *_ = fw.match_stars(img, stars, wcs, np.r_[ra, ra + 3 * 3.6e-4], np.r_[dec, dec], np.r_[mag, mag], 10.0)
    assert len(keys2) == 0
    # stars outside the magnitude range are not looked for
    assert len(fw.match_stars(img, stars, wcs, ra, dec, np.full(len(px), 18.0), 10.0)[0]) == 0


# ---------------------------------------------------------------- choosing subs
def frame(k, night, alt=60.0, obj="Heart", pointing=(40.0, 61.0), loose=False, path=None):
    return dict(path=path or f"{obj}/{night}/{k}_{alt}.xisf", filter=k, night=night, alt=alt, pointing=pointing, loose=loose,
                object=obj, exp=60.0, gain="100", egain=0.25)


def test_group_fields_by_target_and_loosely_by_mount():
    fr = [frame("H", "n1"), frame("R", "n1", pointing=(40.1, 61.05)), frame("H", "n1", obj="Veil", pointing=(312.0, 31.0)),
          frame("O", "n1", pointing=(41.5, 61.3), loose=True), frame("G", "n1", obj="", pointing=None)]
    fw.group_fields(fr, lambda f: f["pointing"], lambda f: 1.5 if f["loose"] else 0.25)
    assert [f["field"] for f in fr] == ["Heart", "Heart", "Veil", "Heart", "unknown field"]
    two = [frame("H", "n1"), frame("H", "n1", pointing=(44.0, 61.0))]             # same name, another panel
    fw.group_fields(two, lambda f: f["pointing"], lambda f: 0.25)
    assert [f["field"] for f in two] == ["Heart", "Heart (2)"]


def test_choose_takes_shared_nights_first_and_the_highest_subs():
    fr = ([frame("H", f"2026-01-0{d}", alt) for d in range(1, 7) for alt in (40, 70, 55)]
          + [frame("R", "2026-01-02", alt) for alt in (50, 80)] + [frame("H", "2026-01-09", 20.0)])
    for f in fr:
        f["field"] = "Heart"
    got = fw.choose(fr, per_night=2, nights=3, min_alt=35.0)
    h = [(f["night"], f["alt"]) for f in got if f["filter"] == "H"]
    assert h[:2] == [("2026-01-02", 70), ("2026-01-02", 55)]                       # the night R was shot comes first
    assert len(h) == 6 and all(alt >= 55 for _, alt in h) and len({n for n, _ in h}) == 3
    assert len(fw.choose(fr, 2, 3, 35.0, everything=True)) == len(fr) - 1         # all but the one at 20 degrees


def test_target_of_prefers_target_coordinates():
    assert fw.target_of(dict(OBJCTRA="05 26 09", OBJCTDEC="+42 50 46", RA="77.6", DEC="46.9")) == (pytest.approx((81.5375, 42.8461), abs=1e-3), False)
    assert fw.target_of(dict(RA="77.6", DEC="46.9")) == ((77.6, 46.9), True)
    assert fw.target_of({}) == (None, False)


# ---------------------------------------------------------------- main
def write_sub(path, flt, night_alt=60.0, obj="Heart", extra=""):
    """A tiny XISF light with only the header this tool reads."""
    import struct
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = np.zeros((4, 4), "<f4").tobytes()
    kw = dict(FILTER=flt, IMAGETYP="LIGHT", EXPTIME="60", OBJECT=obj, OBJCTRA="02 33 22", OBJCTDEC="+61 26 36",
              CENTALT=str(night_alt), GAIN="100", EGAIN="0.25")

    def xml(off):
        keys = "".join(f'<FITSKeyword name="{k}" value="\'{v}\'" comment=""/>' for k, v in kw.items())
        return (f'<?xml version="1.0" encoding="UTF-8"?><xisf version="1.0"><Image geometry="4:4:1" sampleFormat="Float32" '
                f'bounds="0:1" colorSpace="Gray" location="attachment:{off:010d}:{len(data)}">{keys}{extra}</Image></xisf>').encode()
    off = 16 + len(xml(0))
    with open(path, "wb") as f:
        f.write(b"XISF0100" + struct.pack("<I", len(xml(off))) + b"\0" * 4 + xml(off) + data)


@pytest.fixture
def target(tmp_path):
    """A target folder with Ha and OIII on two nights and R, G, B on one of them."""
    root = tmp_path / "Heart Nebula"
    for night, filters in (("2026-01-01", ("Ha", "OIII", "Red", "Green", "Blue")), ("2026-01-02", ("Ha", "OIII"))):
        for flt in filters:
            for i, alt in enumerate((50.0, 65.0, 72.0)):
                write_sub(str(root / f"NIGHT_{night}" / "LIGHT" / flt / f"{flt}_{i}.xisf"), flt, alt)
    return str(root)


def fake_measure(m, widths_nm, teff=5200.0):
    def f(path):
        k = fw.linear.canonical(os.path.basename(os.path.dirname(path)))
        night = fw.night_of(path, {})
        s = sub(m, k, night, teff=teff, width=widths_nm.get(k, 1.0), X=1.1, seed=sum(map(ord, os.path.basename(path))))
        return dict(solved=True, wcs=None, shape=None, keys=[int(x) for x in s["keys"]], rate=[float(x) for x in s["rate"]], fwhm_px=3.0)
    return f


def test_main_prints_spcc_values(target, lib, capsys):
    m = model()
    code = fw.main([target, "--filters", "Box", "--qe", "Flat sensor", "--library", lib],
                   measure_fn=fake_measure(m, dict(H=3.5, O=4.5)))
    out = capsys.readouterr().out
    assert code == 0
    assert "H-alpha  wavelength 656.3 nm   bandwidth 3.5 nm" in out
    assert "OIII     wavelength 500.7 nm   bandwidth 4.5 nm" in out and "2 estimates" in out
    assert "--bandwidth H=3.5 O=4.5" in out and "field Heart" in out
    teff = float(re.search(r"star colour: ([\d,]+) K", out).group(1).replace(",", ""))
    assert abs(teff - 5200) < 60
    assert "14 of 21 subs" in out                                   # two of the three per night and filter


def test_main_dry_run_measures_nothing(target, lib, capsys):
    def boom(path):
        raise AssertionError("measured in a dry run")
    assert fw.main([target, "--filters", "Box", "--qe", "Flat sensor", "--library", lib, "-n"], measure_fn=boom) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "H: 2026-01-01 x2, 2026-01-02 x2" in out


def test_main_wrong_qe_changes_the_answer(target, lib, capsys):
    """The QE curve matters when it slopes across the broadband filter."""
    code = fw.main([target, "--filters", "Box", "--qe", "Tilted sensor", "--library", lib, "--temperature", "5200"],
                   measure_fn=fake_measure(model(), dict(H=3.5, O=4.5)))
    out = capsys.readouterr().out
    assert code == 0 and "as given" in out
    # OIII sits at the edge of G and of B, so a wrong QE slope pushes the two estimates apart
    assert "(4.5 to 4.5 nm" not in out and "(4.3 to 4.7 nm in 2 estimates)" in out


def test_main_needs_broadband_on_the_field(tmp_path, lib, capsys):
    for i in range(2):
        write_sub(str(tmp_path / "Veil" / "NIGHT_2026-01-01" / f"Ha_{i}.xisf"), "Ha")
    assert fw.main([str(tmp_path / "Veil"), "--filters", "Box", "--qe", "Flat sensor", "--library", lib], measure_fn=lambda p: None) == 1
    cap = capsys.readouterr()
    assert "only H" in cap.out and "no field has both" in cap.err


def test_main_unknown_filter_names_and_map(tmp_path, lib, capsys):
    root = tmp_path / "Heart"
    write_sub(str(root / "NIGHT_2026-01-01" / "a.xisf"), "Ha 3nm")
    write_sub(str(root / "NIGHT_2026-01-01" / "b.xisf"), "Red")
    args = [str(root), "--filters", "Box", "--qe", "Flat sensor", "--library", lib, "-n"]
    assert fw.main(args) == 1
    assert 'FILTER Ha 3nm left out (use --map "Ha 3nm=H"' in capsys.readouterr().out
    assert fw.main(args + ["--map", "Ha 3nm=H"]) == 0
    assert "H: 2026-01-01 x1" in capsys.readouterr().out


def test_main_l_subs_need_a_curve(tmp_path, lib, capsys):
    root = tmp_path / "Heart"
    write_sub(str(root / "NIGHT_2026-01-01" / "a.xisf"), "Ha")
    write_sub(str(root / "NIGHT_2026-01-01" / "b.xisf"), "Lum")
    args = [str(root), "--filters", "Box", "--qe", "Flat sensor", "--library", lib, "-n"]
    assert fw.main(args) == 1
    assert "1 L subs left out: no curve for the L filter (give --l-filter)" in capsys.readouterr().out
    assert fw.main(args + ["--l-filter", "Box L"]) == 0
    assert "L Box L" in capsys.readouterr().out


def test_main_curve_files_need_no_library(target, tmp_path, capsys):
    f = tmp_path / "mine.txt"
    f.write_text("wavelength,R,G,B\n" + "\n".join(
        f"{w},{95 if 590 <= w <= 700 else 0},{95 if 500 <= w <= 580 else 0},{95 if 400 <= w <= 515 else 0}" for w in range(380, 721)), encoding="utf-8")
    q = tmp_path / "qe.txt"
    q.write_text("300,0.8\n500,0.8\n700,0.8\n1000,0.8\n", encoding="utf-8")
    code = fw.main([target, "--filters", str(f), "--qe", str(q), "--library", str(tmp_path / "nowhere")],
                   measure_fn=fake_measure(model(), dict(H=3.5, O=4.5)))
    out = capsys.readouterr().out
    assert code == 0 and "bandwidth 3.5 nm" in out and "mine.txt" in out


def test_main_bad_arguments(target, lib, tmp_path, capsys):
    base = ["--qe", "Flat sensor", "--library", lib]
    assert fw.main([target] + base) == 2                                             # no --filters
    assert fw.main(["--filters", "Box"] + base) == 2                                 # no subs
    assert fw.main([target, "--filters", "Nobody"] + base) == 2
    assert 'no curve "Nobody R"' in capsys.readouterr().err
    assert fw.main([target, "--filters", "Bo"] + base) == 2
    assert "Sets with that text: Box" in capsys.readouterr().err
    assert fw.main([target, "--filters", "Box", "--qe", "No sensor", "--library", lib]) == 2
    assert fw.main([target, "--filters", "Box", "--map", "Ha=X"] + base) == 2
    assert fw.main([target, "--filters", "Box", "--qe", "Flat sensor", "--library", str(tmp_path / "none")]) == 2
    assert fw.main(["--nonsense"]) == 2


def test_list(lib, capsys):
    assert fw.main(["--list", "--library", lib]) == 0
    out = capsys.readouterr().out
    assert "  Box\n" in out and "  Box L\n" in out and "  Flat sensor\n" in out
    assert fw.main(["--list", "tilted", "--library", lib]) == 0
    out = capsys.readouterr().out
    assert "Tilted sensor" in out and "Flat sensor" not in out and "  Box\n" not in out and "(none)" in out
    assert fw.main(["--list", "sensor flat", "--library", lib]) == 0     # words are matched in any order
    assert "Flat sensor" in capsys.readouterr().out
