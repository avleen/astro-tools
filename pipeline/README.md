<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# pipeline

Runs the other tools in order, from a target's raw subs to colour-calibrated
linear images:

| step | tool | does |
|---|---|---|
| 1 | [masterflats](../masterflats) | one master flat per night and filter, next to the raw flats |
| 2 | [subselect](../subselect) | grades the lights; copies good ones and their master flats to `<target>\_selected`, borderline ones to `_selected_borderline` |
| 3 | [wbpp](../wbpp) | WBPP headless on both folders: one master per filter, MGC gradient correction, plate solve, autocrop |
| 4 | [linear](../linear) | BlurXTerminator correct only on every master; SHO or HOO with SPCC in narrowband mode and its starless image; RGB with SPCC and its stars; JPEG previews |

It adds no processing of its own. Each step can still be run alone.

## Install

Same as the rest of [astro-tools](../README.md). Keep the tool folders side
by side. Steps 3 and 4 need PixInsight; see [wbpp](../wbpp#install) and
[linear](../linear#install).

## Use

```
# show what each step would do; changes nothing
python pipeline\pipeline.py "D:\Astro\Heart Nebula" --darks "D:\Astro\Darks -10C\master" --out "D:\Stacking\Heart" -n

# run
python pipeline\pipeline.py "D:\Astro\Heart Nebula" --darks "D:\Astro\Darks -10C\master" --out "D:\Stacking\Heart"

# run, then delete WBPP's calibrated and registered files
python pipeline\pipeline.py "D:\Astro\Heart Nebula" --darks "D:\Astro\Darks -10C\master" --out "D:\Stacking\Heart" --clean
```

Close PixInsight first. WBPP's gradient correction and SPCC need databases
that PixInsight sets up per instance slot, and a second instance does not
have them. The pipeline checks before it starts.

| option | |
|---|---|
| `target` | the target folder, the one that holds the `NIGHT_<date>` folders |
| `--darks DIR` | master darks; repeatable |
| `--out DIR` | output folder, outside the target folder |
| `--name NAME` | text in front of the output names. Default: the target folder's name with `_` for spaces |
| `--good-only` | leave the borderline subs out of the copy and the stack |
| `--also DIR` | another target folder to stack with this one, for example a test with another exposure time. Its flats are built and its subs graded and copied to its own `_selected` the same way; repeatable |
| `--no-select` | skip steps 1 and 2 and stack `_selected` as it is |
| `--no-linear` | stop after WBPP |
| `--no-gradient-correction` | WBPP without MGC |
| `--set NAME=VALUE` | a WBPP automation parameter, passed to wbpp.py; repeatable |
| `--palette`, `--bandwidth`, `--rgb-filters`, `--qe` | passed to [linear.py](../linear#use) |
| `--clean` | after a clean run, delete `calibrated` and `registered` in `<out>\wbpp` |
| `--allow-running` | run even if PixInsight is already open |
| `--force` | run WBPP and the linear steps even if they are up to date |
| `--pixinsight PATH` | the PixInsight program |
| `-n`, `--dry-run` | show what each step would do |

## What each step is given

```
masterflats.py <target> --darks DIR
subselect.py   <target> --darks DIR --copy
wbpp.py        <target>\_selected <target>\_selected_borderline --darks DIR --out <out>\wbpp
               --merge-exposures --skip-missing --gradient-correction
linear.py      <out>\wbpp --out <out> --name <name>
```

- `--merge-exposures` gives one master per filter from mixed exposure times,
  which step 4 needs.
- `--skip-missing` leaves out the lights of a night and filter with no flat,
  and lists them. Without a flat for a night, the rest still stacks.
- With `--also DIR`, step 1 gets both target folders, step 2 runs once for
  each, and step 3 gets the `_selected` folders of both.
- With `-n`, step 2 grades and reports without copying, and steps 3 and 4
  print their commands.

## Output

```
D:\Stacking\Heart\
  Heart_Nebula_H.xisf  Heart_Nebula_O.xisf  Heart_Nebula_S.xisf     corrected masters
  Heart_Nebula_SHO.xisf  Heart_Nebula_SHO_starless.xisf
  Heart_Nebula_RGB.xisf  Heart_Nebula_RGB_stars.xisf
  preview\*.jpg
  linear.log  linear-run.json  pipeline-run.json
  wbpp\master\masterLight_*.xisf                                    WBPP's masters
  wbpp\logs  wbpp\calibrated  wbpp\registered
```

After WBPP, the pipeline measures the pixel-to-pixel noise in the middle of
each master and compares it with the last run:

```
  master H: noise 1.59 ADU (was 1.80; -13% for the same star signal)
  master O: noise 1.22 ADU (was 1.13; -2% for the same star signal)
```

The change is in noise divided by star signal, because the scale of a master
follows the reference frame WBPP's local normalization picked, and that can
change when subs are added. In the example the OIII master's noise rose in
ADU while its stars rose more. The figure is for comparing runs of one
target. Registration smooths the pixels, so it is lower than the true noise.
`pipeline-run.json` keeps the noise and star signal of the last run.

The run ends with one line per step:

```
=== summary, 31 min ========================================
  master flats     ok
  grade and copy   ok
  WBPP             ok
  linear steps     ok
  clean            freed 55.2 GB
  output: D:\Stacking\Heart
```

| exit code | meaning |
|---|---|
| 0 | every step was clean |
| 3 | finished, with failed steps in WBPP or the linear steps |
| 1 | a step did not run: PixInsight open, grading failed, no `_selected`, WBPP wrote no masters |
| 2 | bad arguments or input |

## Repeating it

Every step skips work that is done:

- master flats that exist and are newer than their flats are kept;
- subs already copied are not copied again;
- WBPP runs only if its input files or settings changed;
- the linear steps run only if the masters or settings changed.

After a new night, the same command builds that night's flats, copies its
subs and stacks everything again.

## What it leaves alone

Raw subs and flats are never changed or deleted. `--clean` deletes only
`calibrated`, `registered` and WBPP's staging folder inside `<out>\wbpp`, and
only when WBPP and the linear steps both finished clean.

Sharpening, noise reduction, stretching, palette work and combining stars
with the nebula are not automated.

## Tests

```
python -m pytest pipeline
```

The four tools are replaced by stand-ins that record their arguments.
