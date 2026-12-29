#!/usr/bin/env python3
"""
pipeline.py - from a target's raw subs to calibrated colour images, in one command.

Runs the other tools in order, each with the settings that are the same for
every target:

  1. masterflats.py   one master flat per night and filter, next to the raw flats
  2. subselect.py     grade the lights; copy good ones and their master flats to
                      <target>/_selected, borderline ones to _selected_borderline
  3. wbpp.py          PixInsight's WBPP, headless: calibrate, register, integrate
                      _selected and _selected_borderline into one master per
                      filter (--merge-exposures), with MGC gradient correction,
                      plate solve and autocrop. Lights of a night with no
                      matching flat are left out and listed (--skip-missing).
  4. linear.py        BlurXTerminator correct only on every master; SHO or HOO
                      with SPCC in narrowband mode, and its starless image; RGB
                      with SPCC, and its stars; a JPEG preview of each.

Output in --out:

  <name>_H.xisf ... <name>_SHO.xisf  <name>_SHO_starless.xisf
  <name>_RGB.xisf  <name>_RGB_stars.xisf  preview/*.jpg      from step 4
  wbpp/master/masterLight*.xisf                                from step 3
  pipeline-run.json                                            noise per master

Each step skips work that is already done, so the command can be repeated after
every night: only new flats are built, only new subs are graded and copied,
and PixInsight starts only if the input of a step changed.

Raw subs and flats are never changed. The steps that are a matter of taste are
left to you: sharpening, noise reduction, stretching, palette work, combining
stars and nebula.

Close PixInsight first: WBPP's gradient correction and SPCC need the databases
of instance slot 1 (--allow-running skips the check).

Usage:
  pipeline.py <target folder> --darks DIR --out DIR
  pipeline.py <target folder> --darks DIR --out DIR -n      show what each step would do
  pipeline.py <target folder> --darks DIR --out DIR --clean

Options:
  --name NAME      text in front of the output names (default: the target
                   folder's name, spaces as _)
  --good-only      leave the borderline subs out of the copy and the stack
  --also DIR       another target folder to stack with this one (a test with
                   another exposure time, say); graded and copied the same way
  --no-select      skip steps 1 and 2; stack _selected as it is
  --no-linear      stop after WBPP
  --no-gradient-correction    WBPP without MGC
  --set NAME=VALUE            a WBPP automation parameter, passed to wbpp.py
  --palette, --bandwidth, --rgb-filters, --qe    passed to linear.py
  --clean          after a clean run, delete WBPP's calibrated and registered
                   files (tens of GB); the masters stay
  --force          run WBPP and the linear steps even if they are up to date

Exit code: 0 all steps clean, 3 finished with failed steps in WBPP or the
linear steps, 1 a step did not run, 2 bad arguments or input.
"""
import argparse, json, math, os, shutil, sys, time
from datetime import datetime

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for tool in ("subselect", "masterflats", "wbpp", "linear"):
    sys.path.insert(0, os.path.join(HERE, "..", tool))
import subselect, masterflats, wbpp, linear  # noqa: E401,E402

MANIFEST = "pipeline-run.json"
CLEAN = ("calibrated", "registered", wbpp.STAGE)
TOOLS = dict(masterflats=masterflats.main, subselect=subselect.main, wbpp=wbpp.main, linear=linear.main)


def call(tool, argv):
    """Run one tool's main() in this process; an exit with a message counts as code 1."""
    try:
        code = tool(argv)
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
        code = e.code if isinstance(e.code, int) else 1
    return code or 0


