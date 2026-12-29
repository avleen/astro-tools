<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# wbpp

Runs PixInsight's WeightedBatchPreprocessing (WBPP) from the command line.
WBPP 3.3 has an automation mode: PixInsight starts, runs WBPP with the
settings given on its command line, writes the masters and exits. `wbpp.py`
checks the input, builds that command line, runs it and reports the result.

## Install

Same as the rest of [astro-tools](../README.md). It uses the file readers in
`../subselect`, so keep the two folders side by side. PixInsight needs WBPP
3.3 or later.

PixInsight is looked for in `--pixinsight`, then `$PIXINSIGHT`, then
`C:\Program Files\PixInsight\bin\PixInsight.exe` (also from WSL),
`/opt/PixInsight/bin/PixInsight.sh` and
`/Applications/PixInsight/PixInsight.app`.

## Use

```
# check the input and print the command; runs nothing
python wbpp\wbpp.py "D:\Astro\Heart Nebula\_selected" --darks "D:\Astro\Darks -10C\master" -n

# run WBPP; output goes to "D:\Astro\Heart Nebula\_selected_wbpp"
python wbpp\wbpp.py "D:\Astro\Heart Nebula\_selected" --darks "D:\Astro\Darks -10C\master"

# good and borderline subs together, another output folder
python wbpp\wbpp.py "D:\Astro\Heart Nebula\_selected" "D:\Astro\Heart Nebula\_selected_borderline" --darks "D:\Astro\Darks -10C\master" --out "D:\Stacking\Heart"

# gradient correction of the local normalization reference (MGC)
python wbpp\wbpp.py "D:\Astro\Heart Nebula\_selected" --darks "D:\Astro\Darks -10C\master" --gradient-correction

# one master per filter from mixed exposure times, ESD rejection for lights
python wbpp\wbpp.py "D:\Astro\Heart Nebula\_selected" --darks "D:\Astro\Darks -10C\master" --merge-exposures --set rejection_4=8
```

| option | |
|---|---|
| `paths` | folders with lights and flats, searched recursively. The layout [subselect](../subselect) writes works as-is |
| `--darks DIR` | folder of master darks (or raw darks, bias); repeatable |
| `--out DIR` | WBPP output directory. Default: the first folder with `_wbpp` added |
| `--keywords LIST` | grouping keywords in WBPP's syntax, e.g. `"NIGHT;PANEL post"`. Default `NIGHT`. `none` for no keywords |
| `--merge-exposures` | integrate all exposure times of a filter into one master |
| `--gradient-correction` | correct the gradient of the local normalization reference with MGC. Needs the MARS and Gaia DR3/SP databases set up in PixInsight |
| `--set NAME=VALUE` | any WBPP automation parameter; repeatable |
| `--allow-missing` | run even if the input check finds problems |
| `--skip-missing` | leave out the lights that have no flat for their night and filter, or no dark for their exposure, and stack the rest |
| `--force` | run even if the output is up to date |
| `--pixinsight PATH` | the PixInsight program |
| `-n`, `--dry-run` | check the input and print the command |

## What it does

1. **Reads the input.** It reads the header of every file in the folders and
   prints the lights per filter and exposure time, and the number of flats and
   darks.

   ```
   281 lights in 2 folder(s):
     filter   exp s  nights   subs   hours
     H          600       9    112   18.67
     O          600      10    105   17.50
     R           60       3     20    0.33
     flats: 26 master, 0 raw   darks: 6 master, 0 raw   bias: 0
   ```

