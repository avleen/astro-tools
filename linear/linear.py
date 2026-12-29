#!/usr/bin/env python3
"""
linear.py - run the fixed linear steps on WBPP's master lights, headless in PixInsight.

These steps are the same for every target, so nobody has to click through them:

  1. BlurXTerminator, correct only, on every master.
  2. Narrowband (H, O, S masters): ChannelCombination into SHO (or HOO when
     there is no S master), SPCC in narrowband mode, then StarXTerminator
     to make the starless image.
  3. Broadband (R, G, B masters): ChannelCombination into RGB, SPCC with the
     filter and sensor curves, then StarXTerminator to extract the stars.
  4. A stretched, downsampled JPEG of every output, for a look without
     opening PixInsight. The XISF files stay linear.

Give it WBPP's output folder; it takes the autocrop master of each filter from
<folder>/master (the same crop on every master, so they combine). It reads the
filter from each master's FILTER keyword, and stops if two masters have the
same filter: stack with wbpp.py --merge-exposures, or name the files.

Output, in --out (default <folder>/linear), each name with --name in front:

  H.xisf O.xisf S.xisf R.xisf G.xisf B.xisf    corrected masters
  SHO.xisf (or HOO.xisf)  SHO_starless.xisf    narrowband colour
  RGB.xisf  RGB_stars.xisf                     broadband colour, stars only
  SHO_spcc.txt  RGB_spcc.txt                   SPCC's report, with its white balance factors
  preview/*.jpg   linear.log   linear-run.json

PixInsight writes into <out>/_tmp; a file is moved into place only when its
step succeeded. A second run with the same masters and settings does nothing.

SPCC needs the Gaia DR3/SP database, which PixInsight configures per instance
slot: close PixInsight first, so this run gets slot 1 (--allow-running skips
the check). Needs the BlurXTerminator and StarXTerminator modules.

SPCC settings:
  --bandwidth   narrowband filter widths in nm (default H=3.5 O=4.5 S=4.5).
  --rgb-filters R, G, B transmission curves: a file like touptek-lrgb.txt
                (default; wavelength,R,G,B per line) or the name of a set in
                PixInsight's library, for example "Astronomik Deep Sky".
  --qe          sensor QE curve from PixInsight's library
                (default "Sony IMX411/455/461/533/571").
  White reference: Average Spiral Galaxy for RGB, Photon Flux for narrowband.

Usage:
  linear.py <WBPP output folder> [--out DIR] [--name NAME]
  linear.py <master files...> --out DIR
  linear.py <folder> --palette HOO --bandwidth H=7 O=7
  linear.py <folder> -n                  show the plan, run nothing

Exit code: 0 all steps ran, 3 some steps failed (the others were written),
1 PixInsight did not run or wrote nothing, 2 bad arguments or input.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "subselect"))
sys.path.insert(0, os.path.join(HERE, "..", "wbpp"))
from subselect import read_header, expand, fix_argv
from wbpp import find_pixinsight, pi_path

SCRIPT = os.path.join(HERE, "linear.js")
CURVES = os.path.join(HERE, "touptek-lrgb.txt")
MANIFEST = "linear-run.json"
TMP = "_tmp"
QE = "Sony IMX411/455/461/533/571"
LINES = dict(H=656.3, O=500.7, S=671.6)                # nm
WIDTHS = dict(H=3.5, O=4.5, S=4.5)                     # nm
FILTERS = dict(H="H HA HALPHA H-ALPHA", O="O OIII O3", S="S SII S2", L="L LUM LUMINANCE",
               R="R RED", G="G GREEN", B="B BLUE")
ORDER = "HOSLRGB"


def canonical(name):
    """One of H O S L R G B for a FILTER keyword, else None."""
    n = str(name or "").strip().strip("'").strip().upper().replace("_", "").replace(" ", "")
    for k, names in FILTERS.items():
        if n in names.split():
            return k
    return None


# -------------------------------------------------------------------- inputs

def find_masters(paths, autocrop=True):
    """Master light files for the given folders and files: {filter: path}. Raises ValueError."""
    files = []
    for p in expand(paths):
        if os.path.isdir(p):
            d = os.path.join(p, "master") if os.path.isdir(os.path.join(p, "master")) else p
            names = sorted(n for n in os.listdir(d) if n.lower().startswith("masterlight") and n.lower().endswith(".xisf"))
            crop = [n for n in names if "autocrop" in n.lower()]
            if autocrop and crop:
                names = crop
            elif not autocrop or not crop:
                names = [n for n in names if "autocrop" not in n.lower()]
            if not names:
                raise ValueError(f"no masterLight*.xisf in {d}")
            files += [os.path.join(d, n) for n in names]
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise ValueError(f"not found: {p}")
    out = {}
    for f in files:
        k = canonical(read_header(f).get("FILTER"))
        if k is None:
            raise ValueError(f"{f}: FILTER keyword is missing or not one of H O S L R G B")
        if k in out:
            raise ValueError(f"two masters for filter {k}: {os.path.basename(out[k])} and {os.path.basename(f)}. "
                             f"Stack with wbpp.py --merge-exposures, or name the files to use.")
        out[k] = os.path.abspath(f)
    return out


def library(exe):
    """PixInsight's library folder (filters.xspd, white-references.xspd) for the installation of exe."""
    d = os.path.dirname(os.path.abspath(exe))
    for _ in range(6):
        if os.path.isfile(os.path.join(d, "library", "filters.xspd")):
            return os.path.join(d, "library")
        d = os.path.dirname(d)
    return None


