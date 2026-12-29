#!/usr/bin/env python3
"""Measure the bandwidth of narrowband filters from your own subs, for SPCC's narrowband mode.

Point it at light subs of one field taken through a narrowband filter (Ha,
OIII, SII) and through a broadband filter (R, G, B or L) with the same camera
and telescope. It prints the bandwidth to type into PixInsight's
SpectrophotometricColorCalibration for each narrowband filter.

How: a star is a continuum source, so the signal it gives through a filter is
proportional to the area under that filter's transmission curve. The script
plate-solves each sub with ASTAP, measures the same catalogue stars through
the narrowband filter and through the broadband filter, and takes the median
flux ratio. The area under the broadband curve is known (PixInsight's filter
library, or your own file), so the ratio gives the area under the narrowband
curve in nm: the width of a filter with 100 % transmission that passes the
same starlight, which is what SPCC's narrowband mode asks for.

  1. Subs are grouped by field, filter and night. A few subs per night are
     measured (the highest ones), not all of them.
  2. Per filter, the clearest sub of each night is found by comparing the same
     stars between subs.
  3. Narrowband and broadband are compared on the same night when both were
     shot under a clear sky that night, otherwise clearest against clearest.
     A same-night estimate is used alone when there is one.
  4. The colour of the stars comes from the broadband filters themselves: a
     blackbody temperature fitted to the flux ratios between them. A field
     where R, G and B disagree by more than 0.05 mag is reported, and counts
     only for a filter that no other field measured.

Examples:
  filterwidth.py "D:/Astro/Heart Nebula" --filters "Astronomik Deep Sky"
  filterwidth.py "D:/Astro/Heart Nebula" "D:/Astro/Veil" --filters Baader --qe "Sony IMX183"
  filterwidth.py "D:/Astro/Heart Nebula" --filters my-filters.txt --l-filter "Astronomik UV-IR Block L-2"
  filterwidth.py --list astronomik
  filterwidth.py "D:/Astro/Heart Nebula" --filters ZWO -n

Options:
  --filters NAME|FILE  your R, G, B filters: a set in PixInsight's library
                       (curves "NAME R", "NAME G", "NAME B"), or a text file
                       with lines wavelength,R,G,B or wavelength,R,G,B,L
                       (nm, transmission 0-1 or 0-100)
  --l-filter NAME      your L filter, by its name in PixInsight's library
  --qe NAME|FILE       camera QE curve: a name in PixInsight's library, or a
                       file with lines wavelength,QE (default: Sony
                       IMX411/455/461/533/571)
  --list [TEXT]        list the filter sets, L filters and QE curves in
                       PixInsight's library, optionally only names with TEXT
  --map NAME=F         treat FILTER keyword NAME as F (one of H O S L R G B);
                       repeatable. Ha, OIII, SII, Lum, Red... are known.
  --per-night N        subs measured per field, filter and night (default 2)
  --nights N           nights used per field and filter (default 4)
  --all                measure every sub
  --min-alt DEG        ignore subs below this altitude (default 35)
  --temperature K      star colour temperature, instead of fitting it
  --astap DIR          ASTAP folder (astap_cli and the H18 or H17 database)
  --pixinsight EXE     PixInsight program, to find its library folder
  --library DIR        PixInsight's library folder itself
  -j N                 parallel workers (default 4)
  -v                   one line per measured sub and per pair of subs
  -n                   show which subs would be measured, and stop

Raw or calibrated subs both work; integrated masters do not (their scale is
normalized). Mono cameras only.

The value is the area under the filter curve, so a filter with a 4.0 nm
passband and 90 % peak transmission measures as 3.6 nm. SPCC's white balance
changes little with the bandwidth entered; the README says what the widths
do change.

Exit code: 0 with at least one bandwidth, 1 with none, 2 for bad arguments.

Requirements: Python 3.9+, numpy, scipy (+ lz4/zstandard for compressed XISF),
ASTAP (astap_cli plus the H18 or H17 star database), and PixInsight's library
folder for the filter and QE curves unless both are given as files.
"""
import argparse, hashlib, json, math, os, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
for _d in ("subselect", "subdepth", "wbpp", "linear"):
    sys.path.insert(0, os.path.join(HERE, "..", _d))
from subselect import read_header, read_image, find_stars, shape_stats, night_of, pixel_scale, fix_argv, expand, find_files  # noqa: E402
import subdepth                                                                                                              # noqa: E402
import linear                                                                                                                # noqa: E402
from wbpp import find_pixinsight                                                                                             # noqa: E402

np.seterr(all="ignore")

VERSION = "2"
CACHE = os.environ.get("FILTERWIDTH_CACHE") or (
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "filterwidth") if os.name == "nt"
    else os.path.expanduser("~/.cache/filterwidth"))
