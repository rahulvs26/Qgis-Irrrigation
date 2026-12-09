# Hydraulic Modeler

**Hydraulic analysis of pressurised water distribution and irrigation networks, inside QGIS.**

[![QGIS](https://img.shields.io/badge/QGIS-3.x-589632)](https://qgis.org)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB)](https://python.org)
[![Engine](https://img.shields.io/badge/engine-pure%20Python-informational)](#why-pure-python)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Hydraulic Modeler is a QGIS plugin for building and solving water distribution
models: EPANET `INP` files in and out, a node/link layer pair in a
GeoPackage, Shapefile or GeoJSON project, hydraulic results written straight
back into the attribute tables. It ships a **pure-Python implementation of the
EPANET 2 hydraulic engine** (Global Gradient Algorithm, steady state and
extended-period simulation), so it runs anywhere QGIS runs - no 32-bit
`epanet2.dll`, no `Epanet2w.exe`, no .NET or compiled dependency.

It is aimed at irrigation and water-supply engineers who want to edit a network
as ordinary GIS layers, check it, solve it and see pressures and velocities on
the map without leaving QGIS.

---

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [Interfaces](#interfaces)
- [Project layout](#project-layout)
- [Validation](#validation)
- [Development](#development)
- [Limitations](#limitations)
- [Why pure Python](#why-pure-python)
- [License](#license)

---

## Features

### Models

- **EPANET `INP`** - full reader and writer; import an existing model into a
  project and export it back.
- **QGIS layers** - a nodes point layer plus a links line layer, with
  case-insensitive field aliases (`id`, `elevation`, `demand`, `from`, `to`,
  `length`, `diameter`, `roughness`, ...).
- **Topology from geometry** - a link layer only needs an ID; missing
  `FROM`/`TO` values are snapped to the nearest node from the link geometry.
- **Unit aware** - US flow units mean feet and inches, SI units mean metres
  and millimetres, exactly like EPANET's own INP convention.

### Analysis

- Steady-state and **extended-period simulation**, with tank levels integrated
  between periods.
- **Hazen-Williams**, **Darcy-Weisbach** (Colebrook-White plus laminar) and
  **Chezy-Manning** headloss.
- Pipes, **pumps** with affinity laws, **PRV / PSV / PBV / FCV / TCV / GPV**
  valves, emitters.
- **Simple controls** (`LINK x OPEN/CLOSED IF NODE y ABOVE/BELOW z`, `AT TIME`,
  `AT CLOCKTIME`) and **tank volume curves**.

### Results

- Heads, pressures, demands, flows, velocities, headlosses and statuses are
  written back into the layer attribute tables as real fields.
- **Extended-period browser** - a slider steps through every stored period.
- **Graduated theming** - one click colours nodes by pressure and links by
  velocity.

### Quality control

- **Model validation** before solving: unconnected or isolated nodes, no
  reservoir/tank, zero diameters, bad tank levels, dangling controls, pumps
  without curves.
- **Result validation** afterwards: negative and low pressures, tanks at their
  limits.
- **Hydraulic sector classification** (types A-D: supplied, source without
  demand, unsupplied demand, isolated without demand).

### Project workflow

- Create a project: directory, name, data format (GeoPackage / Shapefile /
  GeoJSON), CRS.
- Reopen it later (with a recent-projects list), back it up as a ZIP, or clone
  it. A project manager lists every known project to open, back up or delete.
- Patterns, curves, controls, demands and named **scenarios** are stored with
  the project and edited from dedicated dialogs.

---

## Quick start

1. Install the plugin (see below) and open **Hydraulic Modeler** from the
   toolbar.
2. In the **Project** group pick a directory, a name, a data format and the
   CRS, then press **Create project**. The node and link layers are created
   and added to QGIS (one layer per element type by default).
3. Digitise your network, or press **Import INP** to load an EPANET model.
4. Choose flow units, headloss formula and duration, then **Load from layers**
   and **Run analysis**.
5. **Write results** to add the result fields to the layers, and **Theme
   results** to colour them.
6. **Export INP...** writes the model back out for EPANET or for sharing.

### Installing

- From the QGIS plugin manager once published, or
- *Plugins ▸ Manage and Install Plugins ▸ Install from ZIP* with a packaged
  build of this repository, or
- copy the repository folder into your QGIS profile's
  `python/plugins` directory and restart QGIS.

Requirements: QGIS 3.x. `numpy` is used for the linear algebra; `scipy` is used
for sparse solving when it is available and is otherwise not needed.

---

## Interfaces

The same engine is reachable three ways.

**1. The dock widget** - the graphical workflow described above.

**2. Python API** - from any Python with numpy:

```python
from core import read_inp, HydraulicSolver

net = read_inp("network.inp")
solver = HydraulicSolver(net)
solver.solve()                      # or solver.run_extended() for a time run

for node in net.nodes:
    print(node.id, node.head, node.pressure_head)
for link in net.links:
    print(link.id, link.flow, link.headloss)
```

**3. EPANET Toolkit facade** - `core/toolkit.py` mirrors the classic
`epanet2.dll` call surface, so existing automation can be pointed at it:

```python
from core import EpanetToolkit, constants as C

tk = EpanetToolkit()
tk.ENopen("network.inp", "")
tk.ENsolveH()
print(tk.ENgetnodevalue(2, C.EN_HEAD))
tk.ENclose()
```

---

## Project layout

```
hydraulic_modeler/
  __init__.py                          classFactory
  hydraulic_modeler.py                 plugin entry point, toolbar and menu
  hydraulic_modeler_dockwidget.py      dock widget logic
  hydraulic_modeler_dockwidget_base.ui
  element_dialog.py                    property editor with element browser
  pattern_curve_dialog.py              pattern and curve editor
  control_dialog.py                    simple-control editor
  demand_dialog.py                     demand manager (with CSV import/export)
  scenario_dialog.py                   scenario manager
  core/
    constants.py    EN_* constants and unit tables
    units.py        display-unit conversions
    model.py        Network, Node, Link, Pattern, Curve, Control, ...
    headloss.py     headloss formulas, pump and valve curves
    inp.py          INP reader and writer
    solver.py       Global Gradient Algorithm solver (steady state + EPS)
    toolkit.py      EPANET Toolkit compatible facade
    qgis_io.py      QGIS layer <-> Network bridge
    validate.py     model and result checks
    sectors.py      hydraulic sector classification
    theming.py      graduated symbology helpers
    project.py      project creation, storage, import/export, scenarios
  dev/               reference networks, the independent oracle and the tests
```

---

## Validation

The solver is checked against an **independent Newton solver** written directly
on the coupled `(H, Q)` equations with an analytic Jacobian and a damped line
search (`dev/oracle.py`), sharing no code with the engine. Worst-case
disagreement across the reference networks:

| network  | worst head difference | worst flow difference |
|----------|-----------------------|-----------------------|
| net2.inp | 3.35e-06 ft           | 1.15e-07 cfs          |
| net4.inp | 1.42e-14 ft           | 2.78e-17 cfs          |
| test.inp | 0.00e+00 ft           | 5.30e-14 cfs          |

Tank volume integration, pattern handling, pump curves, control handling and
the INP round-trip are covered by the engine test suite.

---

## Development

Two runnable check suites live in `dev/`:

```bash
python dev/selftest.py                 # engine checks, no QGIS needed
python-qgis-ltr.bat dev/qgis_smoke.py   # dock widget and layer IO in real QGIS
```

Both print one line per check and exit non-zero on failure. `dev/oracle.py`
compares the solver against the independent formulation.

---

## Limitations

- Hydraulics only: water quality (age, trace, chemical transport) is not
  simulated; the toolkit quality calls return error 251.
- Simple controls and rule-based controls are both applied, but the
  `FILLTIME`, `DRAINTIME` and `POWER` rule premises are rejected with an
  explicit message instead of being evaluated.
- Pumps defined only by `POWER` keep that value as data, but the solver does
  not model constant-power pumps yet.
- A pump's head-curve association is kept in per-element layer-set projects;
  the compact links layer has no `curve` field, so it is lost there.
- PRV/PSV/PBV/FCV status review during iteration is a fixed-point update and
  can be less robust than EPANET's on hard valve configurations.
- Digital-twin elements (service connections, shut-off valves, meters, sensor
  and field data) are not modelled yet.
- The panel's Drawing group forwards to QGIS's own editing tools; its
  interactive behaviour still needs a human click-through to be verified.
- Pump efficiency comes from the pump's efficiency curve (`[ENERGY] PUMP id
  EFFIC curve`) when the model defines one; reported energy otherwise assumes
  75% efficiency.

---

## Why pure Python

The reference EPANET installation used while writing this was 32-bit
(`epanet2.dll` is a PE32 i386 image) while every available Python was 64-bit,
so the DLL cannot be loaded through `ctypes`. Rather than require a 32-bit
interpreter, the engine was reimplemented in numpy/scipy and validated against
an independent solver - and the result also runs on Linux and macOS, where
EPANET's Windows binaries do not.

---

## License

[MIT](LICENSE). Built by Rahul VS on the EPANET data model.
