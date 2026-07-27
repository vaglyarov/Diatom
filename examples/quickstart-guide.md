# Diatom quickstart

Ten minutes from opening a file to your first optimized structure.
Run `install.sh` first if you haven't — see the [README](../README.md).

## What you'll solve

A classic bridge problem: a 120 × 40 × 40 mm design volume, standing on
two supports at its ends, pressed down by a load in the middle of its
top face. The optimizer carves away material until only the strongest
30 % remains — and what remains looks remarkably like an arch bridge,
because that *is* the strongest shape for this situation.

## Steps

1. **Open `examples/quickstart.3dm` in Rhino 8.**
   You'll see three kinds of geometry on sub-layers of "Diatom":
   - **Domain** (gray box) — the space the structure may occupy
   - **Supports** (green pads) — where it stands; these regions are fixed
   - **Loads** (red pad) — where force is applied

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
   iterations. On an M-chip Mac this example takes about a minute.

5. **Read the result.**
   When the run finishes, the DiatomResult component shows the final
   mesh in the viewport. Try:
   - the **display_threshold** slider — re-cut the result denser/lighter
   - the **display_mode** value list — smooth mesh, raw voxels, or points
   - the graphs — compliance and volume converging per iteration

6. **Make it yours.**
   Right-click the three Brep containers on the far left of the canvas
   ("Set one Brep" / "Set Multiple Breps") and pick your own geometry
   from any Rhino file: one closed volume as domain, any number of
   support and load regions. Set the force direction and magnitude with
   the vector components feeding DiatomLoads, tune `voxel_size` (smaller
   = finer = slower), and toggle `run` again.

## Things to know

- **Voxel size is in model units.** The example uses 2 mm voxels on a
  120 mm domain — about 24,000 cells, a good speed/detail tradeoff for
  a first run. Halving the voxel size makes the solve ~8× slower.
- **`rmin` is a minimum member size, also in model units.** It is the
  thinnest feature the optimizer is allowed to produce, and the example
  ships at 3 mm. Keep it comfortably larger than one voxel: below that
  the smoothing filter switches off entirely and the result breaks up
  into checkerboard speckle. Roughly 1.5 to 3 voxels' worth is the
  useful band, so if you make the voxels much bigger, raise `rmin` to
  match. The solver warns you in its `status` panel if the two are out
  of step, rather than letting you find out from the mesh.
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