2. **Checks it.** The run stops when:
   - a night and filter has lights but no flat (with `--keywords none`, or
     without `NIGHT` in the list: a filter with no flat on any night);
   - an exposure time has no dark within 10 s (WBPP's dark exposure
     tolerance; `--set darkExposureTolerance=N` changes both);
   - a night and filter has both a master flat and raw flats;
   - the same file name appears twice among the lights, for example a sub in
     both `_selected` and `_selected_borderline`.

   `--allow-missing` runs anyway. WBPP then calibrates those lights without
   the missing frame.

   `--skip-missing` leaves those lights out and runs with the rest:

   ```
     left out: 5 light(s), no flat for night 2026-12-17, filter H
     lights left out: D:\Astro\Heart Nebula\_selected is passed as a hard-linked copy, D:\Stacking\Heart\_inputs\0__selected
   ```

   WBPP takes whole folders, so the folder with those lights is passed as a
   copy made of hard links without them. The copy is in `<out>\_inputs` and
   takes no extra disk space. The other problems (a master flat and raw flats
   together, the same sub twice) still stop the run.

   WBPP reads every image file under the folders it is given. The output
   folder must be outside them; `--out` inside an input folder is refused.

3. **Runs PixInsight** in a new instance (`-n --automation-mode --force-exit`),
   so an open PixInsight is not touched. While it runs, a line shows the
   number of files in `calibrated`, `registered` and `master` whenever it
   changes.

4. **Reports.** It reads WBPP's log in `<out>\logs` and prints the errors,
   the warnings about failed steps, the frames WBPP excluded and the master
   lights written.

   ```
   PixInsight finished after 27 min
   log: D:\Stacking\Heart\logs\20261228132729.log  (273 warnings)
     35 frame(s) excluded by WBPP
        27 with weight 0.007 to 0.025, below 0.050: Light_BIN-1_6248x4176_EXPOSURE-600.00s_FILTER-H_mono_NIGHT-2026-11-24
         1 with weight 0.013 to 0.013, below 0.050: Light_BIN-1_6248x4176_EXPOSURE-600.00s_FILTER-O_mono_NIGHT-2026-12-06
     master: D:\Stacking\Heart\master\masterLight_BIN-1_6248x4176_EXPOSURE-600.00s_FILTER-H_mono.xisf  334 MB
     master: D:\Stacking\Heart\master\masterLight_BIN-1_6248x4176_EXPOSURE-600.00s_FILTER-H_mono_autocrop.xisf  149 MB
   ```

   WBPP leaves out a light whose weight is below its minimum weight, 0.05
   (`--set minWeight=N` changes that). A whole night can go this way, for
   example narrowband subs taken under a bright moon. The list names WBPP's
   group folder in `<out>\calibrated`.

| exit code | meaning |
|---|---|
| 0 | WBPP finished and every step worked. Excluded frames don't change this |
| 3 | master lights were written, but WBPP's execution summary reports steps that failed or were not executed |
| 1 | the input check found problems, WBPP stopped, or no master light was written |
| 2 | bad arguments, or PixInsight not found |

PixInsight itself always exits with 0, so the result is taken from the log
and the files.

## Settings

In automation mode WBPP starts from its default settings. The settings saved
in the WBPP dialog are not used. The defaults that matter:

- cosmetic correction on, light output pedestal automatic;
- subframe weighting with PSF Signal Weight;
- one registration reference for all groups, chosen automatically;
- local normalization on;
- rejection chosen by the number of frames;
- plate solving of the masters, and autocrop.

`wbpp.py` adds the `NIGHT` grouping keyword (pre-processing), so each night's
lights use that night's flats and all nights integrate together. WBPP reads
the value from a `NIGHT_2026-10-27` folder in the path.

`--set` passes any other parameter. The names are WBPP's own: in the WBPP
dialog press Alt+A (Option+A on macOS) to list them in the console. Some
common ones:

