# Design rules

The visual system is a calm drafting workbench, not a SaaS dashboard. These tokens live in
`src/femgui/ui/theme.py`. Change them there, not inline.

## Typography
- UI: **IBM Plex Sans** 400/500/600. Numbers, inputs, tables, APDL: **IBM Plex Mono** (fixed width = tabular figures).
- Scale: 11 px uppercase section headers · 12 px tables · 13 px body and buttons · 15 px panel titles · 17 px wordmark.

## Layout
- One window, four regions: step rail (196 px) · canvas (≥ 70 % width) · inspector (~330 px, tabs: Properties,
  Doctor, Results, Math) · collapsible bottom panel (APDL log, tables, datasheet). 44 px top bar, slim status bar.
- 4 px spacing grid. Docked panes: 0 radius, 1 px hairline dividers, no shadows. Inputs/buttons 4 px radius,
  floating canvas strips and popovers 6 px.

## Colour
| Token | Light | Dark |
|---|---|---|
| canvas | `#FAFBFD` | `#0E1117` |
| grid minor / major | `#EDF1F7` / `#DCE3ED` | `#171C26` / `#232B39` |
| panel / surface 2 | `#FFFFFF` / `#F3F5F8` | `#141923` / `#1B2230` |
| border | `#D6DCE5` | `#2A3446` |
| ink / ink 2 / muted | `#111827` / `#4B5563` / `#6B7280` | `#E6EDF3` / `#9BA6B5` / `#7D8796` |
| accent (selection, primary) | `#1D4ED8` | `#3B82F6` |
| valid / warning / error | `#15803D` / `#B45309` / `#B91C1C` | `#22C55E` / `#F59E0B` / `#F87171` |
| tension / compression | `#C81E1E` / `#1D4ED8` | `#F87171` / `#60A5FA` |
| loads / reactions | `#0F766E` / `#15803D` | `#2DD4BF` / `#4ADE80` |

One accent only. Colour is never the only carrier of meaning: T/C also use line width and `(T)/(C)` tags,
Doctor severity also uses a text label, and step badges are distinct shapes.

## Results
- Unsigned quantities default to **Viridis**, signed ones to **Cool-Warm** on a symmetric scale (zero = neutral grey).
- Turbo is offered for ANSYS-like rainbow comparisons. Legacy Jet is not offered.
- Colour-blind safe mode: Cividis contours, orange/blue tension/compression.
- Deformation auto-scale: largest displacement = 10 % of the model size. The undeformed shape is drawn as a dashed ghost.
- Load animation: half-wave cosine ramp, 2.4 s period, paused by default. Mechanisms: full-wave oscillation.

## Banned
Gradients, glow, glassmorphism, drop shadows on docked panes, cards inside cards, emoji as icons,
bouncy/scale hover effects, marketing copy. Error text is calm and non-blaming ("can slide along x
because…"), never "Invalid input".
