# Diatom: 3D SIMP Topology Optimization Framework for Python Integrated Into Rhino Grasshopper

Diatom is a small collection of Python scripts that allows you to perform topology optimization inside of Rhino Grasshopper. It has been designed and packaged to act like a Grasshopper plugin even though technically it is not one – it is a bunch of Python code and external packages. The primary operating system that Diatom has been designed for is macOS and the intended chip architecture is the Apple Silicon M-Chip lineup. Intel-chip Mac computers and Windows computers have not been tested, but in theory they should work. If you're looking for a way to run topology optimization in Rhino Grasshopper on Windows, check out [Millipede (unofficial download link)](https://www.creativemutation.com/millipede) and [tOpos](https://www.food4rhino.com/en/app/topos). The main idea of starting this project was to provide people using Rhino on the Mac platform with a way to generate intricate topology-optimized geometries, as currently no such options exist.

Before using Diatom, it is important to note that it is primarily a form-finding tool – not a structural analysis one. The resulting 3D forms are indeed developed through the standard SIMP topology optimization process but are not production-ready geometries. Doing industrial-grade TO requires industrial-grade commercial software, which can perform the necessary operations for ensuring that the resulting geometry could be manufactured and applied in real-world scenarios. If you need such a tool, Diatom is not the right thing for you. In that case, please refer to other commercial options such as Altair OptiStruct, Ansys Mechanical, nTop, etc. Keep in mind that such options are very limited on Mac, with Autodesk Fusion being one of the most recommended ones, although it is also aimed at earlier-stage exploration by designers rather than dedicated analysts.

**Another important note:** The author of Diatom comes from an architectural background and is NOT a programmer. This small project has been a way for the author to learn Python programming with the help of agentic AI models such as Anthropic's Fable 5, Opus 4.8, and Opus 5. The models carried out the implementation work, so you are strongly encouraged to audit the code yourself before trusting it. Full credit goes to the authors of [PyTopo3D](https://github.com/jihoonkim888/PyTopo3D), Jihoon Kim and Namwoo Kang, without whom this project would not have been possible. If you are interested in how the underlying framework works, their paper on arXiv is well worth reading: [PyTopo3D: A Python Framework for 3D SIMP-based Topology Optimization](https://arxiv.org/abs/2504.05604).

![Diatom optimizing a cantilever — material converging into a load-bearing truss](assets/hero.gif)

*An optimization run inside the [canopy example file](examples/canopy.3dm), deliberately capped at a `maxloop` of 30 iterations so the whole run fits in a short loop — 226 seconds on an M2 Pro with 16 GB of unified memory. The design domain holds 34,200 voxels in total. The final frame is the baked result coming straight out of Diatom, with no post-processing. The [canopy optimization diagram](assets/conditions.png) further down shows a **different, longer run** of the same model, at a finer resolution and with the iterations to settle properly.*

## Requirements

- **A licensed Rhino 8 with Grasshopper installed**
- **~1.5 GB of disk space** for the solver's Python environment
- **Highly recommended: An Apple-Silicon Mac** (Diatom has only been tested on M-chip Macs, although in theory it should also work on Intel Macs and Windows computers)

## Installation

1. **Download** this repository: green **Code** button → **Download ZIP**
   (or grab the ZIP from the [Releases](../../releases) page).
