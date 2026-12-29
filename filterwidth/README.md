<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# filterwidth

Measures the bandwidth of narrowband filters (Ha, OIII, SII) from your own
light subs, and prints the wavelength and bandwidth to enter in the
narrowband mode of PixInsight's SpectrophotometricColorCalibration (SPCC).

A star gives a signal through a filter in proportion to the area under the
filter's transmission curve. The script measures the same stars through the
narrowband filter and through a broadband filter (R, G, B or L) whose curve is
known. The flux ratio then gives the area under the narrowband curve in nm.
That area is the width of a filter with 100 % transmission that passes the
same starlight, which is how SPCC describes a narrowband filter.

[pi-filter-width](../pi-filter-width) is the same measurement as a PixInsight
script with a dialog. It needs no Python or ASTAP.

## What you need

- Light subs of one field through the narrowband filter and through at least
  one broadband filter, with the same camera and telescope. Ha and SII need R
  or L. OIII needs G, B or L. 60 s broadband subs are enough.
- Raw or calibrated subs. Integrated masters don't work: stacking normalizes
  their scale.
- A mono camera.
- The transmission curves of the broadband filters and the camera's QE curve:
  from PixInsight's library (the same names SPCC shows), or from text files.
- [ASTAP](https://www.hnsky.org/astap.htm) with its H18 or H17 star database.

## Install

Same as the rest of [astro-tools](../README.md). It uses code in
`../subselect`, `../subdepth`, `../linear` and `../wbpp`, so keep the folders
side by side. ASTAP is found the same way as in
[subdepth](../subdepth#install), PixInsight the same way as in
[wbpp](../wbpp#install). PixInsight is not started; only its `library` folder
is read.

## Use

```
# which filter sets and QE curves PixInsight's library has
python filterwidth\filterwidth.py --list
python filterwidth\filterwidth.py --list astronomik

# show which subs would be measured; measures nothing
python filterwidth\filterwidth.py "D:\Astro\Heart Nebula" --filters "Astronomik Deep Sky" -n

# measure
python filterwidth\filterwidth.py "D:\Astro\Heart Nebula" --filters "Astronomik Deep Sky"

# two targets, another camera, one line per sub and per comparison
python filterwidth\filterwidth.py "D:\Astro\Heart Nebula" "D:\Astro\Veil" --filters Baader --qe "Sony IMX183" -v

# filter curves from a file, and an L filter from the library
python filterwidth\filterwidth.py "D:\Astro\Heart Nebula" --filters my-filters.txt --l-filter "Astronomik UV-IR Block L-2"
```

Give it folders (searched to any depth), files or wildcards. Two subs per
field, filter and night are measured, over up to four nights, so a target
with hundreds of subs takes a few minutes. Results are cached per sub; a
second run is quick.

| option | |
|---|---|
| `paths` | folders, files or wildcards of light subs (XISF or FITS) |
| `--filters NAME\|FILE` | your R, G, B filters: a set in PixInsight's library (curves `NAME R`, `NAME G`, `NAME B`), or a text file |
| `--l-filter NAME` | your L filter, by its name in PixInsight's library |
| `--qe NAME\|FILE` | camera QE curve: a name in PixInsight's library, or a text file. Default `Sony IMX411/455/461/533/571` |
| `--list [TEXT]` | list the filter sets, L filters and QE curves in PixInsight's library, optionally only names with TEXT |
| `--map NAME=F` | treat FILTER keyword NAME as F (one of `H O S L R G B`). Repeatable. `Ha`, `OIII`, `SII`, `Lum`, `Red` and the like are known |
| `--per-night N` | subs measured per field, filter and night. Default 2 |
| `--nights N` | nights used per field and filter. Default 4 |
| `--all` | measure every sub |
| `--min-alt DEG` | ignore subs below this altitude. Default 35 |
| `--temperature K` | star colour temperature, instead of fitting it |
| `--astap DIR` | ASTAP folder (`astap_cli` and the star database) |
| `--pixinsight EXE` | PixInsight program, to find its library folder |
| `--library DIR` | PixInsight's `library` folder itself |
| `-j N` | parallel workers. Default 4 |
| `-v` | one line per measured sub and per pair of subs |
| `-n` | show which subs would be measured, and stop |

Exit code: 0 with at least one bandwidth, 1 with none, 2 for bad arguments.

### Curve files

A text file with one line per wavelength, separated by commas, semicolons or
spaces. Lines that don't start with a number are skipped. Transmission is 0
to 1 or 0 to 100.

| columns | use |
|---|---|
| `wavelength,R,G,B` | `--filters` |
| `wavelength,R,G,B,L` | `--filters`, with the L filter |
| `wavelength,QE` | `--qe` |

[`../linear/touptek-lrgb.txt`](../linear/touptek-lrgb.txt) is an example.

## Output

```
filters: R Astronomik Deep Sky R, G Astronomik Deep Sky G, B Astronomik Deep Sky B; QE Sony IMX411/455/461/533/571
32 of 412 subs to measure:
  field Heart Nebula
    H: 2026-01-03 x2, 2026-01-04 x2, 2026-01-09 x2, 2026-01-10 x2
    O: 2026-01-04 x2, 2026-01-09 x2, 2026-01-10 x2
    S: 2026-01-03 x2, 2026-01-04 x2, 2026-01-09 x2
    R: 2026-01-03 x2, 2026-01-04 x2
    G: 2026-01-03 x2, 2026-01-04 x2
    B: 2026-01-03 x2, 2026-01-04 x2

field Heart Nebula
  star colour: 5,620 K blackbody, from the broadband filters (they agree to 0.03 mag)
  filter   against  nights       stars   flux ratio   width
  H-alpha  R        same (2)      5869   1/34.8       3.30 nm
  OIII     G        same (1)      7920   1/21.2       4.12 nm
  OIII     B        same (1)      6497   1/22.1       4.02 nm
  SII      R        same (2)      7229   1/26.3       4.62 nm

Bandwidths for SPCC (narrowband filters working mode):
  H-alpha  wavelength 656.3 nm   bandwidth 3.3 nm   (one estimate)
  OIII     wavelength 500.7 nm   bandwidth 4.1 nm   (4.0 to 4.1 nm in 2 estimates)
  SII      wavelength 671.6 nm   bandwidth 4.6 nm   (one estimate)
  with linear.py: --bandwidth H=3.3 O=4.1 S=4.6
```

- `against` is the broadband filter the narrowband filter was compared with.
- `nights`: `same (2)` means both filters were shot under a clear sky on two
  nights, and the width is the median of those. `different` means the
  clearest narrowband sub was compared with the clearest broadband sub of
  another night.
- `stars` is the number of catalogue stars measured in both subs.
- `flux ratio` is the median narrowband signal over broadband signal, per
  second, for those stars.

### In SPCC

Tick **Narrowband filters working mode** and enter the wavelength and
bandwidth of the filter that is in each channel. For an SHO image: red is
SII, green is H-alpha, blue is OIII. For HOO: red is H-alpha, green and blue
are OIII. With [linear](../linear), pass the last line of the output.

## What the bandwidth changes in SPCC

Little. In PixInsight 1.9.6, on an HOO image, changing the H-alpha bandwidth
from 3.5 to 7 nm changed SPCC's white balance factor from 0.5548 to 0.5508,
with "Optimize for stars" off and on. SPCC measures the stars in the image
and predicts their flux through a filter of the width entered; the same width
is used for the white reference, so it cancels. The measured value is the
right one to enter, and a nominal value gives nearly the same image.

The widths matter for what SPCC's result means. SPCC balances the channels on
starlight, which fills the whole passband. An emission line is passed at the
filter's peak transmission whatever the width. After SPCC, the line through
the narrower filter is therefore too bright by the ratio of the widths: with
H-alpha at 3.3 nm and OIII at 4.1 nm, H-alpha is 24 % brighter against OIII
than the photon fluxes of the two lines. Multiplying each channel by its
width removes that, if the filters have the same peak transmission.

The same reasoning gives a check on the widths. For an HOO image SPCC's green
factor should be (H-alpha width × QE at 656 nm) / (OIII width × QE at 501 nm),
times the difference in atmospheric extinction. On the test image that
predicts 0.57 for 3.3 and 4.1 nm, and 0.71 if both filters were 4.0 nm. SPCC
measured 0.555.

## Method

1. **Subs.** Subs are grouped by field (the target coordinates in the header,
   then the plate-solved centre), filter and night. Per field and filter, the
   nights shared with the other kind of filter come first, then the most
   recent. Per night, the subs highest in the sky are taken.
2. **Stars.** Each sub is plate-solved with ASTAP. Stars found in the sub are
   matched to ASTAP's Gaia catalogue (magnitude 9 to 16) and measured with
   aperture photometry. A star with a second catalogue star inside its
   aperture is dropped. Each star gets a key from its catalogue position, so
   the same star can be found in every sub.
3. **Clear subs.** Within one filter, each sub is compared with the sub that
   has the most stars, star by star. The median ratio, corrected for airmass,
   is the sub's transparency. A sub that lacks more than 10 % of the other
   sub's stars of middle brightness is left out: cloud over part of the frame,
   or trailing. A sub within 3 % of the best counts as clear.
4. **Ratio.** A narrowband sub and a broadband sub are compared on the stars
   that both detect completely. Stars are sorted by brightness in blocks of
   100, and only the run of blocks where the other sub has at least 80 % of
   the stars is used. This removes saturated stars at the bright end and, at
   the faint end, stars that only the deeper sub detects. Without it the
   ratio is biased towards stars that are bright in the shallower filter.
5. **Pairs.** Both filters on the same night under a clear sky is the best
   case, and such an estimate is used alone when a field has one. Otherwise
   the clearest sub of each filter is used.
6. **Star colour.** The ratios between B, G, R and L give one blackbody
   temperature for the field's stars. With one broadband filter, 5,750 K is
   assumed. If R, G and B disagree by more than 0.05 mag after the fit, the
   field is reported and counts only for a filter that no other field
   measured.
7. **Width.**

   ```
   width = (narrowband flux / broadband flux)
           × ∫ N(λ) T(λ) QE(λ) A(λ) dλ / ( N(λ₀) QE(λ₀) A(λ₀) )
   ```

   `N` is the photon spectrum of the blackbody, `T` the broadband filter
   curve, `QE` the camera curve, `A` the transmission of a standard
   atmosphere at the sub's airmass, and `λ₀` the line (656.3, 500.7 or
   671.6 nm).

## Accuracy

Estimates of one filter against different broadband filters and on different
fields agreed within 3 % in tests (H-alpha 3.30 and 3.32 nm on two fields;
OIII 4.02 to 4.12 nm against G and B on two fields). Larger errors come from
what the script is told and from what stars are:

- **Broadband curves.** The result scales with the area under the broadband
  curve. A manufacturer's curve is typical for the product, not measured on
  your filter.
- **Area, not passband.** A filter with a 4.0 nm passband and 90 % peak
  transmission measures as 3.6 nm.
- **H-alpha absorption in stars.** Stars are fainter at H-alpha than beside
  it, so a narrow H-alpha filter measures low. From the star spectra in
  PixInsight's library, for a filter of the given width:

  | star | 3.5 nm | 7 nm |
  |---|---|---|
  | F5 V | 11 % | 5 % |
  | G2 V | 7 % | 4 % |
  | K0 V | 4 % | 2 % |
  | K2 V | 3 % | 1 % |

  SPCC also calibrates on stars, so the value as measured is the one that
  matches what SPCC sees. OIII and SII are within 2 % for F5 to K5 stars.
- **Star colour.** One blackbody for all stars of the field. Real star
  spectra from PixInsight's library changed the widths by up to 3 % in tests.
- **QE curve.** Only its slope across the broadband filter matters.
- **Cloud.** Thin cloud during the only broadband sub of a filter can't be
  seen from that filter alone. It shows as broadband filters that disagree,
  and the script reports it.

## Limits

- Narrowband and broadband subs must be of the same field: centres within a
  quarter of the frame height. Mosaic panels are separate fields.
- Fewer than 40 stars in common gives no estimate.
- Dual-band and multi-band filters are not handled.
- Lines other than H-alpha, OIII and SII are not handled.

## Tests

```
python -m pytest filterwidth
```

The tests build star lists with a known filter width and check that the
script recovers it. They need neither ASTAP nor PixInsight.