LINES = dict(H=656.3, O=500.7, S=671.6)     # nm
NAMES = dict(H="H-alpha", O="OIII", S="SII")
NARROW, BROAD = "HOS", "LRGB"
MAG_RANGE = (9.0, 16.0)     # catalogue stars looked for
T_DEFAULT = 5750.0          # K, when the broadband filters can't give the star colour
CLEAR = 0.97                # a sub within 3 % of its filter's best counts as clear sky
BLOCK, COMPLETE, MIN_STARS = 100, 0.8, 40
COVER = 0.9                 # a sub must find this much of the stars its filter's best sub finds
COLOUR_TOL = 0.05           # mag: broadband filters that disagree by more than this don't fit one star colour
GRID = np.arange(340.0, 800.25, 0.25)
_trapz = getattr(np, "trapezoid", None) or np.trapz


# ---------------------------------------------------------------- curves and the model
def pairs(data):
    """'w,v,w,v,...' -> array of (wavelength, value) rows, value scaled to 0..1."""
    v = np.array([float(x) for x in str(data).replace(";", ",").split(",") if x.strip()]).reshape(-1, 2)
    v = v[np.argsort(v[:, 0])]
    if v[:, 1].max() > 1.5:
        v[:, 1] /= 100.0
    return v


def read_curve_file(path):
    """{column: rows} from a text file: wavelength,R,G,B[,L] or wavelength,QE. # starts a comment."""
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            p = [x for x in re.split(r"[,;\s]+", line.split("#")[0].strip()) if x]
            try:
                rows.append([float(x) for x in p])
            except ValueError:
                continue                    # header, comment or blank line
    n = Counter(len(r) for r in rows).most_common(1)[0][0] if rows else 0
    cols = {2: ["Q"], 4: list("RGB"), 5: list("RGBL")}.get(n)
    rows = np.array([r for r in rows if len(r) == n])
    if cols is None or len(rows) < 4:
        raise ValueError(f"{path}: expected lines wavelength,R,G,B or wavelength,R,G,B,L or wavelength,QE")
    out = {}
    for i, k in enumerate(cols):
        v = rows[:, [0, i + 1]].copy()
        v = v[np.argsort(v[:, 0])]
        if v[:, 1].max() > 1.5:
            v[:, 1] /= 100.0
        out[k] = v
    return out


def extinction(w, X):
    """Atmospheric transmission at airmass X: Rayleigh, aerosol and ozone for a clear, dry site."""
    k = 0.0085 * (w / 1000.0) ** -4.05 + 0.03 * (w / 550.0) ** -1.3 + 0.03 * np.exp(-((w - 590.0) / 45.0) ** 2)
    return 10 ** (-0.4 * k * X)


def photons(w, teff):
    """Photon flux density of a blackbody, arbitrary scale."""
    return w ** -4.0 / np.expm1(1.4388e7 / (w * teff))


class Model:
    """Expected star signal through each broadband filter, and per nm at each line."""

    def __init__(self, curves, qe):
        self.t = {k: np.interp(GRID, v[:, 0], v[:, 1], left=0.0, right=0.0) for k, v in curves.items()}
        self.qe = np.interp(GRID, qe[:, 0], qe[:, 1], left=0.0, right=0.0)

    def broad(self, k, teff, X):
        return float(_trapz(photons(GRID, teff) * self.t[k] * self.qe * extinction(GRID, X), GRID))

    def line(self, nb, teff, X):
        w = np.array([LINES[nb]])
        return float(photons(w, teff)[0] * np.interp(w, GRID, self.qe)[0] * extinction(w, X)[0])

    def passes(self, k, nb):
        """Does broadband filter k pass the line of narrowband filter nb?"""
        return float(np.interp(LINES[nb], GRID, self.t[k])) >= 0.1 * self.t[k].max()

    def k_ext(self, k, nb=None, teff=T_DEFAULT):
        """Extinction in mag per airmass for a filter (broadband k, or the line of nb)."""
        if nb:
            return -2.5 * math.log10(self.line(nb, teff, 1.0) / self.line(nb, teff, 0.0))
        return -2.5 * math.log10(self.broad(k, teff, 1.0) / self.broad(k, teff, 0.0))


# ---------------------------------------------------------------- one sub
def star_key(ra, dec):
    """One integer per catalogue star, from its position (0.01 arcsec)."""
    return np.round(np.asarray(ra) * 3.6e5).astype(np.int64) * 10 ** 8 + np.round((np.asarray(dec) + 90.0) * 3.6e5).astype(np.int64)