2. **Unzip it anywhere you like**. The installer records the location, so there is no "right place". Do keep the folder somewhere safe and don't delete it afterwards: Diatom runs from it, so the plugin stops working if it goes missing.
3. **Open the Terminal app** (⌘-space, type "Terminal"), then type `cd `, drag the unzipped Diatom folder onto the Terminal window, and press Enter. Example: `cd ~/Downloads/Diatom`. Then run:

   ```
   bash install.sh
   ```

   The installer walks you through the installation process: it sets up a Python environment manager (Miniforge, if you don't already have one), installs the solver packages group by group, and finishes with a self-test.

   `install.sh` never uses `sudo` and touches only the locations it prints, but do read through it first if you would rather be cautious.

   **On Windows**, run `install.ps1` from PowerShell in the same folder instead:

   ```
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```

   It does the same job, but be aware it has never been run on real hardware — see [Platform support](#platform-support).

4. **Try it:** open `examples/quickstart.3dm` in Rhino 8, type
   `Grasshopper`, drag the `Diatom.gh` file into the Grasshopper canvas, and follow the [quickstart guide](examples/quickstart-guide.md).

Once that runs, `examples/canopy.3dm` is a second, larger example — a building canopy to grow your own support structure inside. It ships without a definition on purpose, so you either reuse the quickstart's or wire one up from the ribbon; see the [canopy notes](examples/canopy.md).

## How a Diatom definition flows

![How a Diatom definition is wired together](assets/diatom_definition_flow.png)

```
DiatomDomain ──┐
DiatomSupports ├─→ DiatomModel ──→ DiatomSolver ──→ DiatomResult
DiatomLoads ───┘        ↑               ↑           + DiatomData
                        │               └ DiatomConfigurator
        DiatomEnvironment                       ↑
                                                ├ DiatomLivePreview
                                                └ DiatomGIFExport
```

| Component              | What it does                                                                                                                                  |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| **DiatomDomain**       | The design volume — one closed Brep/Mesh of any shape, plus optional keep-empty and keep-solid regions                                        |
| **DiatomSupports**     | Fixed/anchored regions — points, curves, surfaces or solids, mixed freely                                                                     |
| **DiatomLoads**        | Load regions — points, curves, surfaces or solids, each with a force vector (length = magnitude)                                              |
| **DiatomModel**        | Sizes the grid in model units and shows a sample voxel; press its `voxelize` button to preview the voxel model and boundary-condition markers |
| **DiatomConfigurator** | Solver settings: volume fraction, minimum member size, iterations, symmetry, baking…                                                          |
| **DiatomEnvironment**  | Optional overrides for paths and the Python used by the solver (auto-detected normally)                                                       |
| **DiatomSolver**       | Runs the optimization in an external process; cancel/reattach/reset                                                                           |
| **DiatomResult**       | Displays the result — smooth mesh, voxels, or points, with a live density threshold                                                           |
| **DiatomData**         | Convergence graphs and run statistics                                                                                                         |
| **DiatomLivePreview**  | Draws the evolving design in the Rhino viewport during the solve                                                                              |
| **DiatomGIFExport**    | Records the optimization as an animated GIF                                                                                                   |

## Gallery

![A grid of eight structures generated with Diatom, rendered in Blender](assets/gallery.png)
*A collection of geometries generated using Diatom inside of Rhino Grasshopper. All optimized geometries were first converted to SubD using the `Quadremesh` command to smoothen them out. Then follows another `Mesh` command to turn the geometry back to triangulated mesh. The results were rendered in Blender using Cycles.*

![Canopy optimization diagram](assets/conditions.png)
*The domain, boundary conditions and DiatomConfigurator settings behind a second, fuller solve of the [canopy example file](examples/canopy.3dm), shown with the geometry that came out of it. This is a finer grid than the animation at the top of the page, and it was given 256 iterations to settle rather than being cut off at 30. Note that `VOXEL_COUNT` here counts the voxels making up the **resulting geometry**, not the whole design domain — so it is not comparable to the 34,200-voxel domain figure quoted for the animation.*

## Basic Usage

Diatom is wired as a straight-through pipeline of Grasshopper components, with a few optional ones feeding into it from the side rather than sitting on the spine. Geometry goes in on the left through DiatomDomain, DiatomSupports and DiatomLoads, gets merged into a single voxel grid by DiatomModel, gets solved by DiatomSolver, and comes back out through DiatomResult and DiatomData. DiatomEnvironment, DiatomConfigurator, DiatomLivePreview and DiatomGIFExport all plug settings into that spine instead of standing on it, so leaving any of them unwired just falls back to a sensible default rather than breaking anything.

A handful of things are worth knowing before wiring your own definition:

- **There are two ways to get the components onto a canvas.** Either open `Diatom.gh`, which ships with all eleven already dropped and wired, and copy across whichever ones you need, or, if you accepted the installer's offer to add a **Diatom** tab to the Grasshopper ribbon (it copies the `.ghuser` files in `userobjects/` into Grasshopper's UserObjects folder, restart Grasshopper afterward for the tab to show up), drop them straight from the ribbon like any other plugin, grouped into `Setup → Model → Solve → Output`. Both routes give you the identical components.

- **Check the voxel model before you solve, by pressing the button.** DiatomModel has a `voxelize` input meant for a Grasshopper button. Press it and a short-lived background process voxelizes the whole scene exactly the way a real run would, then draws the result into the Rhino viewport: support crosses, load arrows and the active domain cells, plus a single sample voxel cube at the corner of the bounding box so you can judge your chosen `voxel_size` against the actual model. It is deliberately manual rather than automatic: voxelizing needs a full numpy/scipy/trimesh interpreter, so firing it on every slider nudge would run in the background consuming memory, competing with the solver. Nothing runs between presses. The component's preview toggle (the eye icon) hides and shows the markers once they're drawn, and moving any geometry blanks them until you press again.

  **The domain markers are a thinned sample, not every voxel.** Drawing a point per cell would mean hundreds of thousands of them in the viewport, so the markers are capped before they're sent back to Grasshopper — 20,000 points for the domain, 1,500 for supports, 400 per load region. Above those limits Diatom keeps every Nth cell, and the readout reports the stride it used. This is display only: the full grid is voxelized and the complete masks are what the solve, the cell counts and the boundary conditions all use.

  One quirk is worth recognising so you don't read it as a bug. The thinning walks the grid in memory order, in which **Y is the fastest-varying axis**, so it thins along Y and leaves X and Z untouched — the domain cloud looks complete viewed down one axis and gappy viewed down another. When the stride happens to divide the Y count exactly, every column samples the *same* Y positions and the cloud collapses into a few clean, evenly spaced sheets rather than an even scatter. A 120 × 40 × 40 grid, for instance, needs a stride of 10 to fit under the cap, and 10 divides 40 — so you get exactly four solid sheets, 10 voxels apart. Nothing is missing from the model; you are looking at four slices of it. If you coarsen the grid until the stride reaches 1 the full cloud comes back.

- **There's only one kind of support.** Diatom doesn't distinguish pinned from roller from fully-fixed the way a structural analysis package would - any region wired into DiatomSupports gets every corner node of every voxel it touches locked in all three directions. This is a simplification the underlying SIMP formulation shares with most topology optimizers: what matters to the solve is where load can and cannot escape the domain, not the mechanics of a particular connection detail. If a genuinely directional support matters to what you're doing, there isn't a way to express that here.

- **Any Brep works, not just boxes.** Domain, Voids and Solids all take a Mesh or Brep directly, and none of them need to be rectangular. Diatom voxelizes whatever geometry it's handed: a closed Brep gets meshed and every grid-cell center is point-in-mesh tested against it with trimesh, so curved, twisted or hollowed-out volumes behave exactly like a plain box would.

- **Supports and Loads take any geometry, and the type decides the shape of the region.** Both `geometry` inputs accept points, curves, surfaces, meshes and solids, and you can mix them freely in one list — there is no mode to set, because each item is classified by its own dimension:

  | You wire in                    | You get                                    |
  | ------------------------------ | ------------------------------------------ |
  | Point                          | exactly **1 voxel**                          |
  | Point cloud                    | 1 voxel per point, as a **single** region    |
  | Curve or line                  | a **1-voxel-wide** line                      |
  | Surface, open Brep, open Mesh  | a **1-voxel-thick** shell                    |
  | **Closed** Brep or Mesh        | the **whole enclosed volume**, filled        |

  Closed means solid: if you want only the skin of a closed shape, feed its faces in individually. The one exception is a closed shape thinner than a single voxel — it encloses no cell centers at all, so Diatom falls back to treating it as a surface. That keeps the old trick of squashing a box flat to make a sheet load working unchanged.

  Every rule snaps geometry onto the voxel that *contains* it, so a region's thickness doesn't depend on where it happens to sit relative to the grid. A line is one voxel wide whether it runs through the middle of a row of voxels or exactly along their boundary.

- **How much force actually arrives.** Each load region carries its **full** force vector, spread evenly across the voxels that region covers. One item in DiatomLoads is one region, and that has a consequence worth internalising before you wire a list up:

  - **20 separate points**, sharing one vector of magnitude 1, apply **20 units** in total — a full unit each.
  - **One curve** with a vector of magnitude 1 applies **1 unit** in total, divided along its length.
  - **One point cloud** of 20 points is a *single item*, so it is one region: magnitude 1 is **shared** across its 20 voxels, a twentieth each.

  So a point cloud and a loose list of the same 20 points mean very different things, and swapping a curve for a list of points sampled along it multiplies your total load. Pick the point cloud when you want a distributed load, the loose list when you want N independent ones. The DiatomLoads panel prints the total applied force for exactly this reason.

  Where two regions overlap, their per-voxel shares **add**. Two curves crossing at a point, each carrying 1 unit, still apply 2 units in total — the crossing voxel simply carries the sum of the two per-voxel shares (so `1/n₁ + 1/n₂`, not 2). Overlap concentrates force; it never creates more of it. Note that the vectors add as vectors, so two regions pulling in opposite directions cancel where they meet.

- **The numbers you feed it are dimensionless.** Geometry is read in your Rhino model units (`voxel_size` = 1 in a millimetre file means you get 1x1x1 mm cubes), but the physics underneath has no units: material stiffness is fixed at E = 1 on unit elements, so the force vectors on DiatomLoads aren't kN or N, they're just numbers, and the compliance figure DiatomData reports is in the same arbitrary scale. That's less limiting than it sounds, because minimum-compliance optimization under a volume constraint is scale-invariant in the load: multiplying every force by the same factor leaves the resulting shape unchanged (verified directly, up to the optimizer's own bisection tolerance) and only scales the compliance number itself. What actually shapes the result is the **ratio** between load regions and their directions, not their absolute size. Diatom was designed from the very beginning as a form-finding tool, not a structural check, so if you'd want to manufacture something that comes out of Diatom, make sure to first run an FEA yourself to see if the structure will actually hold up!

