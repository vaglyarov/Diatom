# Diatom quickstart

Ten minutes from opening a file to your first optimized structure.
Run `install.sh` first if you haven't — see the [README](../README.md).

## What you'll solve

The classic long cantilever: an 80 × 20 × 40 mm design volume anchored
along one end and loaded at the other, at the textbook 2:1 span-to-depth
proportion. The optimizer carves away material until only the strongest
18 % remains, and what's left is a recognisable cantilever truss — a deep
chord running back to the anchored face, with bracing beneath it and a
large open void through the middle.

It has been set up to double as a tour of what Diatom accepts as
boundary conditions, rather than using one geometry type throughout.
Nothing here is a solid box:

| Role     | Geometry                                          | Becomes                       |
| -------- | ------------------------------------------------- | ----------------------------- |
| Domain   | one closed Brep, 80 × 20 × 40 mm                  | the design volume             |
| Supports | **two open surfaces**, along the top and bottom edges of the fixed end face | two 1-voxel-thick shells, 13 cells each |
| Load 1   | **a single point** at the free end, mid-height     | exactly 1 cell                |
| Load 2   | **a line** near the fixed end, low down            | a 1-voxel-wide line, 7 cells  |

Both loads push straight down with a vector of magnitude 1, and that is
where the second lesson hides. Each region carries its **full** vector,
so the line spreads 1 unit across its 7 cells — 0.14 each — while the
point puts its entire unit on one cell. The point load is therefore seven
times more concentrated than the line, and you can watch material gather
around it in the first few iterations. Two regions, 2 units total. The
[force accounting section of the README](../README.md#basic-usage) covers
the rules in full.

## Steps

1. **Open `examples/quickstart.3dm` in Rhino 8.**
   You'll see three kinds of geometry on sub-layers of "Diatom":
   - **Domain** (gray box) — the space the structure may occupy
   - **Supports** (two thin strips along the top and bottom edges of one
     end face) — where it is anchored; every voxel they touch is fully
     fixed
   - **Loads** (a point at the free end, and a short line near the fixed
     end) — where force is applied

2. **Open the Grasshopper definition.**
   In Rhino, type `Grasshopper` and press Enter. In the Grasshopper
   window: File → Open → the `Diatom.gh` file in the Diatom folder.
   The canvas opens with every component already wired, and the three
   geometry containers on the left automatically pick up the domain,
   supports, and loads from the open Rhino file.

3. **Check what the solver will actually see.**
   Find the Button wired to the DiatomModel's `voxelize` input and click
   it once. After a few seconds the viewport fills in with the voxelized
   setup: red crosses where the model is held fixed, blue arrows where
   the load pushes, a grey cloud of the active design cells, and a single
   green cube at the corner of the bounding box showing how big one voxel
   actually is. Nothing is drawn until you press it, and nothing keeps
   running afterwards.

   This is the quickest way to see the geometry rules at work: the two
   support surfaces come back as single-voxel shells of 13 cells each,
   the line load as a single-voxel row of 7 arrows, and the point load as
   exactly one arrow.
   The domain cloud is drawn from a thinned sample rather than every
   cell, so expect gaps in it — the counts in the readout are the honest
   number.

   Worth doing whenever you change geometry or the voxel size. It is how
   you catch a support that misses the domain, or a grid too coarse to
   resolve a detail you care about, before spending a minute on a solve.
   The component's eye icon hides and shows the markers, and moving any
   geometry clears them until you press the button again.

4. **Start the solve.**
   Find the toggle wired to the DiatomSolver's `run` input (top of the
   canvas, near the solver) and double-click it to set it to `True`.
   The solve runs in a separate process — Rhino stays responsive. Watch
   the viewport: the Live Preview shows the design evolving every few
   iterations. On an M-chip Mac this example runs at roughly 1.5 s per
   iteration and settles on its own after about 256 of them — call it
   six and a half minutes — comfortably inside the 300-iteration cap.

   The `status` panel tracks it live: current iteration, the objective
   and how much it moved this step (`ΔObj`), the design `change`, how
   long the last iteration took, and a rough ETA. The ETA is worked out
   from `maxloop`, so treat it as an upper bound — the solver stops on
   its own once the topology stops shifting, which is usually much
   sooner.

5. **Read the result.**
   When the run finishes, the DiatomResult component shows the final
   mesh in the viewport. Try:
   - the **display_threshold** slider — re-cut the result denser/lighter
   - the **display_mode** value list — smooth mesh, raw voxels, or points
   - the graphs — compliance and volume converging per iteration

6. **Make it yours.**
   Right-click the geometry containers on the far left of the canvas and
   pick your own geometry from any Rhino file: one closed volume as
   domain, and any mix of points, curves, surfaces or solids as support
   and load regions. You do not have to match the types the example
   uses — swap the point load for a surface, or the support strips for a
   solid block, and Diatom picks the right rule from the geometry
   itself. Set the force direction and magnitude with the vector
   components feeding DiatomLoads, tune `voxel_size` (smaller = finer =
   slower), and toggle `run` again.

## Things to know

- **Voxel size is in model units.** The example uses 1.5 mm voxels on an
  80 mm domain — a 53 × 13 × 27 grid, 18,603 design cells, a good
  speed/detail tradeoff for a first run. Halving the voxel size makes the
  solve ~8× slower.
- **One item is one region, and its type decides the shape.** A point
  becomes 1 voxel, a curve a 1-voxel-wide line, a surface a 1-voxel-thick
  shell, and a *closed* solid its whole filled interior. If you want only
  the skin of a closed shape, feed its faces in separately.
- **Each load region carries its full force vector.** Twenty separate
  points at magnitude 1 apply 20 units in total; one curve at magnitude 1
  applies 1 unit spread along it. A point *cloud* is a single item, so it
  shares one unit across all its points. The DiatomLoads panel prints the
  total so you can check it at a glance.
- **`rmin` is a minimum member size, also in model units.** It is the
  thinnest feature the optimizer is allowed to produce. The example
  ships at `rmin = 0`, which is the **auto** setting: the filter follows
  the grid at 1.5 voxels, working out to 2.2 model units here. That is a
  perfectly valid choice and not a mistake — the only catch is that
  changing `voxel_size` then changes the *structure* you get, not just
  how finely it is resolved. Set an explicit `rmin` in model units when
  you want a result that holds its shape across resolutions. Either way,
  keep the radius comfortably above one voxel: below that the smoothing
  filter switches off entirely and the result breaks up into checkerboard
  speckle. Roughly 1.5 to 3 voxels' worth is the useful band.
- **The example enforces Y symmetry.** The Configurator's `symmetry`
  option is set to `y`, which mirrors the design about the domain's mid
  plane. It halves the search the optimizer has to do and keeps the
  result tidy; set it to `none` if you want to see what it finds
  unconstrained.
- **Solves resume.** If you close Rhino mid-run, the external solver
  keeps going; reopening the file and setting `run` to True reattaches.
- **Results land in `~/Diatom_runs`** (changeable via the
  DiatomEnvironment component) — each run folder holds the config, the
  result mesh as STL, and the GIF if you enabled it.
- **The GIF Export component** records the evolving design as an
  animated GIF — enable its toggle before starting a run.
- **Building from scratch?** If you accepted the installer's offer to add
  the **Diatom tab** to the Grasshopper ribbon, you don't need `Diatom.gh`
  at all — drop the components straight from the tab (grouped
  `Setup → Model → Solve → Output`) and wire them yourself. `Diatom.gh`
  is just the pre-wired version of the same components.
