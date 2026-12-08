# FEM Solver

A beginner-friendly **2D finite element teaching app** for Windows. Draw a truss, frame or plate, and the app
checks it, solves it and shows the results. A built-in "Doctor" explains in plain engineering language why a
model can't be solved.

Elements: **ROD** (truss), **BEAM** (Euler-Bernoulli frame), **CST** and **Q4** (plane stress). Linear statics.

![Pratt truss: axial forces](docs/screenshots/truss-axial.png)

## Download

1. Open the [**Releases**](https://github.com/Muhammad-Moiz-Shafiq/FEM-Solver/releases) page.
2. Download `FEMSolver-Setup-x.y.z.exe` and run it. It installs per-user, so no admin rights are needed.
   - Prefer no installer? Download `FEMSolver-x.y.z-portable.zip`, unzip it and run `FEMSolver.exe`.
3. The exe is not code-signed yet. If Windows SmartScreen says *"Windows protected your PC"*, click
   **More info → Run anyway**.

Everything runs locally and offline: no account, no internet, no Python needed.

## What it does

| Step (left rail) | What you do |
|---|---|
| **1. Model & Mesh** | Click to place nodes, draw rods/beams node to node (chained pen tool), or drag a rectangle to mesh a plate with Q4/CST. Snaps to nodes, midpoints, 45° directions and the grid. Type coordinates while drawing: `3, 4` · `@2, 0` · `5<30`. |
| **2. Materials & Sections** | Steel / aluminium / titanium / concrete / timber presets. Elements without a material or section are drawn **dashed amber** until you assign one. |
| **3. Supports & Loads** | Fixed, pin, roller, slider, inclined roller (any angle), spring. Nodal forces and moments, distributed beam loads (uniform or linear, global or local), plate edge pressure, gravity. |
| **4. Check & Solve** | **The Doctor** runs the solver's model checker: missing supports, mechanisms, unstable truss joints, clockwise elements, coincident nodes, and more. Each card has a plain headline, clickable node/element chips, a *Why & how to fix* section, one-click quick fixes, and the ANSYS equivalent of the message. Mechanisms can be **animated** (rigid slide, rotation about the instant centre, or internal linkage). |
| **5. Results & Math** | Deformed shape (auto / true scale, animated), truss tension/compression, shear and bending moment diagrams (exact under UDLs; tension- or compression-side BMD), stress contours (σx, σy, τxy, σ1, σ2, von Mises, \|u\|) with Viridis / Cividis / Cool-Warm / Turbo, reactions, hover probes, an x/L probe along beams, result tables, and **Show the Math**: each element's [kₑ] and where it lands in the global [K]. |

Also: undo/redo (60 steps), live **APDL command log** (exactly the script the solver runs; export as `.apdl`),
four display unit systems (SI, SI-mm, SI-kN, Imperial — everything is stored in SI), unit-aware inputs
(type `200 GPa` or `25 mm`), inline physics checks on every field, `.fem.json` save/open, autosave with
"restore last session", PNG/SVG/CSV export, light/dark theme, a colour-blind safe mode, and a datasheet for
pasting coordinates from Excel.

| | |
|---|---|
| ![Frame BMD](docs/screenshots/frame-bmd.png) | ![Plate contour](docs/screenshots/plate-contour.png) |
| ![Doctor mechanism](docs/screenshots/doctor-mechanism.png) | ![Show the Math](docs/screenshots/show-the-math.png) |

### Keyboard

`V` select · `N` node · `B` member · `M` mesh · `S` support · `F` load · `U` beam load · `P` pressure ·
`Z` zoom fit · `G` snap · `Del` delete · `Esc` cancel · `F5` check & solve · `Ctrl+Z / Ctrl+Y` undo/redo ·
`?` all shortcuts. Wheel zooms at the cursor; middle-drag or Space+drag pans. Drag left→right selects only
what is fully inside; right→left also selects anything the box touches.

## How it works

```
GUI document (SI, JSON) ──compile──▶ APDL script ──▶ fem solver (NumPy/SciPy) ──▶ results ──▶ canvas
                                         │
                                         └── shown live in the APDL log, exportable as .apdl
```

The GUI never solves anything itself. It compiles the model into the APDL-style commands of the **fem_solver**
([DaniyalPasha-787/fem_solver](https://github.com/DaniyalPasha-787/fem_solver)) and runs them through the
solver's own command processor, model checker and solver. The command log you see is therefore exactly what
was solved, and any exported `.apdl` file runs unchanged in the solver's terminal program.

```
src/
  fem/            the solver, vendored unchanged from fem_solver @ 72da943 (with its 88 tests)
  femgui/
    core/         no Qt: units, document + .fem.json schema, APDL compiler, solver bridge, colormaps, examples
    ui/           PySide6 (Qt) widgets: canvas + renderer, inspector, Doctor, results, Show the Math, panels
    assets/       icon and IBM Plex fonts (SIL Open Font License)
tests/            core tests (beam theory, reactions, mechanisms, units, file format) + headless UI smoke test
packaging/        PyInstaller spec, Inno Setup installer script, icon generator
```

### Updating the solver

The solver lives in `src/fem`, copied unchanged from the solver repository. To pick up new solver work:

```bash
git clone https://github.com/DaniyalPasha-787/fem_solver /tmp/fem_solver
rm -rf src/fem && cp -R /tmp/fem_solver/fem src/fem
pytest -q            # the solver's own tests and the GUI tests must still pass
```

Then update the commit hash above. The bridge relies on these solver functions: `CommandProcessor.execute`,
`checks.check_model / check_results`, `solver.solve / build_dof_map / assemble_stiffness / apply_supports /
element_loads / _element_inputs`, and `elements.beam._geometry / _local_line_load / local_stiffness /
transformation`.

## Development

Needs Python 3.12.

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
set PYTHONPATH=src                # macOS/Linux: export PYTHONPATH=src
python -m femgui                  # run the app
pytest -q                         # 106 tests
ruff check src/femgui tests
```

### Building the Windows installer

CI does this automatically: push a version tag and GitHub Actions builds, tests and publishes the installer.

```bash
# bump __version__ in src/femgui/__init__.py, commit, then:
git tag v0.1.1
git push origin v0.1.1
```

The **Windows build** workflow then runs the tests, bundles the app with PyInstaller, checks that the exe
starts, wraps it with Inno Setup and attaches `FEMSolver-Setup-<version>.exe` and a portable zip to a new
release. To build by hand on Windows:

```bash
pyinstaller packaging/femsolver.spec --noconfirm
iscc /DAppVersion=0.1.0 packaging\installer.iss     # needs Inno Setup 6
```

## Known limits / next steps

- 2D linear statics only (no dynamics, buckling or nonlinear material). Thermal loads are not supported.
- The Doctor finds node/element numbers by reading the solver's message text. If `checks.py` adds structured
  id fields later, `bridge.extract_ids` should use them instead.
- Contours are drawn with QPainter (subdivided triangles), which stays smooth up to a few thousand elements.
  Much larger meshes would need a GPU (OpenGL) contour layer.
- Mechanism previews are computed for models up to 3,000 free DOFs.
- The exe is unsigned, so SmartScreen warns on first run. A code-signing certificate would remove the warning.