- **GIF recording comes in two styles.** Wire a DiatomGIFExport component into the Configurator's `gif_export` input and every solve records an animated GIF into the run folder alongside the result. `style = isometric` draws the voxels themselves from a fixed three-quarter viewpoint, colour-coded by role (supports, loads, keep-empty regions) with the design shaded by density, so you watch material firm up over the iterations; `style = slices` gives three flat cross-sections through the domain's mid-planes instead (XY, XZ and YZ), which tends to read more clearly on long, thin or visually busy domains. Frequency and playback speed are both adjustable per run. Note this is rendered locally by matplotlib and is a separate thing from DiatomLivePreview, which draws the evolving mesh straight into your Rhino viewport at whatever camera angle you happen to be using.
![An example of a GIF Export using the `DiatomGIFExport` component](assets/gif_export.gif)
*A GIF export of the quickstart example, solved: a cantilever at the classic 2:1 span-to-depth proportion (red = anchored, blue = loaded), settling over 256 iterations. It is set up to exercise every kind of load and support geometry Diatom accepts – two open surfaces holding the fixed end, a line load and a single-voxel point load. See the [quickstart guide](examples/quickstart-guide.md).*

- **The Python side is a fairly small stack.** numpy and scipy do the real work - finite-element assembly, the sparse linear solve, density filtering and the optimality-criteria update; scikit-image runs marching cubes to turn the finished density field into an actual mesh; trimesh (leaning on rtree for its containment queries and networkx for mesh repair) is what reads your Rhino geometry and voxelizes it, and later cleans up the exported result; matplotlib, with pillow behind it, renders the slice views and GIF frames, and imageio encodes the GIF itself. PyTorch has also been used, albeit in a different way from what you might expect. It isn't doing anything related to machine learning, it's there purely because its sparse tensor operations give Diatom a fast conjugate-gradient linear solver on Apple Silicon, which is covered in more detail below. A couple of packages in the environment file (pandas among them) are only reached by PyTopo3D's original command-line entry points, not by anything Grasshopper drives; they are installed because the upstream package imports them, not because Diatom needs them.

