# Diatom

**Topology optimization inside Grasshopper, for Rhino 8 on Mac.**

Diatom lets you sculpt structure the way nature does: define a volume,
tell it where the loads and supports are, and watch material melt away
until only the load-bearing skeleton remains — live, in your Rhino
viewport. The heavy solving runs in a separate Python process powered by
[PyTopo3D](https://github.com/jihoonkim888/PyTopo3D), so Rhino never
freezes, even mid-optimization.

![Diatom optimizing a bridge — material converging on a load-bearing arch](assets/hero.gif)

*The quickstart example: a loaded block (blue = load, red = supports)
optimized into a simple cantilever over 30 iterations.*

## What you need

- **Rhino 8 for Mac** (Grasshopper is included)
- **An Apple-Silicon Mac** (M1/M2/M3/M4 — the tested platform)
- **~1.5 GB of disk space** for the solver's Python environment
- 10 minutes

## Install

1. **Download** this repository: green **Code** button → **Download ZIP**
   (or grab the ZIP from the [Releases](../../releases) page).
2. **Unzip it anywhere you like** — Desktop, Documents, wherever. The
   installer records the location; there is no "right place".
3. **Open the Terminal app** (⌘-space, type "Terminal"), then type
   `cd `, drag the unzipped Diatom folder onto the Terminal window, and
   press Enter. Then run:

   ```
   bash install.sh
   ```

   The installer talks you through everything with simple yes/no
   questions: it sets up a Python environment manager (Miniforge, if
   you don't already have one), installs the solver packages group by
   group, and finishes by running a real trial optimization — so if
   anything is missing you find out now, not on your first design.

   It doubles as the repair tool: run `bash install.sh` again at any
   time and it tops up whatever an existing installation is missing,
   without re-downloading the parts you already have.

   *Cautious? Good instinct.* `install.sh` is a plain text file — open
   it in any editor and read exactly what it does before running it,
   or paste it into an AI assistant and ask for a summary. It never
   uses `sudo` and touches only the locations it prints.

   Near the end, the installer offers to add a **Diatom tab** to the
   Grasshopper ribbon (see below) — say yes for the plugin-like
   experience, or skip it and work from `Diatom.gh`.

4. **Try it:** open `examples/quickstart.3dm` in Rhino 8, type
   `Grasshopper`, open `Diatom.gh`, and follow the
   [quickstart guide](examples/quickstart-guide.md).

## How a Diatom definition flows

```
DiatomDomain ──┐
DiatomSupports ├─→ DiatomModel ──→ DiatomSolver ──→ DiatomResult
DiatomLoads ───┘        ↑               ↑  ↑            + DiatomData
                        │               │  └ DiatomConfigurator
        DiatomEnvironment               │       ↑
                                        │       ├ DiatomLivePreview
                                        │       └ DiatomGIFExport
```

| Component | What it does |
|---|---|
| **DiatomDomain** | The design volume — one closed Brep/Mesh of any shape, plus optional keep-empty and keep-solid regions |
| **DiatomSupports** | Fixed/anchored regions |
| **DiatomLoads** | Load regions, each with a force vector (length = magnitude) |
| **DiatomModel** | Voxelizes everything on a grid you size in model units, previews the voxel model and boundary-condition markers |
| **DiatomConfigurator** | Solver settings: volume fraction, filter radius, iterations, symmetry, baking… |
| **DiatomEnvironment** | Optional overrides for paths and the Python used by the solver (auto-detected normally) |
| **DiatomSolver** | Runs the optimization in an external process; cancel/reattach/reset |
| **DiatomResult** | Displays the result — smooth mesh, voxels, or points, with a live density threshold |
| **DiatomData** | Convergence graphs and run statistics |
| **DiatomLivePreview** | Draws the evolving design in the viewport during the solve |
| **DiatomGIFExport** | Records the optimization as an animated GIF |

## Two ways to place the components

- **From `Diatom.gh`** — the demo definition ships with every component
  already wired up; copy the ones you need onto your own canvas.
- **From the Diatom ribbon tab** — if you accepted the installer's offer
  (or run `bash install.sh` again and say yes), the 11 components appear
  on a **Diatom** tab, grouped into `Setup → Model → Solve → Output`
  panels, each with its own icon. Drop them straight from the ribbon like
  any other plugin.

Both give you the exact same components — having Diatom.gh open *and* the
ribbon tab installed is expected, not a conflict. Restart Grasshopper
after installing so the tab appears.

## Uninstall

```
bash uninstall.sh
```

Asks before removing each piece. It never deletes a conda installation
that was already on your machine before Diatom.

## Platform support

| Platform | Status |
|---|---|
| Apple Silicon Mac | ✅ Developed and tested here |
| Intel Mac | ⚠️ Untested. The installer proceeds with a warning; the fast PyTorch solver isn't available, so solves use the slower SciPy path |
| Windows | ⚠️ Untested. The pieces are all cross-platform and `install.ps1` is provided, but it has never run on real hardware |

## Project status

Diatom is shipped **as-is** and is not actively maintained. If you want
to extend it — Windows support, new features, bug fixes — **fork it**;
that's what the MIT license is for.

## Troubleshooting

- **"PyTopo3D folder not found" / "Could not find python"** — run
  `bash install.sh` again (safe to repeat); it re-writes the location
  config at `~/.diatom/config.json`. Do this whenever you move the
  Diatom folder.
- **Manual override** — the DiatomEnvironment component accepts explicit
  `project_dir` and `python_path` inputs; whatever you type there wins
  over all auto-detection.
- **Solve never starts** — open the panel wired to the solver's `status`
  output; it prints exactly what it looked for and what failed.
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
  by Jihoon Kim and Namwoo Kang — a 3D SIMP topology-optimization
  framework. The `pytopo3d/` package in this repository is their work
  (lightly adapted). If you use this in research, cite their paper:

  > Kim, J. & Kang, N. (2025). *PyTopo3D: A Python Framework for 3D
  > SIMP-based Topology Optimization.* arXiv:2504.05604

- **Grasshopper integration:** the Diatom components, solver bridge,
  Apple-Silicon solver path, and installers were developed with
  **Claude (Fable 5)**, Anthropic's AI coding model, driven by an
  architect — not a programmer. Every line is plain, readable Python;
  audit it freely.

- **License:** [MIT](LICENSE) — free to use, modify, and redistribute,
  for the upstream and integration code alike.
