#!/usr/bin/env python3
"""Run PixInsight's WeightedBatchPreprocessing (WBPP) from the command line.

WBPP has an automation mode: PixInsight starts, runs WBPP with the settings
given on its command line, writes the masters and exits. This script checks
the input, builds that command line, runs it and reports the result.

  1. Reads the header of every file in the input folders and prints what is
     there: lights per filter and exposure, flats, darks.
  2. Stops if a light has no flat for its night and filter, no dark for its
     exposure, if a night and filter has both a master flat and raw flats, or
     if the same sub is listed twice (--allow-missing runs anyway;
     --skip-missing leaves out the lights without a flat or a dark and runs).
  3. Starts PixInsight in a new instance with WBPP's defaults plus the options
     below, and prints progress while it runs.
  4. Reads WBPP's log and lists the errors, the frames WBPP excluded and the
     master lights it wrote.

Exit code: 0 WBPP finished and every step worked; 3 it wrote master lights but
a step failed or was not executed (the log lines are printed); 1 the input
has problems, or WBPP stopped or wrote no master light; 2 bad arguments or
PixInsight not found.

WBPP's defaults apply to everything not set here: cosmetic correction, PSF
Signal Weight, one registration reference for all groups, local
normalization, automatic rejection, plate solving, autocrop. Change any of
them with --set NAME=VALUE; the names are WBPP's own (in WBPP, press Alt+A to
list them in the console). Rejection numbers are ImageIntegration's:
2 percentile, 4 Winsorized sigma, 6 linear fit, 8 ESD, 9 RCR.

A second run with the same input and settings starts nothing: it prints the
result of the last run again ("up to date").

Examples:
  wbpp.py "D:\\Astro\\Heart Nebula\\_selected" --darks "D:\\Astro\\Darks -10C\\master" -n
  wbpp.py "D:\\Astro\\Heart Nebula\\_selected" --darks "D:\\Astro\\Darks -10C\\master"
  wbpp.py _selected _selected_borderline --darks masters --out "D:\\Stacking\\Heart"
  wbpp.py _selected --darks masters --gradient-correction
  wbpp.py _selected --darks masters --merge-exposures --set rejection_4=8
  wbpp.py _selected --darks masters --skip-missing

Requirements: Python 3.9+, numpy, scipy (for the file readers shared with
subselect), and PixInsight with WBPP 3.3 or later.
"""
import argparse, json, os, re, shutil, subprocess, sys, time
from collections import defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "subselect"))
from subselect import read_header, night_of, expand, fix_argv, EXTS

WBPP_JS = os.path.join("src", "scripts", "BatchPreprocessing", "WBPP.js")
PIXINSIGHT_PLACES = (
    r"C:\Program Files\PixInsight\bin\PixInsight.exe",
    "/mnt/c/Program Files/PixInsight/bin/PixInsight.exe",
    "/opt/PixInsight/bin/PixInsight.sh",
    "/Applications/PixInsight/PixInsight.app/Contents/MacOS/PixInsight",
)
MANIFEST = "wbpp-run.json"
STAGE = "_inputs"
MERGE_TOLERANCE = 100000        # seconds; larger than any exposure


# ---------------------------------------------------------------- PixInsight

def find_pixinsight(given=None):
    """Path of the PixInsight program: --pixinsight, $PIXINSIGHT, then the usual places."""
    for p in (given, os.environ.get("PIXINSIGHT")) + PIXINSIGHT_PLACES:
        if p and os.path.isfile(p):
            return p
    return None


def find_wbpp(exe):
    """WBPP.js of the installation that holds exe, or None."""
    d = os.path.dirname(os.path.abspath(exe))
    for _ in range(6):
        p = os.path.join(d, WBPP_JS)
        if os.path.isfile(p):
            return p
        d = os.path.dirname(d)
    return None