## How the Optimization Works

Diatom's optimizer is SIMP (Solid Isotropic Material with Penalization), the same method PyTopo3D implements and the one most topology-optimization tools are built around. Every voxel in the grid carries a density between 0 (void) and 1 (solid), and its stiffness is interpolated from that density through a power law, `E(x) = Emin + x^penal * (E0 - Emin)`, where the penalization exponent (`penal`, 3 by default) is what pushes the optimizer away from physically meaningless in-between densities and toward something closer to black-and-white. Each iteration, Diatom assembles the global stiffness matrix out of those per-voxel values, solves the resulting linear system for nodal displacement under whatever loads and supports were defined, computes the structure's compliance (loosely: how much it flexes under load, which is the quantity being minimized) along with its sensitivity to every voxel's density, and feeds both into an Optimality Criteria update that nudges each density up or down to reduce compliance while holding total material to the target `volfrac`. A filter of radius `rmin` blurs things across neighboring voxels along the way, applied both to the sensitivities and to the densities themselves, which is what keeps the result from degenerating into a checkerboard or growing members thinner than the filter width. That radius is effectively the minimum feature size the optimizer is allowed to produce, which is why it is worth setting deliberately rather than leaving on a default. This loop repeats until the design settles or an iteration cap is hit.

Once the loop ends, the density field has to become an actual mesh, and that last step is worth understanding too: scikit-image runs marching cubes over the field at your chosen `iso_threshold`, which draws a surface through the voxels rather than keeping their blocky edges. That surface-fitting shaves a sliver off the outside of thin members, so the mesh DiatomResult hands you reads a few percent lighter than the material the optimizer actually placed (measured on a real model at roughly 88% of the true volume on a coarse grid, climbing to 97% on a fine one, since the shaved sliver shrinks as voxels get smaller). It isn't a bug so much as an inherent property of turning a voxel grid into a smooth surface, and it's the reason DiatomData's volume figure counts voxels directly rather than the mesh: if the two numbers disagree, the voxel count is the one to trust.

