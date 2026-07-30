# canopy.3dm — the second example

`canopy.3dm` is a building model inspired by the **Qatar National Convention Center** in Doha,
whose façade is dominated by a pair of branching steel trees carrying a deep external canopy.
The point of the file is to let you generate **your own version of that canopy's support
structure** rather than copy the original: the domain, the anchor and the load along the canopy
edge are already set up, and what grows inside them is whatever the optimizer and your settings
make of it.

Unlike the quickstart, **no `.gh` file ships with this one.** That is deliberate — by this point
the wiring is the part worth doing yourself. Two ways to get a definition:

- **Reuse the quickstart's.** Open `Diatom.gh` from the Diatom folder (the same file the
  [quickstart guide](quickstart-guide.md) walks you through), then repoint its Domain, Supports
  and Loads components at the layers in this file.
- **Build it from scratch.** If you accepted the installer's offer of the **Diatom** tab in the
  Grasshopper ribbon, drop the components straight from there and wire them up.

Either route works and gives identical components.

## What is in the file

The model is in **metres**. The Diatom-relevant layers are:

| Layer        | Contents                    | Extent                |
| ------------ | --------------------------- | --------------------- |
| **Domain**   | one closed Brep             | 110 × 9.6 × 20 m      |
| **Supports** | one closed extrusion        | 3.8 × 0.7 × 1.1 m     |
| **Loads**    | one curve along the edge    | 110 m                 |
| **Voids**    | two closed Breps            | clipped into the domain |

Everything else — `Context`, `Simple Curtain Wall`, `Glass`, `Generic Material` — is the
surrounding building, there for reference only. Diatom never reads those layers.

**Watch the scale.** `rmin` (minimum member size) is specified in **model units**, so in a
metre file it wants numbers like `1` or `2`, not the millimetre-scale values the quickstart
uses. Carrying Configurator settings straight over from the quickstart is the fastest way to
get a result that makes no sense. Some measured starting points for `voxel_size`:

| `voxel_size` | grid        | active domain cells |
| ------------ | ----------- | ------------------- |
| 2.0 m        | 55 × 5 × 10 | 2,750               |
| 1.0 m        | 110 × 10 × 20 | 22,000            |
| 0.5 m        | 220 × 19 × 40 | 167,200           |

Start coarse. 1 m is a reasonable first solve; 0.5 m is detailed but slow.

## The defaults will not give you what you expect

That is worth saying plainly, because it is not a misconfiguration on your part. Run this model
on the default settings and you will most likely get something that needs work — the sliders on
the **Configurator** are where the interesting range lives, and this example is meant to be
pushed around rather than solved once.

The specific thing you will see: **clearly formed branches that never quite separate.** The
structure reads as a branching tree, but instead of open voids between the branches there is a
thin solid membrane spanning them — a film of low-but-not-zero density that survives to the
final mesh.

The cause is that Diatom has **no Heaviside projection with beta continuation**. That is the
standard technique for driving a SIMP density field to genuinely binary black-and-white, and
without it a plain SIMP field stays a little grey in exactly the places where members are
about to separate. Those greys land above the export threshold and come out as membrane.

**In Diatom this is treated as a feature, not a defect.** Artifacts like this are where the more
interesting results come from — Diatom is first and foremost a form-finding tool, and a
half-resolved branching surface is often a better thing to design from than the clean truss the
optimizer would have converged to. The membrane is left in because it is worth looking at.

If you do want clear openings, you do not need Heaviside projection — just raise the
penalization:

> Set **`penal` to 3.5–4** on the Configurator and the membrane disappears, leaving the
> branches properly separated.

Both results are legitimate. Run it at `penal = 3` and at `penal = 4` and keep whichever is
more useful to you.
