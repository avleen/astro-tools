<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# linear

Runs the linear steps that are the same for every target, headless in
PixInsight, on the master lights [wbpp](../wbpp) wrote:

1. BlurXTerminator, correct only, on every master.
2. Narrowband masters (H, O, S): ChannelCombination into SHO, or HOO when
   there is no S master; SPCC in narrowband mode; StarXTerminator for the
   starless image.
3. Broadband masters (R, G, B): ChannelCombination into RGB; SPCC with the
   filter and sensor curves; StarXTerminator for the stars.
4. A stretched JPEG preview of every output. The XISF files stay linear.

`linear.py` reads the masters, writes a job file and starts PixInsight with
`linear.js`, which does the work and records each step.

## Install

Same as the rest of [astro-tools](../README.md). It uses code in
`../subselect` and `../wbpp`, so keep the folders side by side. PixInsight
needs the BlurXTerminator and StarXTerminator modules, and the Gaia DR3/SP
database set up for SPCC. PixInsight is found the same way as in
[wbpp](../wbpp#install).

## Use

```
# show the plan; runs nothing
python linear\linear.py "D:\Stacking\Heart" -n

# run; output goes to "D:\Stacking\Heart\linear"
python linear\linear.py "D:\Stacking\Heart"

# another output folder, and a name in front of every file
python linear\linear.py "D:\Stacking\Heart" --out "D:\Astro\Heart" --name Heart

# master files instead of a WBPP folder
python linear\linear.py "D:\Stacking\Heart\master\masterLight_*_autocrop.xisf" --out "D:\Astro\Heart"

# 7 nm filters, HOO although there is an S master, Astronomik RGB curves
python linear\linear.py "D:\Stacking\Heart" --palette HOO --bandwidth H=7 O=7 --rgb-filters "Astronomik Deep Sky"
```

| option | |
|---|---|
| `paths` | WBPP's output folder, or master light files |
| `--out DIR` | output folder. Default: `<folder>\linear`. Needed when the input is files |
| `--name NAME` | text in front of every output name: `--name Heart` gives `Heart_SHO.xisf` |
| `--palette` | `auto` (default: SHO with an S master, else HOO), `SHO`, `HOO`, `none` |
| `--no-autocrop` | use the uncropped masters of a WBPP folder |
| `--bandwidth F=NM ...` | narrowband filter widths for SPCC in nm. Default `H=3.5 O=4.5 S=4.5` |
| `--rgb-filters FILE\|NAME` | R, G, B filter curves for SPCC. Default: `touptek-lrgb.txt` |
| `--qe NAME` | sensor QE curve in PixInsight's library. Default `Sony IMX411/455/461/533/571` |
| `--preview-scale N` | previews are 1/N size. Default 4 |
| `--allow-running` | run even if PixInsight is already open |
| `--force` | run even if the output is up to date |
| `--pixinsight PATH` | the PixInsight program |
| `-n`, `--dry-run` | show the plan and the command |

## Input

Given a folder, it takes `masterLight*_autocrop.xisf` from `<folder>\master`.
WBPP crops every master of a run to the same area, so they have the same size
and combine. With no autocrop masters in the folder, or with `--no-autocrop`,
it takes the uncropped ones.

The filter comes from each master's `FILTER` keyword: `H`, `Ha`, `O`, `OIII`,
`S`, `SII`, `L`, `R`, `G`, `B` and the usual longer names. Two masters with
the same filter stop the run. That happens when WBPP made one master per
exposure time; stack with `wbpp.py --merge-exposures`, or name the files.

The masters must be plate-solved, which WBPP does. SPCC needs the solution.

## Output

For H, O, R, G, B masters and `--name Heart`:

| file | |
|---|---|
| `Heart_H.xisf`, `Heart_O.xisf`, `Heart_R.xisf`, ... | each master after BlurXTerminator, correct only |
| `Heart_HOO.xisf` | H, O, O combined and colour-calibrated |
| `Heart_HOO_starless.xisf` | the same without stars |
| `Heart_RGB.xisf` | R, G, B combined and colour-calibrated |
| `Heart_RGB_stars.xisf` | the stars of the RGB image on a black background |
| `preview\*.jpg` | one stretched preview per file above |
| `Heart_SHO_spcc.txt`, `Heart_RGB_spcc.txt` | SPCC's own console report for that image: stars found and fitted, white balance factors |
| `linear.log` | the steps with times; the SPCC lines end with the white balance factors |
| `linear-run.json` | what the run used and wrote; a second run compares against it |

An L master is corrected and written, and not combined with anything.

PixInsight writes into `<out>\_tmp`. A file is moved into place when its step
has succeeded, so a failed step never leaves a half-written file under the
final name.

```
  ok        19 s  H: BlurXTerminator, correct only: 6078 x 4026
  ok        18 s  O: BlurXTerminator, correct only: 6078 x 4026
  ok         1 s  Heart_HOO: combine H, O, O
  ok         7 s  Heart_HOO: SPCC narrowband 656.3/500.7/500.7 nm, 3.5/4.5/4.5 nm wide
  ok        12 s  Heart_HOO: remove stars
  wrote Heart_HOO.xisf: 6078 x 4026, median 10.1 / 10.0 / 10.0 ADU
```

Five 24 MP masters take about 2.5 minutes with a GPU.

| exit code | meaning |
|---|---|
| 0 | every step ran, or the output was up to date |
| 3 | some steps failed; the files of the other steps were written |
| 1 | PixInsight was already open, did not run, or wrote nothing |
| 2 | bad arguments or input, or PixInsight not found |

A step that fails stops its own chain only. If SPCC fails on the RGB image,
the corrected masters and the narrowband images are still written.

## Settings

| step | settings |
|---|---|
| BlurXTerminator | `correct_only` on; the rest at the module's defaults |
| ChannelCombination | RGB colour space. SHO is R = S, G = H, B = O. HOO is R = H, G = O, B = O |
| SPCC, narrowband | narrowband mode; wavelengths 656.3 (H), 500.7 (O), 671.6 nm (S); widths from `--bandwidth`; white reference Photon Flux; QE curve from `--qe`; background neutralization on |
| SPCC, RGB | filter curves from `--rgb-filters`; QE curve from `--qe`; white reference Average Spiral Galaxy; background neutralization on |
| StarXTerminator | unscreen off. Narrowband: stars removed. RGB: stars image kept |
| previews | black point 2.8 sigma under the background, background at 0.25; one stretch per channel for narrowband, one for all channels for RGB |

Sharpening, noise reduction, stretching and palette work are not done here.

### Filter curves

`--rgb-filters` takes a file or a name.

- A file has one line per wavelength: `wavelength,R,G,B`, with wavelength
  in nm and transmission from 0 to 1. Lines starting with `#` and a header
  line are skipped.
- A name selects three curves from PixInsight's `library\filters.xspd`:
  `--rgb-filters "Astronomik Deep Sky"` uses `Astronomik Deep Sky R`, `... G`
  and `... B`. The names are the ones in SPCC's filter lists.

`touptek-lrgb.txt` holds the ToupTek LRGB set, which PixInsight's library does
not have. The curves were read off the maker's published transmission chart,
which is about 1 px per nm, so the edges are good to about 2 nm. The 50%
points are R 590–703, G 498–583 and B 399–517 nm.

The default widths, `H=3.5 O=4.5 S=4.5`, are those of one ToupTek 36 mm
narrowband set, estimated from star fluxes. Set `--bandwidth` for other
filters.

### PixInsight must be closed

SPCC reads the Gaia DR3/SP database, which PixInsight configures per instance
slot. A run started while PixInsight is open gets slot 2, where the database
is usually not set up. `linear.py` checks for a running PixInsight and stops.
`--allow-running` skips the check; see
[wbpp](../wbpp#pixinsights-own-settings) for setting up slot 2.

## Tests

```
python -m pytest linear
```

PixInsight is not needed: the tests replace it with a stand-in that writes
the files `linear.js` would.