Everything described so far is inherited essentially unmodified from PyTopo3D, and further back from the classic `top3d`-family MATLAB implementations it descends from. What Diatom adds on top of it, largely to make the framework workable from inside Grasshopper on a Mac with no CUDA GPU in sight, is the following:

- **A different linear solver.** PyTopo3D's own options for the per-iteration system solve are a direct SciPy `spsolve`, PyPardiso, or a CuPy GPU solver, and none of those hold up on Apple Silicon - `spsolve` measured at up to 40 seconds per solve on a realistic grid, PyPardiso needs Intel's MKL and won't install, and there's no CUDA to speak of. Diatom's runner monkey-patches in a PyTorch conjugate-gradient solver with Jacobi preconditioning at float64 precision when PyTorch is present, benchmarked at roughly 0.33 seconds per solve on a 52,920-DOF system against 0.76 seconds for a hand-written SciPy CG fallback and around 40 seconds for the original `spsolve`. When PyTorch is present it wins outright; without it, Diatom falls back to the SciPy CG solver, except on Windows or Intel machines where PyPardiso installed successfully and the upstream library already selected it, in which case that selection is left alone.

- **A better-behaved stopping rule, borrowed from SEMDOT.** The classic SIMP convergence check (`tolx`: stop once the single largest density change between iterations drops below a threshold) is a maximum taken over every voxel, so on a fine grid a handful of cells can go on flickering indefinitely while the rest of the design has long since settled, and the run never converges on its own. Diatom replaces it with the *overall topological alteration* measure described in the SEMDOT paper (Fu, Rolfe, Chiu, Wang, Huang & Ghabraie, 2020, arXiv:2005.09233, section 2.5): the total amount of material that shifted this iteration, summed rather than maxed, divided by the total material present. `tolx` is still checked as a secondary condition, but in practice this is the rule that fires. The paper's own tolerance (0.001) is tuned for near-binary, Heaviside-projected designs, which plain SIMP densities aren't, so Diatom recalibrates it against a 700-iteration reference run with every stopping rule disabled to 2e-4 instead - the tolerance that settled reproduced that reference topology at 95% shape agreement (intersection-over-union) for under a percentage point of extra compliance, in 63% fewer iterations. A criterion based on watching the compliance value directly was also tried and dropped, since the SEMDOT paper warns it can terminate a run prematurely, and a test here lost several percent of stiffness confirming exactly that.