def pi_path(path, windows_exe):
    """The path as PixInsight sees it, with forward slashes.

    Under WSL a Windows PixInsight needs D:/... instead of /mnt/d/...
    """
    p = os.path.abspath(path)
    if windows_exe and os.name != "nt":
        m = re.match(r"/mnt/([a-zA-Z])(/.*)?$", p)
        if not m:
            raise ValueError(f"PixInsight for Windows can't open {p}: use a folder under /mnt/<drive>/")
        return m.group(1).upper() + ":" + (m.group(2) or "/")
    return p.replace("\\", "/")


def is_inside(path, folder):
    """True if path is folder or under it."""
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(folder)]) == os.path.normcase(folder)
    except ValueError:                    # different drives
        return False


# --------------------------------------------------------------------- input

def kind_of(hdr):
    t = str(hdr.get("IMAGETYP", "")).upper()
    master = "MASTER" in t
    if "DARK" in t:                       # includes DARKFLAT / FLAT DARK
        return "dark", master
    if "FLAT" in t:
        return "flat", master
    if "BIAS" in t:
        return "bias", master
    if "LIGHT" in t:
        return "light", master
    return "other", master


def scan(folders):
    """Every image file under the folders, as WBPP's dir= adds them (recursive, nothing skipped)."""
    frames = []
    for folder in folders:
        for root, dirs, files in os.walk(folder):
            dirs.sort()
            for f in sorted(files):
                if not f.lower().endswith(EXTS):
                    continue
                p = os.path.join(root, f)
                try:
                    hdr = read_header(p)
                except Exception as e:
                    print(f"  can't read {p}: {e}", file=sys.stderr)
                    continue
                kind, master = kind_of(hdr)
                try:
                    exp = float(hdr.get("EXPTIME", hdr.get("EXPOSURE", 0)) or 0)
                except ValueError:
                    exp = 0.0
                st = os.stat(p)
                frames.append(dict(path=os.path.abspath(p), kind=kind, master=master, exp=exp,
                                   filter=str(hdr.get("FILTER", "")).strip("' "),
                                   night=night_of(p, hdr), size=st.st_size, mtime=st.st_mtime_ns))
    return frames


