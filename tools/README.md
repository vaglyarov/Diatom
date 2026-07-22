# Diatom tools

`selftest.py` is run for you by the installers and is safe to run yourself.
The rest are build tools: they turn the canonical component sources in
`../grasshopper/*.py` into the packaged **Diatom ribbon tab**
(`../userobjects/*.ghuser`) that `install.sh` copies into Grasshopper. You
only need those when the component code or icons change — end users install
the pre-built `.ghuser` files from the release zip.

## Checking an installation

`selftest.py` proves an environment can actually solve. It writes a small box
model to a temp folder and voxelizes it through `topo_runner.py --preview`,
the same code path a real solve takes:

```bash
~/miniconda3/envs/diatom/bin/python tools/selftest.py
```

Exit code 0 means the install is good; anything else prints what is missing
and what to do. Set `DIATOM_SELFTEST_KEEP=1` to keep the temp folder (and its
`topo_runner.log`) when diagnosing a failure.

This deliberately runs the pipeline rather than importing package names:
trimesh imports `rtree` and `networkx` *lazily*, so an environment missing
them imports perfectly and only fails on the user's first solve. An
import-only check shipped in v0.1.0 and missed exactly that.

## Build tool files

| File | What it does |
|---|---|
| `make_placeholder_icons.py` | Writes a lettered 24×24 placeholder tile for any component icon missing from `../assets/icons/`. Never overwrites a real (designed) icon. Run in the `diatom` conda env (needs Pillow). |
| `build_userobjects.py` | Captures the 11 live Diatom components into `../userobjects/*.ghuser`. Runs **inside Rhino 8** (it needs the Grasshopper API). |

## Regenerating the ribbon tab

Do this whenever you edit a `grasshopper/*.py` component or add/replace an icon:

1. **Icons** — drop your 24×24 PNGs into `../assets/icons/` (see
   `../assets/icons/ICON-BRIEF.md`), then fill any gaps with placeholders:

   ```bash
   ~/miniconda3/envs/diatom/bin/python tools/make_placeholder_icons.py
   ```

2. **Open the canonical `Diatom.gh`** on the Grasshopper canvas, with all 11
   components present (the build matches them by NickName: `DiatomDomain`,
   `DiatomSupports`, …).

3. **Build the UserObjects** — run `build_userobjects.py` inside Rhino, either:
   - via the Rhino MCP bridge (`execute_rhinoscript_python_code` with the file
     text), or
   - paste it into the Rhino 8 **ScriptEditor** (Python) and press Run.

   It prints a per-component table. `code = refreshed` means that component's
   canvas code had drifted from the repo `.py` and the **repo version was
   baked into the `.ghuser`** (the repo is always the source of truth);
   `in-sync` means they already matched.

4. **Reinstall** so Grasshopper picks up the new files, then restart Grasshopper:

   ```bash
   bash install.sh          # say yes to the Diatom-tab step
   ```

5. **Commit** `assets/icons/`, `userobjects/`, and any `grasshopper/*.py`
   changes together, so the packaged tab always matches the source.

## How it works (and why it's safe)

- The build **clones each component detached** (serialize → deserialize) and
  edits the clone, so the live `Diatom.gh` canvas is never modified.
- The clone's script is **refreshed from `grasshopper/<name>.py`** before
  capture, so `.ghuser` files can't fossilize stale canvas code. A SHA-1 check
  aborts the component if the refresh didn't take.
- Canvas-defined inputs/outputs (the ZUI params) are serialized into the
  `.ghuser` by `GH_UserObject.SetDataFromObject`, so dropped components arrive
  fully wired.
- Each UserObject gets a **stable GUID** derived from the component name, so
  rebuilding keeps the same ribbon identity across releases.

### Notes / gotchas

- `GH_UserObject.SaveToFile()` silently returns `False` unless both `Guid` and
  `BaseGuid` are set. `BaseGuid` **must** be the script-component *type* GUID
  (`comp.ComponentGuid`) or Grasshopper reports *"the base type is missing"*
  when the `.ghuser` is instantiated.
- Grasshopper hot-detects newly added `.ghuser` files, but is less reliable at
  reloading **replaced** ones — always restart Grasshopper after a rebuild to
  be sure.
- Placeholder icons are fine for testing; replace them with the designed icons
  from `ICON-BRIEF.md` before a public release.