- **Knowing why a run stopped.** A finished run ends for one of three reasons, and both the solver's `status` output and DiatomData say which: **settled**, meaning `dTopo` fell under its tolerance; the classic **converged**, meaning `change` fell under `tolx` directly (this still happens, just less often now); or **stopped at maxloop**, meaning the iteration budget ran out before either measure caught up. Treat that last case with some suspicion - a design cut off mid-solve reads smoother, fatter and noticeably less branched than the same design given the room to finish. This bites hardest exactly when refining the grid, since a finer mesh needs *more* iterations to settle, not just more wall-clock time per iteration. It is also the reason the old `tolx` rule was worth replacing: on one real model, satisfying `tolx` took 369 iterations at a coarse voxel size and 585 at a medium one, and at the finest size tested it still hadn't managed it after 600. The `dTopo` rule settles the same model in roughly 240 to 260 iterations at any of those resolutions. Either way, run a coarse grid and a fine grid at the same low iteration cap and the fine one will look like the *least* resolved of the two, not because the physics changed, but because it simply got the least distance toward its own finished state. Since the solver now stops on its own once the design settles, `maxloop` is best treated as a safety net set generously rather than as a target.

- **Solid, "keep-solid" regions.** Alongside PyTopo3D's original void regions (material never allowed here), Diatom adds the reverse: a region frozen at density 1 for the whole run and excluded from the volume budget, wired through DiatomDomain's `solids` input. Handy for holding a fixed connection detail, or an existing member, in place while the optimizer works around it.

- **Multiple, independently-directed load regions.** The original framework takes one force field; DiatomLoads instead accepts a list of load regions, each carrying its own force vector (length as magnitude, direction as given), superposed wherever regions happen to overlap.

- **A symmetry constraint.** With `symmetry` set on the Configurator, every iteration mirror-averages the sensitivities and the updated densities about the domain's mid-plane on the chosen axis or axes, a considerably cleaner route to a symmetric result than mirroring the input geometry by hand and hoping the optimizer agrees.

- **`rmin` in model units, and a rewritten filter underneath it.** In the original code, `rmin` was a radius counted in grid cells, so an identical setting produced a different physical filter width at every resolution and a design that changed shape as you refined the grid. Diatom lets `rmin` be specified in the same units as the Rhino model instead, so it holds its physical meaning independent of voxel size. Chasing this down also surfaced a real bug in the filter's neighbor search: the original code built its spatial index in one element ordering and walked the density grid in another, so on any grid whose axes weren't all equal in length the two disagreed for essentially every element, most neighbor pairs were dropped, and the filter degenerated to very nearly an identity - meaning `rmin` had almost no effect at all on most real domains until this was fixed.

- **Island removal.** Disconnected blobs of material that survive to the end of a run (usually numerical noise sitting just above the display threshold, not anything structural) are pruned automatically: Diatom keeps the single largest connected structure, plus anything touching a forced-solid region even if it happens to be physically separate from the rest.

- **A live preview, and a threshold explorer for after the fact.** The solver can fire a callback every few iterations that exports the still-converging density field, which DiatomLivePreview draws directly into the Rhino viewport while the solve is still running. And once a run finishes, DiatomResult can re-cut the final mesh at a different density threshold instantly, because the raw density field is cached to disk rather than only the already-thresholded mesh - so seeing "a bit more" or "a bit less" material doesn't mean re-running the optimization from scratch.

- **The Grasshopper integration itself**, which naturally has no equivalent in the original command-line PyTopo3D: geometry read straight from Brep/Mesh inputs and voxelized on the fly instead of pre-built as numpy arrays by hand, the whole solve running in a background subprocess so Rhino's UI never locks up mid-run, GIF export in two styles, and a run that survives closing Rhino entirely and reattaches to wherever it left off when the file is reopened.

And one thing Diatom deliberately does **not** add: **Heaviside projection with β continuation.** It is the standard way to drive a SIMP density field to genuinely binary black-and-white, and its absence is visible in the results. Plain SIMP densities stay a little grey exactly where members are about to separate, so branches that have clearly formed can end up joined by a thin membrane of near-zero density rather than by open void. These are greys that sit just above the export threshold and survive into the final mesh.