def summary(frames, merge):
    """Lines describing the input, and the number of master lights to expect."""
    lights = defaultdict(list)
    for f in frames:
        if f["kind"] == "light":
            lights[(f["filter"], None if merge else round(f["exp"]))].append(f)
    lines = ["  filter   exp s  nights   subs   hours"]
    for (flt, exp), fs in sorted(lights.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
        exps = sorted({round(f["exp"]) for f in fs})
        e = str(exp) if exp is not None else "+".join(str(x) for x in exps)
        lines.append(f"  {flt or '?':<6} {e:>7} {len({f['night'] for f in fs}):>7} {len(fs):>6} "
                     f"{sum(f['exp'] for f in fs) / 3600:>7.2f}")
    n = lambda kind, master: sum(1 for f in frames if f["kind"] == kind and f["master"] == master)
    lines.append(f"  flats: {n('flat', True)} master, {n('flat', False)} raw   "
                 f"darks: {n('dark', True)} master, {n('dark', False)} raw   "
                 f"bias: {n('bias', True) + n('bias', False)}")
    other = sum(1 for f in frames if f["kind"] == "other")
    if other:
        lines.append(f"  {other} file(s) without a known IMAGETYP: WBPP decides their type from the file name")
    return lines, len(lights)


def problems(frames, by_night, dark_tol):
    """What would make WBPP calibrate wrongly or twice."""
    out = []
    lights = [f for f in frames if f["kind"] == "light"]
    if not lights:
        return ["no light frames found"]
    seen = defaultdict(list)
    for f in lights:
        seen[os.path.basename(f["path"]).lower()].append(f["path"])
    dup = sorted(v for v in seen.values() if len(v) > 1)
    for v in dup[:5]:
        out.append("the same sub is listed twice: " + "  and  ".join(v))
    if len(dup) > 5:
        out.append(f"... and {len(dup) - 5} more subs listed twice")
    flats = {(f["night"] if by_night else None, f["filter"]) for f in frames if f["kind"] == "flat"}
    need = defaultdict(int)
    for f in lights:
        need[(f["night"] if by_night else None, f["filter"])] += 1
    made = defaultdict(set)
    for f in frames:
        if f["kind"] == "flat":
            made[(f["night"] if by_night else None, f["filter"])].add(f["master"])
    for (night, flt), n in sorted(need.items(), key=str):
        where = f"night {night}, " if by_night else ""
        if (night, flt) not in flats:
            out.append(f"no flat for {where}filter {flt or '?'} ({n} lights)")
        elif len(made[(night, flt)]) == 2:
            out.append(f"both a master flat and raw flats for {where}filter {flt or '?'}: WBPP gets both")
    darks = [f["exp"] for f in frames if f["kind"] == "dark"]
    for exp in sorted({round(f["exp"]) for f in lights}):
        if not any(abs(d - exp) <= dark_tol for d in darks):
            n = sum(1 for f in lights if round(f["exp"]) == exp)
            out.append(f"no dark within {dark_tol:g} s of {exp} s ({n} lights)")
    return out


def uncalibrated(frames, by_night, dark_tol):
    """Lights that have no flat for their night and filter, or no dark for their exposure.

    Returns {reason: [frames]}, the reasons worded as in problems().
    """
    flats = {(f["night"] if by_night else None, f["filter"]) for f in frames if f["kind"] == "flat"}
    darks = [f["exp"] for f in frames if f["kind"] == "dark"]
    out = defaultdict(list)
    for f in frames:
        if f["kind"] != "light":
            continue
        if (f["night"] if by_night else None, f["filter"]) not in flats:
            where = f"night {f['night']}, " if by_night else ""
            out[f"no flat for {where}filter {f['filter'] or '?'}"].append(f)
        elif not any(abs(d - round(f["exp"])) <= dark_tol for d in darks):
            out[f"no dark within {dark_tol:g} s of {round(f['exp'])} s"].append(f)
    return dict(out)


# ------------------------------------------------------------------- staging

def stage(src, dst, leave_out=()):
    """Mirror the image files of src under dst with hard links (copies if links fail).

    PixInsight splits script arguments at commas and has no way to quote one,
    so a folder with a comma in its path is passed as this copy instead. The
    same copy, without the files in leave_out, is how --skip-missing keeps
    single lights out of a folder.
    """
    leave_out = {os.path.normcase(os.path.abspath(p)) for p in leave_out}
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    n = 0
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src).replace(",", "_")
        for f in files:
            if not f.lower().endswith(EXTS):
                continue
            if os.path.normcase(os.path.abspath(os.path.join(root, f))) in leave_out:
                continue
            target = os.path.join(dst, rel, f.replace(",", "_"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                os.link(os.path.join(root, f), target)
            except OSError:
                shutil.copy2(os.path.join(root, f), target)
            n += 1
    return n


def stage_name(i, folder):
    return f"{i}_" + re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(os.path.normpath(folder)))


# ----------------------------------------------------------------- arguments

def build_args(out, folders, keywords, merge, gradient, settings, windows_exe):
    """WBPP's script arguments. folders are the (possibly staged) input folders."""
    args = ["automationMode=true", "outputDirectory=" + pi_path(out, windows_exe)]
    if keywords:
        args.append("keywords=" + keywords)
    if merge:
        args.append(f"lightExposureTolerancePost={MERGE_TOLERANCE}")
    if gradient:
        args.append("localNormalizationGradientCorrection=true")
    args += settings
    args += ["dir=" + pi_path(f, windows_exe) for f in folders]
    for a in args:
        if "," in a:
            raise ValueError(f"a comma can't be passed to PixInsight: {a}")
    return args


def setting(args_, name, default):
    for a in args_:
        k, _, v = a.partition("=")
        if k == name:
            try:
                return float(v)
            except ValueError:
                pass
    return default


# -------------------------------------------------------------------- result

def count_files(folder):
    return sum(len(files) for _, _, files in os.walk(folder)) if os.path.isdir(folder) else 0


def progress(out):
    return tuple(count_files(os.path.join(out, d)) for d in ("calibrated", "registered", "master"))


def newest_log(out, since):
    d = os.path.join(out, "logs")
    if not os.path.isdir(d):
        return None
    logs = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".log")]
    logs = [p for p in logs if os.path.getmtime(p) >= since]
    return max(logs, key=os.path.getmtime) if logs else None