def noise_and_signal(path):
    """(noise, star signal) of the middle of an image, both in 16-bit ADU. For comparing runs, not absolute figures.

    Noise is pixel to pixel. Star signal is the mean of the brightest 0.1 % of
    pixels above the median, each capped at 0.3 of full scale: it follows the
    scale WBPP's local normalization gave the master, which changes when WBPP
    picks another reference frame."""
    img, _ = subselect.read_image(path)
    img = np.asarray(img, "float64")
    if img.ndim == 3:
        img = img[0]
    full = 65535.0 if img.max() > 2 else 1.0
    h, w = img.shape
    c = img[h // 4:max(h // 4 + 2, 3 * h // 4), w // 4:max(w // 4 + 2, 3 * w // 4)]
    d = c[:, 1:] - c[:, :-1]
    noise = float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2))
    flat = c.ravel()
    k = max(1, flat.size // 1000)
    top = np.minimum(np.partition(flat, -k)[-k:], 0.3 * full)
    return noise, float(top.mean() - np.median(flat))


def master_noise(folder):
    """({filter: noise}, {filter: star signal}) for the master lights WBPP wrote in folder."""
    try:
        masters = linear.find_masters([folder])
    except (ValueError, OSError):
        return {}, {}
    noise, signal = {}, {}
    for k, p in masters.items():
        try:
            n, s = noise_and_signal(p)
            noise[k], signal[k] = round(n, 4), round(s, 2)
        except Exception as e:                      # a master we can't read is not worth stopping for
            print(f"  noise of {os.path.basename(p)}: {e}")
    return noise, signal


def folder_size(path):
    n = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return n


def main(argv=None, tools=None):
    tools = dict(TOOLS, **(tools or {}))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help=r"target folder, the one that holds the NIGHT_<date> folders")
    ap.add_argument("--darks", action="append", default=[], metavar="DIR", required=True, help="master darks (repeatable)")
    ap.add_argument("--out", required=True, help="output folder")
    ap.add_argument("--name", help="text in front of the output names (default: the target folder's name)")
    ap.add_argument("--good-only", action="store_true", help="leave borderline subs out")
    ap.add_argument("--also", action="append", default=[], metavar="DIR", help="another target folder to stack with this one (repeatable)")
    ap.add_argument("--no-select", action="store_true", help="skip master flats and grading; stack _selected as it is")
    ap.add_argument("--no-linear", action="store_true", help="stop after WBPP")
    ap.add_argument("--no-gradient-correction", action="store_true", help="WBPP without MGC")
    ap.add_argument("--set", dest="settings", action="append", default=[], metavar="NAME=VALUE",
                    help="a WBPP automation parameter (repeatable)")
    ap.add_argument("--palette", choices=["auto", "SHO", "HOO", "none"], help="see linear.py")
    ap.add_argument("--bandwidth", nargs="+", metavar="F=NM", help="see linear.py")
    ap.add_argument("--rgb-filters", metavar="FILE|NAME", help="see linear.py")
    ap.add_argument("--qe", metavar="NAME", help="see linear.py")
    ap.add_argument("--clean", action="store_true", help="after a clean run, delete WBPP's calibrated and registered files")
    ap.add_argument("--allow-running", action="store_true", help="run even if PixInsight is already open")
    ap.add_argument("--force", action="store_true", help="run WBPP and the linear steps even if up to date")
    ap.add_argument("--pixinsight", metavar="EXE", help="PixInsight program")
    ap.add_argument("-n", "--dry-run", action="store_true", help="show what each step would do; change nothing")
    a = ap.parse_args(subselect.fix_argv(sys.argv[1:] if argv is None else argv))

    target = os.path.abspath(a.target)
    out = os.path.abspath(a.out)
    targets = [target] + [os.path.abspath(d) for d in a.also]
    for t in targets:
        if not os.path.isdir(t):
            print(f"not a folder: {t}", file=sys.stderr)
            return 2
        if wbpp.is_inside(out, t):
            print("--out must not be inside a target folder", file=sys.stderr)
            return 2
    name = (a.name if a.name is not None else "_".join(os.path.basename(target).split())).strip()
    darks = [x for d in a.darks for x in ("--darks", d)]
    pi = ["--pixinsight", a.pixinsight] if a.pixinsight else []
    dry = ["-n"] if a.dry_run else []
    wb = os.path.join(out, "wbpp")
    t0 = time.time()
    done = []                                           # (step, result) for the summary

    def head(n, title):
        print(f"\n=== {n}. {title} " + "=" * max(3, 60 - len(title)), flush=True)

    if not a.dry_run and not a.allow_running:
        exe = wbpp.find_pixinsight(a.pixinsight)
        if exe and linear.pixinsight_running(exe):
            print("PixInsight is already open. A second instance has no Gaia or MARS database set up, so gradient "
                  "correction and SPCC would fail.\nClose PixInsight and run again (or use --allow-running).", file=sys.stderr)
            return 1

    # 1, 2: master flats, grade and copy
    if not a.no_select:
        head(1, "master flats")
        code = call(tools["masterflats"], [*targets, *darks, *dry])
        done.append(("master flats", "ok" if code == 0 else "some failed"))   # a failed master shows up as a missing flat later
        head(2, "grade and copy subs")
        for t in targets:                               # one call each: every target gets its own _selected
            code = call(tools["subselect"], [t, *darks] + ([] if a.dry_run else ["--copy"])
                        + (["--good-only"] if a.good_only else []))
            if code:
                print(f"stopped: grading failed for {t}", file=sys.stderr)
                return 1
        done.append(("grade and copy", "report only" if a.dry_run else "ok"))

    # 3: WBPP
    folders = []
    for t in targets:
        for d in ("_selected",) if a.good_only else ("_selected", "_selected_borderline"):
            if os.path.isdir(os.path.join(t, d)):
                folders.append(os.path.join(t, d))
    head(3, "WBPP")
    if not os.path.isdir(os.path.join(target, "_selected")):
        print(f"no {os.path.join(target, '_selected')}"
              + (": nothing to stack until the subs are copied (run without -n)" if a.dry_run else ""))
        return 0 if a.dry_run else 1
    code_w = call(tools["wbpp"], [*folders, *darks, "--out", wb, "--merge-exposures", "--skip-missing",
                                  *([] if a.no_gradient_correction else ["--gradient-correction"]),
                                  *[x for s in a.settings for x in ("--set", s)],
                                  *(["--force"] if a.force else []), *pi, *dry])
    if code_w not in (0, 3):
        print("stopped: WBPP wrote no masters", file=sys.stderr)
        return code_w
    done.append(("WBPP", "ok" if code_w == 0 else "finished with failed steps"))

    # noise of each master against the last run
    if not a.dry_run:
        old = linear.read_json(os.path.join(out, MANIFEST)) or {}
        noise, signal = master_noise(wb)
        for k in sorted(noise, key=linear.ORDER.index):
            was, was_s = (old.get("noise") or {}).get(k), (old.get("signal") or {}).get(k)
            change = ""
            if was and abs(noise[k] - was) > 5e-4:
                if was_s and signal.get(k, 0) > 0:      # same stars, so the ratio removes the master's scale
                    pct = 100 * ((noise[k] / signal[k]) / (was / was_s) - 1)
                    change = f" (was {was:.2f}; {pct:+.0f}% for the same star signal)"
                else:
                    change = f" (was {was:.2f}, {100 * (noise[k] / was - 1):+.0f}%)"
            print(f"  master {k}: noise {noise[k]:.2f} ADU{change}")
        if noise != old.get("noise"):
            linear.write_json(os.path.join(out, MANIFEST), dict(noise=noise, signal=signal, previous=old.get("noise"),
                                                                finished=datetime.now().isoformat(timespec="seconds")))

    # 4: linear steps
    code_l = 0
    if not a.no_linear:
        head(4, "linear steps")
        if a.dry_run and not os.path.isdir(os.path.join(wb, "master")):
            print("would run linear.py on the masters WBPP writes")
        else:
            opts = []
            for flag, v in (("--palette", a.palette), ("--rgb-filters", a.rgb_filters), ("--qe", a.qe)):
                opts += [flag, v] if v else []
            opts += ["--bandwidth", *a.bandwidth] if a.bandwidth else []
            code_l = call(tools["linear"], [wb, "--out", out, "--name", name, *opts, "--allow-running",
                                            *(["--force"] if a.force else []), *pi, *dry])
            done.append(("linear steps", {0: "ok", 3: "finished with failed steps"}.get(code_l, "did not run")))

    # clean up
    if a.clean and not a.dry_run:
        if code_w == 0 and code_l == 0:
            freed = 0
            for d in CLEAN:
                p = os.path.join(wb, d)
                if os.path.isdir(p):
                    freed += folder_size(p)
                    shutil.rmtree(p)
            done.append(("clean", f"freed {freed / 1e9:.1f} GB"))
        else:
            done.append(("clean", "skipped: a step had failures"))

    print(f"\n=== summary, {(time.time() - t0) / 60:.0f} min " + "=" * 40)
    for step, res in done:
        print(f"  {step:<16} {res}")
    print(f"  output: {out}")
    if code_l in (1, 2):
        return code_l
    return 3 if 3 in (code_w, code_l) else 0


if __name__ == "__main__":
    sys.exit(main())