That is left in on purpose. The more filters a design tool stacks up, the closer it gets to handing back a single clean, "correct" answer — and the less of the search it lets you see. Diatom is a form-finding tool before it is anything else, so results like these are treated as part of what it produces rather than as something to be filtered away. If you do want the openings clear, you don't need projection for it: raising `penal` to around 3.5–4 dissolves the membrane and separates the branches properly. Both answers are legitimate, and running the same model at both is usually more informative than either alone.

## Uninstall

```
bash uninstall.sh
```

The uninstaller asks before removing each piece and doesn't delete a conda installation that was already on your machine prior to installing Diatom.

## Platform support

| Platform          | Status                                                                                                                           |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Apple Silicon Mac | ✅ Developed and tested here (On M1 and M2 Pro)                                                                                   |
| Intel Mac         | ⚠️ Untested. The installer proceeds with a warning, but the fast PyTorch solver is available here too — conda-forge still ships current `osx-64` builds (Intel resolves to `cpu_mkl`, Apple Silicon to `cpu_generic`) |
| Windows           | ⚠️ Untested. The pieces are all cross-platform and `install.ps1` is provided, but it has never run on real hardware              |

## Project Status

Diatom is shipped **as-is** and is not actively maintained. If you want
to extend it by adding Windows support, new features, fixing bugs, etc., feel free to **fork it** – it's MIT licensed.

## Troubleshooting

- **"PyTopo3D folder not found" / "Could not find python"** — run `bash install.sh` again (safe to repeat); it re-writes the location config at `~/.diatom/config.json`. Do this whenever you move the Diatom folder.
- **Manual override** — the DiatomEnvironment component accepts explicit `project_dir` and `python_path` inputs; whatever you type there wins over all auto-detection.
- **Solve never starts** — open the panel wired to the solver's `status` output; it prints exactly what it looked for and what failed.
- **The voxelize preview shows gaps, stripes or a few flat sheets instead of a full grid of points** — expected, and display-only. Domain markers are capped at 20,000 points and thinned along the Y axis to get there, which on some grid sizes lands on a handful of evenly spaced slices. The model itself is fully voxelized; check the cell counts in the readout, which always report the whole grid. See *Check the voxel model before you solve* above.
- **GIF export does nothing** — imageio wasn't installed; re-run
  `install.sh` and accept the imageio step.

<details>
<summary><b>Manual install (no script)</b></summary>

If you'd rather run every step yourself:

1. Install [Miniforge](https://github.com/conda-forge/miniforge) (or any
   conda).
2. In Terminal, from the Diatom folder:

   ```
   conda env create -f environment-mac.yml
   ```

3. Tell Diatom where things are — create `~/.diatom/config.json`:

   ```json
   {
     "project_dir": "/full/path/to/your/Diatom/folder",
     "python_path": "/full/path/to/miniforge3/envs/diatom/bin/python",
     "installed_miniforge": false
   }
   ```

   (Or skip this file and wire the same two paths into the
   DiatomEnvironment component in Grasshopper.)

</details>

## Credits & license

- **Solver:** Diatom builds on **[PyTopo3D](https://github.com/jihoonkim888/PyTopo3D)**
  by Jihoon Kim and Namwoo Kang — a 3D SIMP topology-optimization framework. The `pytopo3d/` package in this repository is their work (lightly adapted). If you use this in research, cite their paper:

  > Kim, J. & Kang, N. (2025). *PyTopo3D: A Python Framework for 3D
  > SIMP-based Topology Optimization.* arXiv:2504.05604

- **Grasshopper integration:** the Diatom components, solver bridge, Apple-Silicon solver path, and installers were developed with Anthropic's **Claude** models (Fable 5, Opus 4.8 and Opus 5), driven by an architect — not a programmer. Every line is plain, readable Python; audit it freely.

- **Icons:** several of the component icons started from **[Phosphor Icons](https://phosphoricons.com)** by Helena Zhang and Tobias Fried, adapted for Diatom. Phosphor is MIT licensed.

- **License:** [MIT](LICENSE) — free to use, modify, and redistribute,
  for the upstream and integration code alike.