SUMMARY = re.compile(r"Execution summary: (\d+) operation\(s\) failed, (\d+) canceled or not executed, "
                     r"(\d+) frame\(s\) excluded")
REJECTED = re.compile(r"frame rejected \[(.+?) - ([\d.]+) < ([\d.]+) \| rejected\]: (.*)")


def read_log(path):
    """What a WBPP log says, as a dict:

    errors    error lines and warnings about failed steps, each once
    warnings  number of warning lines
    stopped   WBPP stopped or never started
    counts    (failed, not executed, excluded) from the execution summary, (0, 0, 0) without one
    rejected  {group folder: [weights]} of frames left out for a weight below the minimum
    limit     that minimum weight
    """
    errors, warnings, stopped, counts = [], 0, False, (0, 0, 0)
    rejected, seen, limit = defaultdict(list), set(), None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = re.sub(r"^\[[^\]]*\] ", "", line.strip())          # drop the timestamp
            if "*** Error" in s:
                if s not in errors:
                    errors.append(s)
                if "has stopped" in s or "not been started" in s or "not started" in s:
                    stopped = True
            elif "** Warning" in s:
                warnings += 1
                m, r = SUMMARY.search(s), REJECTED.search(s)
                if m:
                    counts = tuple(int(x) for x in m.groups())
                elif r:
                    if r.group(1) not in seen:
                        seen.add(r.group(1))
                        limit = r.group(3)
                        group = os.path.basename(os.path.dirname(r.group(4).replace("\\", "/")))
                        rejected[group or "?"].append(float(r.group(2)))
                elif "failed" in s.lower() and s not in errors:
                    errors.append(s)
    return dict(errors=errors, warnings=warnings, stopped=stopped, counts=counts,
                rejected=dict(rejected), limit=limit)


def report(out, log, lights):
    """Print what the log says and the master lights. Returns the log's dict, or None without a log."""
    res = read_log(log) if log else None
    if res:
        print(f"log: {log}  ({res['warnings']} warnings)")
        for e in res["errors"][:20]:
            print("  " + e)
        if len(res["errors"]) > 20:
            print(f"  ... and {len(res['errors']) - 20} more")
        if res["counts"][2]:
            print(f"  {res['counts'][2]} frame(s) excluded by WBPP")
        for group, weights in sorted(res["rejected"].items()):
            print(f"    {len(weights):>3} with weight {min(weights):.3f} to {max(weights):.3f}, "
                  f"below {res['limit']}: {group}")
    else:
        print("no WBPP log was written: WBPP did not start")
    for m in lights:
        print(f"  master: {os.path.join(out, 'master', m)}  "
              f"{os.path.getsize(os.path.join(out, 'master', m)) / 1e6:.0f} MB")
    return res


def unfinished(res):
    """Exit code 3 and a line if steps failed or were not executed, else 0."""
    if res and (res["counts"][0] or res["counts"][1]):
        print(f"INCOMPLETE: {res['counts'][0]} step(s) failed, {res['counts'][1]} not executed")
        return 3
    return 0


def new_masters(out, since):
    d = os.path.join(out, "master")
    if not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d)
                  if f.lower().endswith(EXTS) and os.path.getmtime(os.path.join(d, f)) >= since)


def is_master_light(name):
    return name.lower().startswith("masterlight")