| `--set` | effect |
|---|---|
| `rejection_4=8` | generalized ESD rejection for lights. The `4` is the frame type (1 bias, 2 dark, 3 flat, 4 light). The value is ImageIntegration's number: 2 percentile, 4 Winsorized sigma, 6 linear fit, 8 ESD, 9 RCR. WBPP 3.3.1's Alt+A help lists 0 to 5 for these; those numbers select other algorithms |
| `localNormalization=false` | no local normalization |
| `minWeight=0.02` | keep lights down to a weight of 0.02 (default 0.05) |
| `autocrop=false` | no autocropped copy of the masters |
| `platesolve=false` | no astrometric solution of the masters |
| `bestFrameReferenceMethod=2`, `bestFrameReferenceKeyword=FILTER` | one registration reference per filter |
| `referenceImage=D:/Astro/ref.xisf`, `bestFrameReferenceMethod=0` | a fixed registration reference |

Settings that WBPP keeps per group in its dialog (a different dark for one
group, a manual pedestal) have no automation parameter.

### PixInsight's own settings

Some steps use settings that belong to PixInsight, not to WBPP: the Gaia
database files for plate solving, and the MARS and Gaia DR3/SP files for the
gradient correction. PixInsight keeps them per instance slot. A new instance
takes the first free slot:

- PixInsight closed: the run gets slot 1, with the settings of your normal
  PixInsight. Close PixInsight before a run that needs the databases.
- PixInsight open: the run gets slot 2, which has its own settings. If the
  databases were never set up there, WBPP's log says
  `No database files have been selected`.

To set up slot 2, open a second PixInsight while the first is open, select
the database files in the Gaia and MultiscaleGradientCorrection processes
(Preferences button), and close it.

### Plate solving

WBPP solves the master lights at the end. With no local Gaia database in the
instance, it asks the VizieR server. If that fails too, the masters are
written without a solution, the run reports `Astrometric solution failed` and
the exit code is 3. Solve them later with ImageSolver or
[pi-solve-all](../pi-solve-all), or skip the step with
`--set platesolve=false`.

### Exposure times

WBPP integrates each exposure time of a filter into its own master.
`--merge-exposures` sets WBPP's post-calibration exposure tolerance to
100000 s, so every exposure time of a filter goes into one master.
Calibration still matches each light to the dark of its own exposure time.

The merged master carries one of the exposure times in its name, for example
`masterLight_BIN-1_6248x4176_EXPOSURE-600.00s_FILTER-H_mono.xisf` for 600 s
and 1200 s subs. WBPP's report in `<out>\logs` lists the exposure times of
each group.

## Output and disk space

WBPP writes into the output folder:

| folder | contents |
|---|---|
| `master` | `masterLight_*.xisf`, the autocropped `masterLight_*_autocrop.xisf`, and the local normalization references |
| `calibrated`, `registered` | one Float32 file per sub in each, plus local normalization data |
| `logs` | the log, WBPP's smart report and its process container |

`calibrated` and `registered` each take about 100 MB per sub of a 26 MP mono
camera: about 60 GB for 300 subs. They can be deleted once the masters are
checked.

## Commas in paths

PixInsight splits a script's arguments at commas and has no way to quote one.
A folder such as `D:\Astro\Darks - -10C, Gain 100\master` can't be passed.
`wbpp.py` makes hard links to its image files under `<out>\_inputs\` and
passes that folder. If hard links aren't possible (another drive), the files
are copied. A comma in `--out` or in a `--set` value is refused.

## Running it again

After a run, `<out>\wbpp-run.json` records the input files (path, size,
time), the settings and the masters. The next run with the same input and
settings starts nothing: it prints `up to date` and the result of that run
again, with the same exit code. New subs, changed settings or `--force` start
WBPP again.

WBPP does not overwrite a master: a second run into the same folder writes
`masterLight_..._(1).xisf` next to the first. The report lists the masters of
the current run. Delete the output folder for a clean result.

## Under WSL

A Windows PixInsight started from WSL needs Windows paths. `wbpp.py` turns
`/mnt/d/...` into `D:/...`. Input and output must be under `/mnt/<drive>/`.

## Tests

```
python -m pytest wbpp -q        # from the repository root
```

The tests build small synthetic XISF files and replace PixInsight with a
stand-in that writes a log and masters, so PixInsight is not needed.
