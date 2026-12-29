# astro-tools

Small command-line tools for handling XISF and FITS files in an
astrophotography workflow. Each tool is one script in its own folder with its
own README and tests.

| folder | script | job |
|---|---|---|
| `subselect/` | `subselect.py` | grade light subs, copy keepers + that night's flats into `_selected/NIGHT_<date>/{LIGHT,FLAT}` |
| `subdepth/` | `subdepth.py` | per-sub zero point (ASTAP + Gaia H18/H17), sky mag/arcsec², transparency, effective time |
| `masterflats/` | `masterflats.py` | one master flat per night and filter, next to the raw flats; idempotent |
| `framecheck/` | `framecheck.py` | plate-solve subs (ASTAP) and report offset and rotation from the header's target |
| `wbpp/` | `wbpp.py` | run PixInsight's WBPP headless (automation mode): input check, command line, log report; idempotent |
| `linear/` | `linear.py`, `linear.js` | fixed linear steps on WBPP's masters, headless: BXT correct only, SHO/HOO + SPCC narrowband + starless, RGB + SPCC + stars, previews; idempotent |
| `filterwidth/` | `filterwidth.py` | effective bandwidth of narrowband filters for SPCC, from the same stars through narrowband and broadband subs (ASTAP + filter curves) |
| `pipeline/` | `pipeline.py` | runs masterflats, subselect, wbpp, linear in order for one target; adds no processing of its own |
| `tsplan/` | `tsplan.py` | print the night's plan from N.I.N.A.'s Target Scheduler HTTP API (stdlib only) |
| `flextest/` | `flextest.py`, `skybg.py` | flexure, tracking and sky-background diagnostics |
| `pi-swap-recover/` | `pi_swap_recover.py` | recover images from PixInsight swap files |
| `pi-filter-width/` | `NarrowbandFilterWidth.js` | PixInsight script (PJSR, ES5): filterwidth's measurement with a dialog, stars matched between subs without a plate solution; `tests/engine_check.js` runs its measuring code under Node.js |
| `pi-apply-to-all/` | `ApplyToAllWindows.js` | PixInsight script (PJSR): apply one process icon to many open windows (no pytest tests) |
| `pi-solve-all/` | `SolveAllWindows.js` | PixInsight script (PJSR, V8): plate-solve many open windows with the ImageSolver engine (no pytest tests) |
| `nina-sequences/` | `*.json` | N.I.N.A. Advanced Sequencer files (data, not code; no tests) |
| `processing/` | `README.md` | PixInsight processing notes (docs only; no tests) |
| `docs/logo/` | `make_logo.py` | generates every logo file in that folder |

## Design rules

- Lots of small tools working together, not one big app. A new job gets a new
  script, not a new mode on an existing one.
- Dependencies: numpy, scipy, lz4, zstandard (`requirements.txt`). pillow is
  optional (pi-swap-recover previews only). Don't add more without asking.
- `masterflats` imports its file readers from `../subselect/subselect.py` via
  `sys.path`; keep shared readers there rather than copying them.
- `subdepth` imports readers and the star finder from subselect the same way, and
  calls ASTAP (`astap_cli`) as an external program. `framecheck` imports
  subdepth's ASTAP helpers (`solve`, `solve_dir`, WCS functions) the same way.
- `wbpp` imports subselect's readers the same way and starts PixInsight as an
  external program. PixInsight splits script arguments at commas with no
  quoting, and always exits 0: results come from WBPP's log and the files.
- `linear` imports subselect's readers and wbpp's PixInsight helpers
  (`find_pixinsight`, `pi_path`). `linear.py` only plans and reports;
  `linear.js` (PJSR, no `#engine` directive, ES5) does the work inside
  PixInsight and records every step in a result file. PixInsight writes into
  `<out>/_tmp` and `linear.py` moves finished files into place.
- `filterwidth` imports subselect's readers and star finder, subdepth's ASTAP
  helpers and photometry, linear's filter-library reader and wbpp's
  `find_pixinsight`. It reads PixInsight's `library` folder as files and
  never starts PixInsight.
- `pi-filter-width` is a port of `filterwidth`'s method, not a wrapper: it
  must run with nothing but PixInsight. A change to the method goes into
  both. Its `job=` argument runs it without the dialog for testing.
- `pipeline` calls the other tools' `main(argv)` in-process and adds no
  processing. A new fixed step goes into the tool that owns it, not here.
- Headless PixInsight gets instance slot 1 only when no PixInsight is open;
  the Gaia and MARS databases are set up per slot. `linear` and `pipeline`
  refuse to start while PixInsight is open.
- Everything must work on native Windows as well as Linux/WSL: quote-safe
  paths, wildcard expansion done by the tools themselves (`expand`, `fix_argv`),
  no shell-only tricks.
- Never change or delete a user's raw subs or flats unless a flag explicitly
  says so (`--copy`, `--delete-raw`). Masters and caches are written to a
  `.tmp` file and `os.replace`d. Report-only (or `-n`) is the default or
  always available.
- XISF output is Float32, zstd + byte shuffling (`compression="zstd+sh:..."`),
  so PixInsight and WBPP open it as-is.
- Night = the `NIGHT_YYYY-MM-DD` folder in the path, else local time minus 12 h.

## Tests

From the repo root, with both venvs:

```
./.venv/bin/python -m pytest -q                  # Linux / WSL
./.venv-win/Scripts/python.exe -m pytest -q      # native Windows
```

Both must pass before committing. New behaviour gets a test in that tool's
`tests/` folder; tests build small synthetic XISF/FITS files, never real data.

## Docs

- Each tool's README, the root README and the script's `--help` docstring
  must agree. Update all three when options or behaviour change.
- `subdepth/HOW-IT-WORKS.md` documents the method (formulas, thresholds,
  measured constants). Update it when any of those change.
- Write plainly: short sentences, concrete examples, real paths. No marketing
  language or filler.
- Examples use Windows paths (`D:\Astro\...`), since that's where the rig's
  data lives.

## Git

Commit or push only when asked. Work on main unless asked to branch.
