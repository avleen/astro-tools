<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# pi-solve-all

A PixInsight script that plate-solves many open image windows, one after
another, with PixInsight's own ImageSolver engine.

Example: you have 30 open masters and SPFC, MGC or AstrometricRegistration
needs each of them solved. Instead of running ImageSolver on each window, run
the script and press Solve.

Needs PixInsight 1.9.6 or newer (ImageSolver 6.6.2 or newer).

## Install

In PixInsight: **Script → Feature Scripts... → Add**, and choose this folder
(for example `C:\astro-tools\pi-solve-all`). The script then appears as
**Script → Utilities → SolveAllWindows**.

To run it once without installing: **Script → Execute Script File...** and
choose `SolveAllWindows.js`.

## Use

1. Open the images.
2. Run the script.
3. Untick any windows to leave out. All are ticked to start with. The
   **Solved** column shows which windows already have a solution. **All**,
   **None** and **Invert** change every tick at once; **Unsolved** ticks only
   the windows with no solution yet.
4. To write the solution into the files, tick **Save each solved window to
   its XISF file**. It is off to start with.
5. Press **Solve**.

## What it does

- Solves one window, then the next, in the order listed. Nothing runs in
  parallel.
- Uses the settings last used in **Script → Astrometry → ImageSolver**
  (catalog, distortion correction, blind solver mode and so on). To change
  them, run ImageSolver once on one image with the settings you want. The
  options that make extra images or files (star maps, distortion maps,
  distortion models) are always off here.
- Takes the starting coordinates and image scale from each image's own header
  (`RA`, `DEC`, `FOCALLEN`, `XPIXSZ`, or an existing solution). If an image
  has none and ImageSolver's blind solver is on Automatic, it solves blind.
- Never opens a dialog in the middle of the run. A window that can't be solved
  is listed as failed with the reason, and the run goes on.
- Prints `* [7/30] <window>` in the Process Console before each window, with
  the solver's own output below it. The summary at the end gives each solved
  window's centre and scale, and any failures.
- Gives each window its own undo step.
- Stops when you press the console's abort button.

## Where the solution goes

The solver writes the solution to the window in the form PixInsight's tools
read: the XISF astrometric solution properties (with the distortion model)
plus the basic WCS header keywords. SPCC, SPFC, MGC, AnnotateImage and
AstrometricRegistration all use it.

It is in memory until the window is saved. Only XISF files can hold the full
solution.

- **Save** option off: nothing is written to disk. Save the windows yourself
  when you want to.
- **Save** option on: each solved window that was opened from an `.xisf` file
  is saved over that file. The file gets the window as it is now, including
  any other changes made since it was opened. Windows with no file, or with a
  FITS or other file, are solved but not saved, and are listed in the summary.

## How it calls the solver

Since ImageSolver 6.6.2 the solver is a PJSR library. This is the supported
way to use it from another script:

```js
#engine v8
#define TITLE           "MyScript"
#define SETTINGS_MODULE "ImageSolver"
#include <pjsr/astrometry/ImageSolverEngine.js>

let engine = new ImageSolver;
engine.interactive = false;
engine.initialize( window, false );
engine.solveImage( window );   // throws if it can't solve
```

Older scripts included `src/scripts/AdP/ImageSolver.js` or
`src/scripts/ImageSolver/ImageSolver.js` with `USE_SOLVER_LIBRARY` defined.
The first is the old 6.3 solver; neither is needed now.

## Without a script

ImageSolver itself can solve a list of files: untick **Active window** in its
dialog and add the files. It writes each result as a new `_ast.xisf` file
rather than changing the open windows.
