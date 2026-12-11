<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# pi-apply-to-all

A PixInsight script that applies one process icon to many open image windows,
one after another.

Example: you have a BlurXTerminator icon set to correct only, and 30 open
masters. Instead of dragging the icon onto each window, run the script, pick
the icon, and press Apply.

## Install

In PixInsight: **Script → Feature Scripts... → Add**, and choose this folder
(for example `C:\astro-tools\pi-apply-to-all`). The script then appears as
**Script → Utilities → ApplyToAllWindows**.

To run it once without installing: **Script → Execute Script File...** and
choose `ApplyToAllWindows.js`.

## Use

1. Make a process icon: set up the process, then drag its blue triangle to the
   workspace.
2. Open the images.
3. Run the script.
4. Choose the icon in the **Process icon** list. Icons from all workspaces are
   listed, each with its process name.
5. Untick any windows to leave out. All are ticked to start with. **All**,
   **None** and **Invert** change every tick at once.
6. Press **Apply**.

## What it does

- Runs the process on one window, waits for it to finish, then moves to the
  next, in the order listed. Nothing runs in parallel.
- Prints `* [7/30] <window>` in the Process Console before each window, with
  the process's own output below it, and a summary at the end.
- Gives each window its own undo step, so one bad result can be undone alone.
- Skips windows the process can't run on (for example a colour-only process
  on a mono image) and lists them in the summary, with any failures.
- Stops when you press the console's abort button.
- Remembers the last icon used.

Only main views are processed, not previews. The images are changed in memory
only; nothing is saved to disk.

## Without a script

PixInsight's ImageContainer does the same job: add the views to an
ImageContainer, drag its triangle to the workspace to make an icon, then drag
the process icon onto that icon.