def load_manifest(out):
    try:
        with open(os.path.join(out, MANIFEST), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_manifest(out, data):
    tmp = os.path.join(out, MANIFEST + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, os.path.join(out, MANIFEST))


# ---------------------------------------------------------------------- main

def main(argv=None, popen=subprocess.Popen, poll=30.0):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="folders with lights and flats (searched recursively)")
    ap.add_argument("--darks", action="append", default=[], metavar="DIR",
                    help="folder of master darks (or raw darks, bias); can be given more than once")
    ap.add_argument("--out", help="WBPP output directory (default: <first folder>_wbpp)")
    ap.add_argument("--keywords", default="NIGHT", metavar="LIST",
                    help='grouping keywords in WBPP\'s syntax, e.g. "NIGHT;PANEL post" '
                         '(default: NIGHT, so each night\'s lights use that night\'s flats; "none" for no keywords)')
    ap.add_argument("--merge-exposures", action="store_true",
                    help="integrate all exposure times of a filter into one master "
                         "(default: one master per exposure time). Calibration still uses the matching dark")
    ap.add_argument("--gradient-correction", action="store_true",
                    help="correct the gradient of the local normalization reference with MGC "
                         "(needs the MARS and Gaia DR3/SP databases set up in PixInsight)")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", dest="settings",
                    help="any WBPP automation parameter, e.g. --set rejection_4=8 (ESD for lights); "
                         "can be given more than once")
    ap.add_argument("--allow-missing", action="store_true",
                    help="run even if the input check finds problems")
    ap.add_argument("--skip-missing", action="store_true",
                    help="leave out the lights that have no flat for their night and filter, or no dark "
                         "for their exposure, and stack the rest")
    ap.add_argument("--force", action="store_true", help="run even if the output is up to date")
    ap.add_argument("--pixinsight", metavar="PATH",
                    help="PixInsight program (default: $PIXINSIGHT, then the standard install folders)")
    ap.add_argument("-n", "--dry-run", action="store_true", help="check the input and print the command; run nothing")
    a = ap.parse_args(fix_argv(sys.argv[1:] if argv is None else argv))

    folders = [os.path.abspath(p) for p in expand(a.paths)]
    darks = [os.path.abspath(p) for p in expand(a.darks)]
    missing = [p for p in folders + darks if not os.path.isdir(p)]
    if missing:
        print("not a folder: " + ", ".join(missing), file=sys.stderr)
        return 2
    for s in a.settings:
        if "=" not in s:
            print(f"--set needs NAME=VALUE, got {s}", file=sys.stderr)
            return 2
    out = os.path.abspath(a.out) if a.out else folders[0].rstrip("\\/") + "_wbpp"
    if a.keywords.strip().lower() == "none":
        a.keywords = ""
    inside = [f for f in folders + darks if is_inside(out, f)]
    if inside:
        print(f"the output folder {out} is inside the input folder {inside[0]}: "
              f"WBPP would read its own output. Give another --out.", file=sys.stderr)
        return 2

    exe = find_pixinsight(a.pixinsight)
    script = find_wbpp(exe) if exe else None
    if not a.dry_run and not script:
        print("PixInsight not found. Give --pixinsight or set PIXINSIGHT." if not exe
              else f"WBPP.js not found in the installation of {exe}", file=sys.stderr)
        return 2
    windows_exe = bool(exe) and exe.lower().endswith(".exe")

    # 1. what is there
    frames = scan(folders + darks)
    by_night = any(k.split()[0].upper() == "NIGHT" and (len(k.split()) == 1 or k.split()[1].lower() != "post")
                   for k in a.keywords.split(";") if k.strip())
    dark_tol = setting(a.settings, "darkExposureTolerance", 10.0)
    left_out = []
    if a.skip_missing:
        for reason, fs in sorted(uncalibrated(frames, by_night, dark_tol).items()):
            print(f"  left out: {len(fs)} light(s), {reason}")
            left_out += [f["path"] for f in fs]
        gone = set(left_out)
        frames = [f for f in frames if f["path"] not in gone]
    lines, n_groups = summary(frames, a.merge_exposures)
    print(f"{sum(1 for f in frames if f['kind'] == 'light')} lights in {len(folders)} folder(s):")
    print("\n".join(lines))

    # 2. problems
    probs = problems(frames, by_night, dark_tol)
    for p in probs:
        print("  PROBLEM: " + p)
    if probs and (not a.allow_missing or not any(f["kind"] == "light" for f in frames)):
        print("not started. Fix the input, or run with --allow-missing or --skip-missing.")
        return 1

    # 3. command line (folders with a comma, or with lights to leave out, go through a hard-linked copy)
    staged = {}
    for i, f in enumerate(folders + darks):
        if "," in f or any(is_inside(p, f) for p in left_out):
            staged[f] = os.path.join(out, STAGE, stage_name(i, f))
    try:
        args = build_args(out, [staged.get(f, f) for f in folders + darks], a.keywords.strip(),
                          a.merge_exposures, a.gradient_correction, a.settings, windows_exe)
        cmd = [exe or "PixInsight", "-n", "--automation-mode", "--force-exit",
               "-r=" + ",".join([pi_path(script, windows_exe) if script else "WBPP.js"] + args)]
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    sig = dict(args=args, files=sorted([f["path"], f["size"], f["mtime"]] for f in frames))

    print(f"output: {out}")
    for src, dst in staged.items():
        why = "comma in path" if "," in src else "lights left out"
        print(f"  {why}: {src} is passed as a hard-linked copy, {dst}")
    old = load_manifest(out)
    if old and old.get("signature") == json.loads(json.dumps(sig)) and not a.force \
            and all(os.path.isfile(os.path.join(out, "master", m)) for m in old.get("masters", [])):
        print(f"up to date: {len(old.get('masters', []))} master(s) from {old.get('finished', '?')} "
              f"(use --force to run again)")
        log = os.path.join(out, "logs", old.get("log", ""))
        return unfinished(report(out, log if os.path.isfile(log) else None, old.get("masters", [])))
    if a.dry_run:
        print("would run:")
        print("  " + " ".join(f'"{c}"' if " " in c else c for c in cmd[:-1]))
        print("  " + cmd[-1].replace(",", ",\n     "))
        return 0

    # 4. run
    os.makedirs(out, exist_ok=True)
    for src, dst in staged.items():
        stage(src, dst, left_out)
    start = time.time() - 2
    print(f"starting PixInsight, {datetime.now():%H:%M:%S}")
    proc = popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    last = None
    try:
        while True:
            try:
                proc.wait(timeout=poll)
                break
            except subprocess.TimeoutExpired:
                now = progress(out)
                if now != last:
                    print(f"  {(time.time() - start) / 60:5.0f} min: calibrated {now[0]}, registered {now[1]}, "
                          f"master {now[2]} files", flush=True)
                    last = now
    except KeyboardInterrupt:
        proc.terminate()
        print("interrupted; PixInsight was asked to stop", file=sys.stderr)
        return 1

    # 5. result
    minutes = (time.time() - start) / 60
    log = newest_log(out, start)
    masters = new_masters(out, start)
    lights = [m for m in masters if is_master_light(m)]
    print(f"PixInsight finished after {minutes:.0f} min")
    res = report(out, log, lights)
    stopped = bool(res) and res["stopped"]
    ok = bool(log) and not stopped and bool(lights)
    if ok and not any(k.strip().lower().endswith(" post") or k.strip().lower().endswith(" prepost")
                      for k in a.keywords.split(";")):
        n_integrated = len([m for m in lights if "autocrop" not in m.lower()])
        if n_integrated < n_groups:
            print(f"  WARNING: expected {n_groups} master lights, found {n_integrated}; check the log")
    if not ok:
        print("FAILED: " + ("WBPP stopped with an error" if stopped else "no master light was written"))
        return 1
    save_manifest(out, dict(signature=sig, masters=lights, log=os.path.basename(log),
                            finished=datetime.now().isoformat(timespec="seconds")))
    return unfinished(res)


if __name__ == "__main__":
    sys.exit(main())
