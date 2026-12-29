<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# pi-filter-width

A PixInsight script that measures the bandwidth of narrowband filters
(H-alpha, OIII, SII) from light subs you already have. The result is the
wavelength and bandwidth to enter in the narrowband mode of
SpectrophotometricColorCalibration (SPCC).

It runs inside PixInsight and needs no other program. The subs are not
plate-solved. Tested with PixInsight 1.9.6.

## What you need

- Light subs of one target through the narrowband filters and through at least
  one of R, G, B or L, taken with the same mono camera and telescope. They can
  be from different nights. Raw or calibrated subs both work. Integrated
  masters do not, and colour (OSC) subs are left out.
- The transmission curves of your R, G, B or L filters and the QE curve of
  your sensor. PixInsight ships curves for many filter sets and sensors, the
  same lists SPCC shows. For a set that is not in the list, see
  [Filters that are not in the list](#filters-that-are-not-in-the-list).
- `FILTER` and `EXPTIME` keywords in the subs. N.I.N.A., SGP, APT and ASIAIR
  write them.

## Install

The script is one file,
[`NarrowbandFilterWidth.js`](NarrowbandFilterWidth.js). The rest of this
repository, Python included, is not needed.

1. Open
   [`NarrowbandFilterWidth.js`](https://github.com/avleen/astro-tools/blob/main/pi-filter-width/NarrowbandFilterWidth.js)
   on GitHub and press **Download raw file**.
2. Put the file in a folder of its own, for example
   `C:\PixInsight scripts\NarrowbandFilterWidth`.
3. In PixInsight: **Script → Feature Scripts... → Add**, choose that folder,
   then press **Done**.

The script then appears as **Script → Utilities → NarrowbandFilterWidth**.

To run it once without installing: **Script → Execute Script File...** and
choose `NarrowbandFilterWidth.js`.

To update, replace the file with the new one.

## Use

1. Run the script.
2. Press **Add Folder** and choose the folder that holds the target's subs.
   Folders inside it are searched too. **Add Files** adds single files.
   Flats, darks and masters in the folder are left out.
3. Check the **Filter** column. It shows what the script made of each sub's
   `FILTER` keyword: `H`, `Ha`, `H-alpha`, `O`, `OIII`, `O3`, `S`, `SII`, `S2`,
   `L`, `Lum`, `R`, `G`, `B` and similar are recognized. If the column is empty
   for some subs, select one of those rows, choose the filter next to
   **Selected rows are filter** and press **Set**. Every sub with the same
   keyword is set.
4. Choose your **Red**, **Green** and **Blue** filter and the **Camera**, as you
   would in SPCC. Choosing a red filter selects the green and blue filters of
   the same set. Leave **Luminance filter** at "(not used)" unless you shot L
   and its curve is in the list.
5. Press **Measure**. The Process Console shows progress, about 10 seconds a
   sub. The line under the list says how many subs will be measured: by
   default the two highest subs per filter and night, over up to four nights.
6. Read the result window:

```
Bandwidths for SPCC (narrowband filters working mode):
  H-alpha  wavelength 656.3 nm   bandwidth 3.3 nm   (one estimate)
  OIII     wavelength 500.7 nm   bandwidth 4.1 nm   (4.0 to 4.1 nm in 2 estimates)
  SII      wavelength 671.6 nm   bandwidth 4.6 nm   (one estimate)

field Heart Nebula
  star colour: 5622 K blackbody, from the broadband filters (they agree to 0.03 mag)
  filter   against  nights       stars   flux ratio   width
  H-alpha  R        same (1)      5869   1/34.7       3.30 nm
  OIII     G        different     4410   1/21.9       4.12 nm
  OIII     B        different     4398   1/27.1       4.02 nm
  SII      R        same (2)      5012   1/26.4       4.62 nm
```

7. In SPCC, tick **Narrowband filters working mode** and enter the wavelength
   and bandwidth of the filter in each channel. For SHO that is SII in red,
   H-alpha in green and OIII in blue.

The script reads the subs and changes nothing on disk. It remembers the filter
and camera choices.

## Options

| Option | Default | Meaning |
|---|---|---|
| Subs per night | 2 | Subs measured per filter and night: the highest in the sky. |
| Nights | 4 | Nights used per filter. Nights with both a narrowband and a broadband filter come first, then the most recent. |
| Lowest altitude | 35 | Subs below this altitude (degrees) are not measured. Subs with no altitude or airmass keyword are kept. |
| Star temperature | 0 | 0 measures the colour of the field's stars from the ratios between the broadband filters. With one broadband filter it can't be measured and 5750 K is used. A value here is used as given. |
| Curves from a file | empty | A text file of filter curves, used in place of the Red, Green and Blue lists. |

## Filters that are not in the list

- Add the curves to PixInsight's filter list, where SPCC can use them too.
  PixInsight's **Script → Utilities → FilterGenerator** makes a curve from a
  picture of the maker's transmission chart, and the **FilterManager** process
  merges curves from an XSPD or CSV file. The script lists the filter set
  PixInsight has in use, the same one SPCC shows, so the new filters appear in
  its lists.
- Give a text file under **Curves from a file**, with one line per wavelength:
  `wavelength,R,G,B` or `wavelength,R,G,B,L`. Wavelengths are in nm.
  Transmission is 0 to 1 or 0 to 100. Lines that start with `#` and a header
  line are skipped. [`../linear/touptek-lrgb.txt`](../linear/touptek-lrgb.txt)
  is an example.

## What the messages mean

- **left out, its stars don't match the other subs of this field**: the sub
  shows a different part of the sky, or is trailed too much to find stars.
- **left out, it misses stars the other subs have (cloud or trailing)**: the
  sub found less than 90 % of the stars that the best sub of the same filter
  found.
- **the broadband filters disagree by more than 0.05 mag**: no single star
  colour fits the ratios between R, G and B. A broadband sub was taken through
  cloud, or the filter or camera chosen is not the one used. That field's
  numbers count only for a filter that no other field measured, and are marked
  "in doubt".
- **not used: a same-night estimate exists**: within a field, comparisons of
  two subs from the same night are used alone when there are any. Sky
  transparency differs between nights.
- **only H, O here: a narrowband and a broadband filter with a curve are both
  needed**: the target has no broadband subs, or no curve was chosen for the
  broadband filters it has.

## What the number is

The bandwidth is the area under the filter's transmission curve, in nm: the
width of a filter with 100 % transmission that passes the same light. A filter
sold as "3 nm" (full width at half maximum) with 90 % peak transmission
measures about 2.7 to 3 nm, depending on the shape of its edges.

SPCC's narrowband mode models each filter as a box of the given width, so this
is the number it asks for.

In a test with SPCC in PixInsight 1.9.6, changing the H-alpha bandwidth from
3.5 to 7 nm changed the white balance factors by under 1 %: SPCC fits the
factors to the stars, and the star fit and the white reference both scale with
the width. The width matters more for how strong one emission line comes out
against another after calibration. See
[filterwidth](../filterwidth#what-the-bandwidth-changes-in-spcc).

## Method

1. PixInsight's StarDetector finds the stars in each chosen sub. The script
   measures each star in a round aperture of twice the sub's FWHM (at least
   4 px radius), with the median of a ring around it as the background.
2. The sub with the most stars becomes the field's star list. Every other sub
   is matched to it by the pattern of its brightest stars (shift and any
   rotation, so subs from both sides of a meridian flip work), then star by
   star. Saturated stars and stars with a neighbour inside the aperture are
   dropped.
3. For two subs, the flux ratio is the median over the stars both subs
   measured, cut at the brightness where either sub stops finding at least
   80 % of them. This keeps a shallow sub from biasing the ratio with only
   the stars that happen to be bright in its filter.
4. Subs of one filter are compared with each other first. A sub more than 3 %
   below the best one counts as taken through cloud and is used only when its
   night has no better one.
5. The ratios between the broadband filters give the star colour, as a
   blackbody temperature.
6. For each narrowband filter and each broadband filter that passes its line:

```
width = (narrowband flux / broadband flux)
        × ∫ B(λ,T) · T_filter(λ) · QE(λ) · A(λ, airmass) dλ
        ÷ ( B(λ_line,T) · QE(λ_line) · A(λ_line, airmass) )
```

   `B` is the blackbody photon spectrum, `A` the atmosphere's transmission
   (Rayleigh, aerosol and ozone terms) at the sub's airmass.

## Accuracy

- The script and the Python tool [filterwidth](../filterwidth), which finds
  the same stars through a plate solution and a star catalogue, were run on
  the same 72 subs of two targets. Every width agreed within 2 %.
- The broadband curve sets the scale. A maker's published curve that is 3 %
  too high makes every width 3 % too high.
- Stars have an H-alpha absorption line. Through a 3.5 nm H-alpha filter,
  sun-like stars are about 7 % fainter than a blackbody, so H-alpha reads about
  7 % narrow. OIII and SII are within 2 %.
- Raw subs carry vignetting. It affects both filters alike when the subs are
  framed alike. For subs with different framing, use calibrated subs.

## Limits

- Mono cameras only.
- All subs of a field must overlap: the script matches star patterns inside
  one frame and does not build mosaics. Panels of a mosaic count as separate
  fields when the `OBJCTRA`/`OBJCTDEC` keywords tell them apart.
- Subs taken with different `GAIN` values are compared only when they have an
  `EGAIN` keyword.
- Subs from different telescopes or cameras are not matched with each other:
  the star match expects the same image scale.

## Tests

Neither check opens the dialog on screen.

- The measuring code runs outside PixInsight on made-up star lists, when
  [Node.js](https://nodejs.org) is installed: star matching under shift and
  rotation, flux ratios, the width calculation, the choice of subs.

```
python -m pytest -q pi-filter-width
```

- The whole script runs in PixInsight without its dialog when it is started
  with a job file. With `"dialog": true` in the job it also builds both
  windows and calls the buttons' handlers. The job file is described in the
  comment above `nfw_batch` in the script.

```
PixInsight.exe -n --automation-mode --force-exit -r=C:/astro-tools/pi-filter-width/NarrowbandFilterWidth.js,job=C:/Temp/job.json
```