def key_radec(key):
    key = np.asarray(key, np.int64)
    return (key // 10 ** 8) / 3.6e5, (key % 10 ** 8) / 3.6e5 - 90.0


def match_stars(img, stars, w, ra, dec, mag, exp):
    """Detected stars matched to catalogue stars: (keys, rates in ADU/s, fwhm px)."""
    h, wd = img.shape
    none = np.zeros(0, np.int64), np.zeros(0)
    fw = shape_stats(stars)["fwhm"] if len(stars) else np.nan
    fw = float(fw) if np.isfinite(fw) else 3.0
    sel = (mag >= MAG_RANGE[0]) & (mag <= MAG_RANGE[1])
    if sel.sum() < 10 or len(stars) < 10:
        return none + (fw,)
    x, y, front = subdepth.world_to_pixel(w, ra[sel], dec[sel])
    m = front & (x > 0) & (x < wd - 1) & (y > 0) & (y < h - 1)
    x, y, key = x[m], y[m], star_key(ra[sel][m], dec[sel][m])
    if len(x) < 10:
        return none + (fw,)

    def nearest(px, py, tol):
        dist, idx = cKDTree(np.c_[px, py]).query(stars[:, :2], distance_upper_bound=tol)
        ok = np.isfinite(dist)
        uniq, cnt = np.unique(idx[ok], return_counts=True)       # a catalogue star claimed twice is a close pair
        return ok & ~np.isin(idx, uniq[cnt > 1]), idx
    ok, idx = nearest(x, y, max(2.0, fw))
    # a detection with a second catalogue star inside the aperture is a blend
    r_ap = max(4.0, 2.0 * fw)
    ok &= cKDTree(np.c_[x, y]).query_ball_point(stars[:, :2], r_ap + 2.0, return_length=True) <= 1
    if ok.sum() == 0:
        return none + (fw,)
    flux = subdepth.photometry(img, stars[ok, :2], r_ap)
    good = np.isfinite(flux) & (flux > 0)
    keys, rate = key[idx[ok]][good], flux[good] / exp
    order = np.argsort(keys)
    return keys[order], rate[order], fw


def measure(path, astap_dir, tmpdir):
    """Star rates of one sub, cached by path, size and time."""
    st = os.stat(path)
    tag = hashlib.sha1(f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime}|{VERSION}".encode()).hexdigest()[:20]
    cpath = os.path.join(CACHE, tag + ".json")
    try:
        with open(cpath, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    img, hdr = read_image(path)
    exp = float(hdr.get("EXPTIME", 0) or hdr.get("EXPOSURE", 0) or 0) or 1.0
    stars, _ = find_stars(img)
    exe, db = subdepth.astap_exe(astap_dir), subdepth.find_database(astap_dir)
    w = subdepth.solve(img, hdr, pixel_scale(hdr, None), exe, tmpdir, tag) if exe and db else None
    m = dict(solved=bool(w), wcs=w, shape=list(img.shape), keys=[], rate=[], fwhm_px=None)
    if w:
        h, wd = img.shape
        radius = np.hypot(h, wd) * subdepth.wcs_scale(w) / 3600 / 2 + 0.1
        ra, dec, mag = subdepth.catalog(astap_dir, db, w["CRVAL1"], w["CRVAL2"], radius)
        keys, rate, fw = match_stars(img, stars, w, ra, dec, mag, exp)
        m.update(keys=[int(k) for k in keys], rate=[float(r) for r in rate], fwhm_px=fw)
    if not w:
        return m                                # not cached: the next run tries the solve again
    os.makedirs(CACHE, exist_ok=True)
    tmp = f"{cpath}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f)
    os.replace(tmp, cpath)
    return m


def _measure_safe(args):
    try:
        return args[0], measure(*args), None
    except Exception as e:                      # one bad file shouldn't stop the run
        return args[0], None, f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------- comparing subs
def in_frame(sub, keys, margin=40):
    """Which of these catalogue stars fall inside the sub's frame."""
    if not sub.get("wcs"):
        return np.ones(len(keys), bool)
    ra, dec = key_radec(keys)
    x, y, front = subdepth.world_to_pixel(sub["wcs"], ra, dec)
    h, w = sub["shape"]
    return front & (x > margin) & (x < w - margin) & (y > margin) & (y < h - margin)


def complete_part(a, b):
    """Stars of a, brightest first, down to where b stops finding them: the keys measured in both.

    Stars are taken in blocks of BLOCK by a's flux. The longest run of blocks
    in which b has at least COMPLETE of the stars is kept: it leaves out the
    bright end where b saturates and the faint end where b only finds the
    stars that happen to be bright in its filter."""
    inside = in_frame(b, a["keys"])
    keys, rate = a["keys"][inside], a["rate"][inside]
    order = np.argsort(-rate)
    keys = keys[order]
    found = np.isin(keys, b["keys"])
    nb = len(keys) // BLOCK
    if nb == 0:
        return keys[found] if len(keys) and found.mean() >= COMPLETE else keys[:0]
    ok = found[:nb * BLOCK].reshape(nb, BLOCK).mean(axis=1) >= COMPLETE
    best, start, run = (0, 0), 0, 0
    for i, v in enumerate(list(ok) + [False]):
        if v:
            run += 1
        else:
            if run > best[1] - best[0]:
                best = (start, start + run)
            start, run = i + 1, 0
    part = slice(best[0] * BLOCK, best[1] * BLOCK)
    return keys[part][found[part]]


def coverage(s, ref):
    """Fraction of ref's stars that s also has, for ref's stars of middle brightness inside s's frame.

    Two subs through one filter under a clear sky find the same stars. A sub
    that misses many of them, at every brightness, has cloud over part of the
    frame or is trailed."""
    inside = in_frame(s, ref["keys"])
    keys, rate = ref["keys"][inside], ref["rate"][inside]
    mid = keys[np.argsort(-rate)][len(keys) // 10:max(len(keys) // 10 + 1, 6 * len(keys) // 10)]
    return float(np.isin(mid, s["keys"]).mean()) if len(mid) >= MIN_STARS else 0.0


def star_ratio(a, b):
    """(median of rate_a / rate_b over the same stars, standard error as a fraction, star count), or None."""
    use = np.intersect1d(complete_part(a, b), complete_part(b, a))
    if len(use) < MIN_STARS:
        return None
    ra = a["rate"][np.searchsorted(a["keys"], use)]
    rb = b["rate"][np.searchsorted(b["keys"], use)]
    lr = np.log(ra / rb)
    med = np.median(lr)
    mad = 1.4826 * np.median(np.abs(lr - med))
    return float(np.exp(med)), float(1.2533 * mad / math.sqrt(len(use))), len(use)


def rank_subs(subs, k_ext):
    """Give every sub of one filter 'clear': its throughput relative to the best, corrected to the zenith."""
    ref = max(subs, key=lambda s: len(s["keys"]))
    for s in subs:
        r = (1.0, 0.0, len(s["keys"])) if s is ref else star_ratio(s, ref) if coverage(s, ref) >= COVER else None
        s["clear"] = r[0] * 10 ** (0.4 * k_ext * (s["X"] - ref["X"])) if r else None
    top = max((s["clear"] for s in subs if s["clear"]), default=None)
    for s in subs:
        s["clear"] = s["clear"] / top if s["clear"] and top else None
    return [s for s in subs if s["clear"]], [s for s in subs if not s["clear"]]


def sub_pairs(sa, sb):
    """Pairs of subs to compare for two filters: the same night where both were clear, else best against best."""
    out = []
    for night in sorted({s["night"] for s in sa} & {s["night"] for s in sb}):
        a = max((s for s in sa if s["night"] == night), key=lambda s: s["clear"])
        b = max((s for s in sb if s["night"] == night), key=lambda s: s["clear"])
        if a["clear"] >= CLEAR and b["clear"] >= CLEAR:
            out.append((a, b, True))
    if not out and sa and sb:
        out.append((max(sa, key=lambda s: s["clear"]), max(sb, key=lambda s: s["clear"]), False))
    return out


def analyse(subs, model, teff=None, log=None):
    """Bandwidth estimates for one field.

    subs: dicts with filter, night, X (airmass), keys (sorted int64), rate, and optionally wcs and shape.
    Returns (estimates, teff, fitted, rms): estimates are dicts with nb, ref, width, stars, same, pairs."""
    say = log or (lambda *_: None)
    by = defaultdict(list)
    for s in subs:
        by[s["filter"]].append(s)
    for k in list(by):
        if k in BROAD and k not in model.t:
            del by[k]
            continue
        by[k], lost = rank_subs(by[k], model.k_ext(k, nb=k if k in NARROW else None))
        for s in lost:
            say(f"    {k} {s['night']} left out, it misses stars the other {k} subs have (cloud or trailing)  {os.path.basename(s.get('path', ''))}")
        for s in sorted(by[k], key=lambda s: (s["night"], s.get("path", ""))):
            say(f"    {k} {s['night']} airmass {s['X']:.2f} stars {len(s['keys']):5d} clear {s['clear']:.3f}  {os.path.basename(s.get('path', ''))}")

    def observed(a, b):
        """[(ratio a/b, X_a, X_b, stars, same night)] for filters a and b."""
        out = []
        for x, y, same in sub_pairs(by.get(a, []), by.get(b, [])):
            r = star_ratio(x, y)
            if r:
                out.append((r[0], x["X"], y["X"], r[2], same))
                say(f"    {a}/{b} {x['night']} vs {y['night']}: ratio {r[0]:.5g} +-{100 * r[1]:.1f}% on {r[2]} stars")
        return out

    # star colour from the broadband filters
    broad = [k for k in "BGRL" if by.get(k)]
    colours = []
    for i, a in enumerate(broad):
        for b in broad[i + 1:]:
            obs = observed(a, b)
            if obs:
                j = int(np.argsort([o[0] for o in obs])[len(obs) // 2])
                colours.append((a, b) + obs[j][:3])

    def misfit(t):
        return [2.5 * math.log10(r / (model.broad(a, t, xa) / model.broad(b, t, xb))) for a, b, r, xa, xb in colours]
    fitted = teff is None and len(colours) >= 1
    if fitted:
        teff = float(minimize_scalar(lambda t: sum(d * d for d in misfit(t)), bounds=(3000, 15000), method="bounded").x)
    elif teff is None:
        teff = T_DEFAULT
    rms = math.sqrt(sum(d * d for d in misfit(teff)) / len(colours)) if colours else None

    out = []
    for nb in NARROW:
        if not by.get(nb):
            continue
        for ref in BROAD:
            if not by.get(ref) or not model.passes(ref, nb):
                continue
            obs = observed(nb, ref)
            if not obs:
                continue
            w = [r * model.broad(ref, teff, xb) / model.line(nb, teff, xa) for r, xa, xb, _, _ in obs]
            out.append(dict(nb=nb, ref=ref, width=float(np.median(w)), ratio=float(np.median([o[0] for o in obs])),
                            stars=int(np.median([o[3] for o in obs])), same=obs[0][4], pairs=len(obs)))
    return out, teff, fitted, rms


def combine(fields):
    """Final width per narrowband filter from every field's estimates.

    fields: [(estimates, doubt)], doubt true when the field's broadband filters
    don't fit one star colour. Sets e["use"] on every estimate and returns
    {nb: (width, [widths used], doubted)}.

    Within a field, estimates from one night are used alone when there are
    any: the sky that night was the same for both filters. A field in doubt
    counts only for a filter that no other field measured."""
    got = defaultdict(list)
    for est, doubt in fields:
        for nb in NARROW:
            mine = [e for e in est if e["nb"] == nb and 0.5 <= e["width"] <= 40]
            same = [e for e in mine if e["same"]]
            for e in est:
                if e["nb"] == nb:
                    e["use"] = e in (same or mine)
            got[nb] += [(e["width"], doubt) for e in (same or mine)]
    out = {}
    for nb, w in got.items():
        sure = [x for x, doubt in w if not doubt]
        if w:
            out[nb] = (float(np.median(sure or [x for x, _ in w])), sure or [x for x, _ in w], not sure)
    return out


# ---------------------------------------------------------------- choosing subs
def canonical(name, extra):
    n = str(name or "").strip().strip("'").strip()
    return extra.get(n.upper().replace(" ", "")) or linear.canonical(n)


def separation(a, b):
    """Angle in degrees between two (ra, dec) in degrees."""
    r1, d1, r2, d2 = (math.radians(v) for v in (*a, *b))
    c = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def group_fields(frames, where, tol):
    """Give each frame 'field': frames whose where(f) = (ra, dec) lie within tol(f) degrees share one.

    A frame with no position keeps the field it has, else gets its OBJECT name."""
    fields = []                               # (centre, name)
    for f in frames:
        p = where(f)
        if p is None:
            f["field"] = f.get("field") or f["object"] or "unknown field"
            continue
        for centre, name in fields:
            if separation(p, centre) < tol(f):
                f["field"] = name
                break
        else:
            name = f["object"] or f"RA {p[0] / 15:.2f} h, Dec {p[1]:+.1f}"
            if name in [n for _, n in fields]:
                name += f" ({sum(n.startswith(name) for _, n in fields) + 1})"
            fields.append((p, name))
            f["field"] = name
    return frames


def target_of(h):
    """((ra, dec) in degrees, is it only the mount's reading) from a header, or (None, False).

    OBJCTRA/OBJCTDEC are the target's coordinates and the same for every sub
    of a target. RA/DEC are what the mount reported, which can be off by a
    degree or more, so they group loosely; the plate solve settles it later."""
    try:
        return (subdepth._hms(h["OBJCTRA"], True), subdepth._hms(h["OBJCTDEC"], False)), False
    except (KeyError, ValueError, IndexError):
        pass
    try:
        return (float(h["RA"]), float(h["DEC"])), True
    except (KeyError, ValueError):
        return None, False


def choose(frames, per_night, nights, min_alt, everything=False):
    """The frames to measure: per field and filter a few nights, per night the highest subs."""
    high = [f for f in frames if f["alt"] is None or f["alt"] >= min_alt]
    if everything:
        return high
    groups = defaultdict(list)
    for f in high:
        groups[(f["field"], f["filter"], f["night"])].append(f)
    on = defaultdict(set)                     # (field, night) -> filters shot
    for field, k, night in groups:
        on[(field, night)].add(k)
    out = []
    for field, k in sorted({g[:2] for g in groups}):
        mine = [g[2] for g in groups if g[:2] == (field, k)]
        other = NARROW if k in BROAD else BROAD

        def worth(night):                     # nights that also have the other kind of filter come first
            return (len(on[(field, night)] & set(other)), night or "")
        for night in sorted(mine, key=worth, reverse=True)[:nights]:
            g = sorted(groups[(field, k, night)], key=lambda f: -(f["alt"] if f["alt"] is not None else 0))
            out += g[:per_night]
    return out


def read_frames(files, extra):
    """Header facts of the light frames, and the FILTER names that are not understood."""
    frames, unknown, skipped = [], Counter(), Counter()
    for p in files:
        try:
            h = read_header(p)
        except Exception as e:
            print(f"  skipping {p}: {e}", file=sys.stderr)
            continue
        typ = h.get("IMAGETYP", "LIGHT").upper()
        if "LIGHT" not in typ or "MASTER" in typ:
            continue
        if h.get("BAYERPAT", "").strip():
            skipped["one-shot colour"] += 1
            continue
        k = canonical(h.get("FILTER"), extra)
        if k is None:
            unknown[str(h.get("FILTER", "")).strip() or "(none)"] += 1
            continue
        where, loose = target_of(h)
        alt = h.get("CENTALT", h.get("OBJCTALT"))
        try:
            alt = float(alt) if alt not in (None, "") else None
        except ValueError:
            alt = None
        frames.append(dict(path=p, filter=k, night=night_of(p, h) or "", alt=alt, pointing=where, loose=loose,
                           object=str(h.get("OBJECT", "")).strip().strip("'").strip(),
                           exp=float(h.get("EXPTIME", 0) or h.get("EXPOSURE", 0) or 0),
                           gain=str(h.get("GAIN", "")).strip(), egain=float(h.get("EGAIN", 0) or 0)))
    return frames, unknown, skipped


# ---------------------------------------------------------------- main
def load_curves(a):
    """(broadband curves {R,G,B,L}, qe rows, names for the report). Raises ValueError."""
    lib = {}
    need_lib = not (a.filters and os.path.isfile(a.filters)) or bool(a.l_filter) or not os.path.isfile(a.qe)
    if need_lib:
        d = a.library or linear.library(find_pixinsight(a.pixinsight) or "")
        if not d or not os.path.isfile(os.path.join(d, "filters.xspd")):
            raise ValueError("PixInsight's library folder (filters.xspd) not found: give --library or --pixinsight, "
                             "or give --filters and --qe as files")
        lib = linear.library_curves(os.path.join(d, "filters.xspd"))
    curves, names = {}, {}
    if os.path.isfile(a.filters):
        got = read_curve_file(a.filters)
        if "R" not in got:
            raise ValueError(f"{a.filters}: expected lines wavelength,R,G,B or wavelength,R,G,B,L")
        curves.update(got)
        names.update({k: os.path.basename(a.filters) for k in got})
    else:
        for k in "RGB":
            n = f"{a.filters} {k}"
            if n not in lib:
                near = sorted({x[:-2] for x in lib if x.endswith((" R", " G", " B")) and a.filters.lower() in x.lower()})
                raise ValueError(f'no curve "{n}" in PixInsight\'s library, and no such file'
                                 + (f'. Sets with that text: {", ".join(near[:8])}' if near else ". See --list"))
            curves[k], names[k] = pairs(lib[n]), n
    if a.l_filter:
        if a.l_filter not in lib:
            raise ValueError(f'no curve "{a.l_filter}" in PixInsight\'s library. See --list')
        curves["L"], names["L"] = pairs(lib[a.l_filter]), a.l_filter
    if os.path.isfile(a.qe):
        got = read_curve_file(a.qe)
        if "Q" not in got:
            raise ValueError(f"{a.qe}: expected lines wavelength,QE")
        qe = got["Q"]
    elif a.qe in lib:
        qe = pairs(lib[a.qe])
    else:
        raise ValueError(f'no QE curve "{a.qe}" in PixInsight\'s library, and no such file. See --list')
    names["Q"] = os.path.basename(a.qe) if os.path.isfile(a.qe) else a.qe
    return curves, qe, names


def list_library(a):
    d = a.library or linear.library(find_pixinsight(a.pixinsight) or "")
    if not d or not os.path.isfile(os.path.join(d, "filters.xspd")):
        print("PixInsight's library folder (filters.xspd) not found: give --library or --pixinsight", file=sys.stderr)
        return 2
    with open(os.path.join(d, "filters.xspd"), encoding="utf-8", errors="replace") as f:
        text = f.read()
    by = defaultdict(list)
    for tag in re.findall(r"<Filter\b[^>]*>", text):
        n, c = re.search(r'\bname="([^"]*)"', tag), re.search(r'\bchannel="([^"]*)"', tag)
        if n:
            by[c.group(1) if c else ""].append(n.group(1))
    want = re.findall(r"[a-z]+|\d+", (a.list or "").lower())      # "imx571" finds "Sony IMX411/455/461/533/571"
    sets = sorted({n[:-2] for n in by["R"]} & {n[:-2] for n in by["G"]} & {n[:-2] for n in by["B"]})
    for title, names in (("R, G, B filter sets (--filters)", sets), ("L filters (--l-filter)", sorted(by["L"])),
                         ("QE curves (--qe)", sorted(by["Q"]))):
        print(title + ":")
        for n in names:
            if all(part in n.lower() for part in want):
                print("  " + n)
        if not any(all(part in n.lower() for part in want) for n in names):
            print("  (none)")
    return 0


def main(argv=None, measure_fn=None):
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help="light subs or folders (searched recursively)")
    ap.add_argument("--filters", help="R, G, B filter set in PixInsight's library, or a file wavelength,R,G,B[,L]")
    ap.add_argument("--l-filter", help="L filter, by its name in PixInsight's library")
    ap.add_argument("--qe", default=linear.QE, help="camera QE curve: library name or file (default %(default)s)")
    ap.add_argument("--list", nargs="?", const="", metavar="TEXT", help="list the curves in PixInsight's library")
    ap.add_argument("--map", action="append", default=[], metavar="NAME=F", help="treat FILTER keyword NAME as F (H O S L R G B)")
    ap.add_argument("--per-night", type=int, default=2, help="subs per field, filter and night (default %(default)s)")
    ap.add_argument("--nights", type=int, default=4, help="nights per field and filter (default %(default)s)")
    ap.add_argument("--all", action="store_true", help="measure every sub")
    ap.add_argument("--min-alt", type=float, default=35.0, help="ignore subs below this altitude (default %(default)s)")
    ap.add_argument("--temperature", type=float, metavar="K", help="star colour temperature, instead of fitting it")
    ap.add_argument("--astap", help="ASTAP folder (astap_cli and the H18/H17 star database)")
    ap.add_argument("--pixinsight", help="PixInsight program, to find its library folder")
    ap.add_argument("--library", help="PixInsight's library folder")
    ap.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1), help="parallel workers (default %(default)s)")
    ap.add_argument("-v", "--verbose", action="store_true", help="one line per measured sub and per pair")
    ap.add_argument("-n", "--dry-run", action="store_true", help="show which subs would be measured, and stop")
    try:
        a = ap.parse_args(fix_argv(sys.argv[1:] if argv is None else list(argv)))
    except SystemExit as e:
        return 2 if e.code else 0
    if a.list is not None:
        return list_library(a)
    extra = {}
    for item in a.map:
        name, eq, k = item.rpartition("=")
        if not eq or k.strip().upper() not in NARROW + BROAD:
            print(f"--map takes NAME=F with F one of H O S L R G B, not {item}", file=sys.stderr)
            return 2
        extra[name.strip().upper().replace(" ", "")] = k.strip().upper()
    if not a.paths or not a.filters or a.per_night < 1 or a.nights < 1:
        print("give the subs or folders and --filters (your R, G, B filter set; see --list)", file=sys.stderr)
        return 2
    try:
        curves, qe, names = load_curves(a)
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    model = Model(curves, qe)

    frames, unknown, skipped = read_frames(find_files(expand(a.paths), set()), extra)
    for name, n in unknown.items():
        print(f"  {n} subs with FILTER {name} left out (use --map \"{name}=H\" if it is one of H O S L R G B)")
    for why, n in skipped.items():
        print(f"  {n} {why} subs left out: mono cameras only")
    no_curve = Counter(f["filter"] for f in frames if f["filter"] in BROAD and f["filter"] not in curves)
    for k, n in no_curve.items():
        print(f"  {n} {k} subs left out: no curve for the {k} filter" + (" (give --l-filter)" if k == "L" else ""))
    frames = group_fields([f for f in frames if f["filter"] not in no_curve],
                          lambda f: f["pointing"], lambda f: 1.5 if f["loose"] else 0.25)
    if not frames:
        print("no light subs with a filter of H O S L R G B found", file=sys.stderr)
        return 1
    # a field is of use only with a narrowband and a broadband filter
    kinds = defaultdict(set)
    for f in frames:
        kinds[f["field"]].add(f["filter"])
    usable = [fd for fd, ks in kinds.items() if ks & set(NARROW) and ks & set(BROAD)]
    for fd, ks in sorted(kinds.items()):
        if fd not in usable:
            print(f"  field {fd}: only {' '.join(sorted(ks))}, so nothing to compare. "
                  f"It needs a narrowband and a broadband filter on the same field.")
    chosen = choose([f for f in frames if f["field"] in usable], a.per_night, a.nights, a.min_alt, a.all)
    if not chosen:
        print("no field has both narrowband and broadband subs: shoot a few R (for Ha, SII), G or B (for OIII) or L subs "
              "on a narrowband target", file=sys.stderr)
        return 1
    print(f"filters: {', '.join(f'{k} {names[k]}' for k in 'LRGB' if k in names)}; QE {names['Q']}")
    print(f"{len(chosen)} of {len(frames)} subs to measure:")
    for fd in usable:
        c = Counter((f["filter"], f["night"]) for f in chosen if f["field"] == fd)
        per = defaultdict(list)
        for (k, night), n in sorted(c.items()):
            per[k].append(f"{night or '?'} x{n}")
        print(f"  field {fd}")
        for k in "HOSLRGB":
            if per[k]:
                print(f"    {k}: " + ", ".join(per[k]))
    if a.dry_run:
        print("dry run: nothing measured")
        return 0

    if measure_fn is None:
        astap_dir = a.astap or subdepth.default_astap_dir()
        if not astap_dir or not subdepth.find_database(astap_dir) or not subdepth.astap_exe(astap_dir):
            print("ASTAP with the H18 or H17 star database not found; give its folder with --astap", file=sys.stderr)
            return 2
        tmpdir = subdepth.solve_dir(subdepth.astap_exe(astap_dir))
        jobs = [(f["path"], astap_dir, tmpdir) for f in chosen]
        ex = ProcessPoolExecutor(max(1, min(a.jobs, 61))) if a.jobs > 1 else None
        try:
            measured = list(ex.map(_measure_safe, jobs) if ex else map(_measure_safe, jobs))
        finally:
            if ex:
                ex.shutdown()
    else:
        measured = [(f["path"], measure_fn(f["path"]), None) for f in chosen]

    by_path = {f["path"]: f for f in chosen}
    subs, unsolved = [], 0
    for path, m, err in measured:
        if err:
            print(f"  {path}: {err}", file=sys.stderr)
            continue
        if not m["solved"] or len(m["keys"]) < MIN_STARS:
            unsolved += 1
            continue
        f = dict(by_path[path])
        keys = np.array(m["keys"], np.int64)
        order = np.argsort(keys)
        f.update(keys=keys[order], rate=np.array(m["rate"], float)[order], wcs=m.get("wcs"), shape=m.get("shape"),
                 X=1.0 / math.sin(math.radians(max(f["alt"], 10.0))) if f["alt"] is not None else 1.2)
        subs.append(f)
    if unsolved:
        print(f"  {unsolved} subs not plate-solved or with too few stars, left out")
    # now the plate solves say which subs really share a field: within a quarter of a frame
    group_fields(subs, lambda f: (f["wcs"]["CRVAL1"], f["wcs"]["CRVAL2"]) if f.get("wcs") else None,
                 lambda f: f["shape"][0] * subdepth.wcs_scale(f["wcs"]) / 3600 / 4)
    usable = sorted({f["field"] for f in subs})
    if any(f["alt"] is None for f in subs):
        print("  no altitude in some headers (CENTALT): airmass 1.2 assumed for those subs")

    fields = []
    for fd in usable:
        mine = [s for s in subs if s["field"] == fd]
        # the same stars are compared in ADU, so the gain must be the same; with EGAIN in every header, electrons are used
        if all(s["egain"] for s in mine):
            for s in mine:
                s["rate"] = s["rate"] * s["egain"]
        elif len({s["gain"] for s in mine}) > 1:
            print(f"  field {fd}: subs have different GAIN settings and no EGAIN keyword, so their fluxes can't be compared; left out")
            continue
        print(f"\nfield {fd}")
        est, teff, fitted, rms = analyse(mine, model, a.temperature, print if a.verbose else None)
        checked = fitted and rms is not None and len({s["filter"] for s in mine} & set(BROAD) & set(model.t)) > 2
        doubt = bool(checked and rms > COLOUR_TOL)
        if fitted:
            print(f"  star colour: {teff:,.0f} K blackbody, from the broadband filters" + (f" (they agree to {rms:.2f} mag)" if checked else ""))
        else:
            print(f"  star colour: {teff:,.0f} K blackbody, " + ("as given" if a.temperature else "assumed: one broadband filter can't give it"))
        if doubt:
            print(f"  the broadband filters disagree by more than {COLOUR_TOL} mag: a broadband sub was taken through cloud,\n"
                  "  or --filters or --qe is not what was used. This field counts only where no other field has an answer.")
        if not est:
            print("  no narrowband filter could be compared: no broadband filter here passes its line, "
                  "or too few stars in common")
            continue
        fields.append((est, doubt))
        combine(fields)
        print("  filter   against  nights       stars   flux ratio   width")
        for e in est:
            when = f"same ({e['pairs']})" if e["same"] else "different"
            note = "" if e["use"] else "   not used: " + ("not a narrowband width" if not 0.5 <= e["width"] <= 40 else "a same-night estimate exists")
            print(f"  {NAMES[e['nb']]:8s} {e['ref']:7s}  {when:11s} {e['stars']:6d}   1/{1 / e['ratio']:<8.1f}   {e['width']:.2f} nm{note}")
            if not 0.5 <= e["width"] <= 40:
                print(f"    {e['width']:.2f} nm is not a narrowband filter: check --filters, --qe and the FILTER keywords")
    final = combine(fields)
    if not final:
        print("\nno bandwidth could be measured", file=sys.stderr)
        return 1
    print("\nBandwidths for SPCC (narrowband filters working mode):")
    for nb in NARROW:
        if nb in final:
            width, w, doubted = final[nb]
            spread = f"   ({min(w):.1f} to {max(w):.1f} nm in {len(w)} estimates)" if len(w) > 1 else "   (one estimate)"
            print(f"  {NAMES[nb]:8s} wavelength {LINES[nb]:.1f} nm   bandwidth {width:.1f} nm{spread}" + ("   in doubt, see above" if doubted else ""))
    print("  with linear.py: --bandwidth " + " ".join(f"{nb}={final[nb][0]:.1f}" for nb in NARROW if nb in final))
    return 0


if __name__ == "__main__":
    sys.exit(main())
