# Diatom component icons — design brief

These icons appear on the **Diatom** tab of the Grasshopper ribbon and on each
component when it is placed on the canvas. There are 11 of them plus one tab
icon. Until you drop in your own artwork, a plain lettered placeholder tile is
generated automatically (see `tools/make_placeholder_icons.py`), so the plugin
is fully testable before the real icons exist.

## Spec

| | |
|---|---|
| **Format** | PNG, RGBA (transparent background) |
| **Ship size** | **24 × 24 px** — this is what Grasshopper displays |
| **Master size** | draw at **96 × 96** (or vector) and export downscaled to 24×24 with good resampling; tiny details vanish at 24px |
| **Safe area** | keep the glyph within the central ~20×20; leave a 2px margin |
| **Legibility** | must read at 100% zoom on both the light *and* dark Grasshopper canvas — avoid pure-white-only or pure-black-only shapes; a colored tile behind a white glyph is the safest bet |
| **Filenames** | exactly the names below (they match `grasshopper/<name>.py`) |

## Files & suggested glyphs

Each icon = a rounded-square tile in its **panel accent color** with a simple
white glyph on top (≤ 2 strokes, thick lines). Panel color groups the tab
visually; the glyph identifies the component.

### 1 · Setup  (accent: teal)
| File | Component | Suggested glyph |
|---|---|---|
| `diatom_domain.png`      | Domain      | cube / bounding-box outline |
| `diatom_supports.png`    | Supports    | anchor or fixed-support triangle (ground hatch) |
| `diatom_loads.png`       | Loads       | downward force arrow |
| `diatom_environment.png` | Environment | gear or leaf (settings/paths) |

### 2 · Model  (accent: slate blue)
| File | Component | Suggested glyph |
|---|---|---|
| `diatom_model.png`        | Model        | 3×3 voxel grid |
| `diatom_configurator.png` | Configurator | three slider rows |

### 3 · Solve  (accent: amber / orange)
| File | Component | Suggested glyph |
|---|---|---|
| `diatom_solver.png`       | Solver       | lightning bolt (compute) |
| `diatom_live_preview.png` | Live Preview | eye |

### 4 · Output  (accent: violet)
| File | Component | Suggested glyph |
|---|---|---|
| `diatom_result.png` | Result | organic optimized blob |
| `diatom_data.png`   | Data   | table rows / spreadsheet |
| `diatom_gif.png`    | GIF    | filmstrip frame |

### Tab
| File | Suggested glyph |
|---|---|
| `diatom_tab.png` | a diatom motif / hexagonal lattice — used for the ribbon tab if a compiled category icon is added later |

## Workflow

1. Design any subset of the icons above and drop the 24×24 PNGs into this folder.
2. Run the .ghuser build (`tools/build_userobjects.py`) — it uses whatever real
   icons are present and falls back to placeholders for the rest.
3. Reinstall (`bash install.sh`) to copy the updated UserObjects into Grasshopper.