def library_curves(path):
    """{name: 'wavelength,value,...'} from one of PixInsight's .xspd files."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out = {}
    for tag in re.findall(r"<(?:Filter|WhiteRef)\b[^>]*>", text):
        name, data = re.search(r'\bname="([^"]*)"', tag), re.search(r'\bdata="([^"]*)"', tag)
        if name and data:
            out[name.group(1)] = data.group(1)
    return out


def file_curves(path):
    """R, G, B curves from a text file with lines wavelength,R,G,B (# starts a comment)."""
    cols = dict(R=[], G=[], B=[])
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.split("#")[0].strip().split(",")
            try:
                w, r, g, b = (float(x) for x in p)
            except ValueError:
                continue                    # header, comment or blank line
            for k, v in zip("RGB", (r, g, b)):
                cols[k] += [f"{w:g}", f"{v:g}"]
    if len(cols["R"]) < 8:
        raise ValueError(f"{path}: no lines of the form wavelength,R,G,B")
    name = os.path.splitext(os.path.basename(path))[0]
    return [dict(name=f"{name} {k}", data=",".join(cols[k])) for k in "RGB"]


def rgb_curves(given, lib):
    """The three filter curves: from a file, or a set named in PixInsight's library."""
    if os.path.isfile(given):
        return file_curves(given)
    out = []
    for k in "RGB":
        if f"{given} {k}" not in lib:
            near = sorted({n[:-2] for n in lib if n.endswith((" R", " G", " B")) and given.lower() in n.lower()})
            raise ValueError(f'no curve "{given} {k}" in PixInsight\'s filters.xspd, and no such file'
                             + (f'. Sets with that text: {", ".join(near[:8])}' if near else ""))
        out.append(dict(name=f"{given} {k}", data=lib[f"{given} {k}"]))
    return out


def widths(given):
    out = dict(WIDTHS)
    for item in given or []:
        for part in item.replace(",", " ").split():
            k, eq, v = part.partition("=")
            k = canonical(k)
            try:
                if k not in LINES or not eq or float(v) <= 0:
                    raise ValueError
            except ValueError:
                raise ValueError(f"--bandwidth takes H=NM, O=NM or S=NM, not {part}") from None
            out[k] = float(v)
    return out


def plan(masters, palette, bw, qe, white_nb, white_rgb, curves, prefix):
    """The colour images to build from the filters at hand: a list for linear.js, and notes for the user."""
    colour, notes = [], []
    have = set(masters)
    pal = palette
    if pal == "auto":
        pal = "SHO" if {"S", "H", "O"} <= have else "HOO" if {"H", "O"} <= have else None
    if pal and not set(pal) <= have:
        notes.append(f"no {pal}: needs masters for {', '.join(sorted(set(pal) - have))}")
        pal = None
    if pal:
        ch = list(pal)
        colour.append(dict(name=prefix + pal, channels=ch, narrowband=True, stars="remove", qe=qe, white=white_nb,
                           wavelength=[LINES[c] for c in ch], bandwidth=[bw[c] for c in ch]))
    elif have & set("HOS") and palette == "auto":
        notes.append("no narrowband colour image: needs H and O masters")
    if {"R", "G", "B"} <= have:
        colour.append(dict(name=prefix + "RGB", channels=list("RGB"), narrowband=False, stars="extract", qe=qe,
                           white=white_rgb, curves=curves))
    elif have & set("RGB"):
        notes.append(f"no RGB: needs masters for {', '.join(sorted(set('RGB') - have))}")
    return colour, notes


def expected(masters, colour, prefix):
    """The XISF files a clean run writes."""
    out = [f"{prefix}{k}.xisf" for k in sorted(masters, key=ORDER.index)]
    for c in colour:
        out.append(c["name"] + ".xisf")
        out.append(c["name"] + ("_starless.xisf" if c["stars"] == "remove" else "_stars.xisf"))
    return out


# -------------------------------------------------------------------- running

def pixinsight_running(exe):
    """True if a PixInsight is already open: it holds instance slot 1, where the databases are set up."""
    try:
        if str(exe).lower().endswith(".exe"):
            tl = shutil.which("tasklist.exe") or "/mnt/c/Windows/System32/tasklist.exe"
            r = subprocess.run([tl, "/FI", "IMAGENAME eq PixInsight.exe", "/NH"], capture_output=True, text=True, timeout=60)
            return "pixinsight.exe" in r.stdout.lower()
        return subprocess.run(["pgrep", "-x", "PixInsight"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path, data):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".tmp", path)


def log_lines(path, seen):
    """New lines of PixInsight's step log since the last look (opened and closed at once)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return seen
    for line in lines[seen:]:
        print("  " + line, flush=True)
    return len(lines)


def report(res, out, written):
    """Print the steps and files; return the exit code."""
    steps = res.get("steps", [])
    failed = [s for s in steps if not s.get("ok")]
    for s in steps:
        print(f"  {'ok    ' if s.get('ok') else 'FAILED'} {s.get('seconds', 0):5.0f} s  {s.get('name', '')}"
              + (f": {s['note']}" if s.get("note") else ""))
    for o in res.get("outputs", []):
        if o.get("kind") == "preview" or o["file"] not in written:
            continue
        med = " / ".join(f"{m * 65535:.1f}" for m in o.get("median", []))
        print(f"  wrote {o['file']}: {o.get('width')} x {o.get('height')}, median {med} ADU"
              + ("" if o.get("solved", True) else ", not plate-solved"))
    if res.get("error"):
        print(f"  script stopped: {res['error']}")
    print(f"output: {out}")
    if not written:
        return 1
    return 3 if failed or res.get("error") or not res.get("finished") else 0


def main(argv=None, popen=subprocess.Popen, poll=15.0, running=pixinsight_running):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="WBPP output folder, or master light files")
    ap.add_argument("--out", help="output folder (default: <folder>/linear)")
    ap.add_argument("--name", default="", help="text put in front of every output name, for example Heart")
    ap.add_argument("--palette", default="auto", choices=["auto", "SHO", "HOO", "none"],
                    help="narrowband combination (default: SHO with an S master, else HOO)")
    ap.add_argument("--no-autocrop", action="store_true", help="use the uncropped masters of a WBPP folder")
    ap.add_argument("--bandwidth", nargs="+", metavar="F=NM",
                    help="narrowband filter widths for SPCC, nm (default H=3.5 O=4.5 S=4.5)")
    ap.add_argument("--rgb-filters", default=CURVES, metavar="FILE|NAME",
                    help="R, G, B filter curves for SPCC: a file (wavelength,R,G,B per line) or a set name in "
                         "PixInsight's library (default: touptek-lrgb.txt)")
    ap.add_argument("--qe", default=QE, metavar="NAME", help=f'sensor QE curve in PixInsight\'s library (default "{QE}")')
    ap.add_argument("--preview-scale", type=int, default=4, metavar="N", help="previews are 1/N size (default 4)")
    ap.add_argument("--allow-running", action="store_true", help="run even if PixInsight is already open")
    ap.add_argument("--force", action="store_true", help="run even if the output is up to date")
    ap.add_argument("--pixinsight", metavar="EXE", help="PixInsight program (default: $PIXINSIGHT, then the usual places)")
    ap.add_argument("-n", "--dry-run", action="store_true", help="show the plan, run nothing")
    a = ap.parse_args(fix_argv(sys.argv[1:] if argv is None else argv))

    paths = expand(a.paths)
    folder = paths[0] if len(paths) == 1 and os.path.isdir(paths[0]) else None
    if not a.out and not folder:
        print("--out is needed when the input is not one folder", file=sys.stderr)
        return 2
    out = os.path.abspath(a.out or os.path.join(folder, "linear"))
    prefix = a.name.strip() + "_" if a.name.strip() else ""
    if re.search(r'[,\\/:*?"<>|]', prefix) or "," in out:
        print("no commas in --out, and no commas or path characters in --name: PixInsight splits script arguments "
              "at commas", file=sys.stderr)
        return 2
    exe = find_pixinsight(a.pixinsight)
    if not exe:
        print("PixInsight not found: use --pixinsight or set PIXINSIGHT", file=sys.stderr)
        return 2
    windows_exe = exe.lower().endswith(".exe")
    lib = library(exe)
    try:
        masters = find_masters(paths, not a.no_autocrop)
        bw = widths(a.bandwidth)
        if not lib:
            raise ValueError(f"no library/filters.xspd near {exe}")
        filters = library_curves(os.path.join(lib, "filters.xspd"))
        whites = library_curves(os.path.join(lib, "white-references.xspd"))
        for name, table in ((a.qe, filters), ("Photon Flux", whites), ("Average Spiral Galaxy", whites)):
            if name not in table:
                raise ValueError(f'no curve "{name}" in PixInsight\'s library ({lib})')
        qe = dict(name=a.qe, data=filters[a.qe])
        curves = rgb_curves(a.rgb_filters, filters) if {"R", "G", "B"} <= set(masters) else None
        colour, notes = plan(masters, "auto" if a.palette == "auto" else a.palette if a.palette != "none" else None,
                             bw, qe, dict(name="Photon Flux", data=whites["Photon Flux"]),
                             dict(name="Average Spiral Galaxy", data=whites["Average Spiral Galaxy"]), curves, prefix)
        tmp = os.path.join(out, TMP)
        job = dict(tmp=pi_path(tmp, windows_exe), log=pi_path(os.path.join(tmp, "linear.log"), windows_exe),
                   result=pi_path(os.path.join(tmp, "result.json"), windows_exe),
                   previewScale=max(1, a.preview_scale), previewBackground=0.25,
                   masters=[dict(filter=k, path=pi_path(masters[k], windows_exe), file=f"{prefix}{k}.xisf")
                            for k in sorted(masters, key=ORDER.index)],
                   colour=colour)
        script_path = pi_path(os.path.join(tmp, "linear.js"), windows_exe)
        job_path = pi_path(os.path.join(tmp, "job.json"), windows_exe)
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    if any("," in m["path"] for m in job["masters"]):
        print("a master's path has a comma: PixInsight can't take it. Move or rename the folder.", file=sys.stderr)
        return 2

    want = expected(masters, colour, prefix)
    print(f"masters ({len(masters)}):")
    for k in sorted(masters, key=ORDER.index):
        print(f"  {k}  {masters[k]}")
    print("steps:")
    print(f"  BlurXTerminator, correct only: {', '.join(sorted(masters, key=ORDER.index))}")
    for c in colour:
        how = (f"SPCC narrowband {'/'.join(f'{w:g}' for w in c['wavelength'])} nm, "
               f"{'/'.join(f'{w:g}' for w in c['bandwidth'])} nm wide, then starless") if c["narrowband"] else \
              f"SPCC with {curves[0]['name'][:-2]} R, G, B and {a.qe}, then stars only"
        print(f"  {c['name']}: combine {', '.join(c['channels'])}; {how}")
    for n in notes:
        print(f"  {n}")
    print(f"output: {out}")

    with open(SCRIPT, "rb") as f:
        script = f.read()
    sig = dict(job=job, script=hashlib.sha1(script).hexdigest(),
               files=sorted([p, os.path.getsize(p), int(os.path.getmtime(p))] for p in masters.values()))
    old = read_json(os.path.join(out, MANIFEST))
    if old and old.get("signature") == json.loads(json.dumps(sig)) and not a.force \
            and all(os.path.isfile(os.path.join(out, f)) for f in old.get("written", [])) \
            and set(want) <= set(old.get("written", [])):
        print(f"up to date: {len(old['written'])} files from {old.get('finished', '?')} (use --force to run again)")
        return 0
    cmd = [exe, "-n", "--automation-mode", "--force-exit", f"-r={script_path},job={job_path}"]
    if a.dry_run:
        print("would run:")
        print("  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        return 0
    if not a.allow_running and running(exe):
        print("PixInsight is already open. A second instance has no Gaia database set up, so SPCC would fail.\n"
              "Close PixInsight and run again (or use --allow-running).", file=sys.stderr)
        return 1

    # run
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    with open(os.path.join(tmp, "linear.js"), "wb") as f:
        f.write(script)
    write_json(os.path.join(tmp, "job.json"), job)
    start = time.time()
    print(f"starting PixInsight, {datetime.now():%H:%M:%S}")
    proc = popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen = 0
    try:
        while True:
            try:
                proc.wait(timeout=poll)
                break
            except subprocess.TimeoutExpired:
                seen = log_lines(os.path.join(tmp, "linear.log"), seen)
    except KeyboardInterrupt:
        proc.terminate()
        print("interrupted; PixInsight was asked to stop", file=sys.stderr)
        return 1
    log_lines(os.path.join(tmp, "linear.log"), seen)
    print(f"PixInsight finished after {(time.time() - start) / 60:.0f} min")

    # result: move what was written into place
    res = read_json(os.path.join(tmp, "result.json"))
    if not res:
        print("FAILED: PixInsight wrote no result. Check that the script ran (BlurXTerminator and StarXTerminator "
              f"installed?); its working files are in {tmp}")
        return 1
    written = []
    os.makedirs(os.path.join(out, "preview"), exist_ok=True)
    for o in res.get("outputs", []):
        src = os.path.join(tmp, *o["file"].split("/"))
        if os.path.isfile(src):
            os.replace(src, os.path.join(out, *o["file"].split("/")))
            written.append(o["file"])
    if os.path.isfile(os.path.join(tmp, "linear.log")):
        os.replace(os.path.join(tmp, "linear.log"), os.path.join(out, "linear.log"))
    done = [f for f in written if f.endswith(".xisf")]
    code = report(res, out, done)
    missing = [f for f in want if f not in done]
    if missing:
        print(f"  not written: {', '.join(missing)}")
    if code != 1:
        shutil.rmtree(tmp, ignore_errors=True)
    if code == 0 and not missing:
        write_json(os.path.join(out, MANIFEST), dict(signature=sig, written=done, steps=res.get("steps", []),
                                                     outputs=[o for o in res.get("outputs", []) if o["file"] in done],
                                                     finished=datetime.now().isoformat(timespec="seconds")))
    return 3 if code == 0 and missing else code


if __name__ == "__main__":
    sys.exit(main())
