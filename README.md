# Hydraulic Modeler

A QGIS plugin for hydraulic analysis of pressurised water distribution and
irrigation networks. The plugin bundles a **pure-Python implementation of the
EPANET 2 hydraulic engine**, so it runs on any platform without the 32-bit
`epanet2.dll`, the `Epanet2w.exe` GUI, or any other compiled dependency.

## Why pure Python

The reference EPANET installation on this machine is 32-bit (`epanet2.dll` is a
PE32 i386 image), while every Python available here is 64-bit, so the DLL
cannot be loaded through `ctypes`. Rather than require a 32-bit interpreter,
the engine was reimplemented in numpy/scipy only and validated against an
independent solver.

## Features

- **Model sources**
  - EPANET `.inp` files (reader and writer, full section coverage)
  - QGIS layers: a nodes point layer plus a links line layer, with
    case-insensitive field aliases (`id`, `elevation`, `demand`, `from`, `to`,
    `length`, `diameter`, `roughness`, ...). A link layer only needs an ID:
    missing FROM/TO values are snapped to the nearest node from the link
    geometry
- **Analysis**
  - Steady-state and extended-period simulation (tank levels integrate
    between periods)
  - Hazen-Williams, Darcy-Weisbach (Colebrook-White plus laminar) and
    Chezy-Manning headloss
  - Pipes, pumps with affinity laws, PRV / PSV / PBV / FCV / TCV / GPV valves,
    emitters
  - Simple controls (`LINK x OPEN/CLOSED IF NODE y ABOVE/BELOW z`,
    `AT TIME`, `AT CLOCKTIME`)
  - Tank volume curves
- **Results**
  - Heads, pressures, demands, flows, velocities, headlosses and statuses are
    written back to the layer attribute tables
  - Extended-period results browser: a slider steps through every stored period
  - On-screen summary tables in the dock widget
- **Validation**
  - Before solving: unconnected or isolated nodes, no reservoir/tank,
    zero diameters, bad tank levels, dangling controls, pumps without curves
  - After solving: negative and low pressures, tanks at their limits
  - Hydraulic sector classification (types A-D: supplied, source without
    demand, unsupplied demand, isolated without demand)
  - Findings are grouped by severity in the Validation tab
- **Theming**
  - One click applies graduated symbology to the result fields
    (pressure on nodes, velocity on links) with configurable ramps
- **EPANET Toolkit API**
  `core/toolkit.py` exposes the classic `EN*` call surface (`ENopen`,
  `ENsolveH`, `ENgetnodevalue`, `ENgetcurve`, ...) backed by the same engine,
  so code written against `epanet2.dll` can be pointed at it directly.

## Install

Copy the `hydraulic_modeler` folder into your QGIS profile plugins directory,
or install the packaged zip through *Plugins ▸ Manage and Install Plugins ▸
Install from ZIP*.

The plugin requires QGIS 3.x. numpy is used for the linear algebra; scipy is
used for sparse solving when it is available and is otherwise not needed.

## Using it

### Starting a project

1. Open the plugin from the *Hydraulic Modeler* toolbar button.
2. In the **Project** group pick a directory, type a name, choose the data
   format (GeoPackage, Shapefile or GeoJSON), set the CRS and press
   **Create project**. That writes the node and link layers, a
   `project.json` holding the settings, and a QGIS project file into the
   directory, and adds the layers to QGIS.
3. Digitise nodes and links in the new layers, or pull in an existing model
   with **Import INP** and write it back out with **Export INP...**.
4. **Open project...** reopens a saved project (the last ones are listed in
   the **Recent** combo) and **Backup** zips it. **Patterns and curves...**
   edits the non-spatial model data stored with the project.

You can also skip this and work on layers that already exist.

### Analysing

4. Choose flow units, headloss formula and (for a time simulation) duration.
5. Pick the nodes and links layers and press **Load from layers**, or press
   **Open INP...** for an EPANET model.
6. Press **Run analysis**; the summary appears in the panel, and the
   Validation tab lists any problems. For a time simulation the period slider
   steps through the results.
7. Press **Write results** to add the result fields to your layers, then
   **Theme results** to colour them by pressure and velocity.
8. **Edit element...** opens the properties of the selected feature, with a
   browser that jumps to the connected elements (a node's pipes, a pipe's
   nodes).
9. **Demands...** edits the base demand and pattern of every junction, with
   CSV import and export.
10. **Scenarios...** stores the current demands, link properties, patterns,
    curves, controls and options under a name and restores them later.

## Validation

The solver was checked against an independent Newton solver written directly on
the coupled `(H, Q)` equations with an analytic Jacobian and a damped line
search (`dev/oracle.py`). Worst-case disagreement across the reference
networks:

| network  | worst head difference | worst flow difference |
|----------|-----------------------|-----------------------|
| net2.inp | 3.35e-06 ft           | 1.15e-07 cfs          |
| net4.inp | 1.42e-14 ft           | 2.78e-17 cfs          |
| test.inp | 0.00e+00 ft           | 5.30e-14 cfs          |

Tank volume integration, pattern handling, pump curves and the INP
round-trip were verified separately.

Two runnable check suites live in `dev/`:

```bash
python dev/selftest.py                 # engine checks, no QGIS needed
python-qgis-ltr.bat dev/qgis_smoke.py   # dock widget and layer IO checks
```

Both print one line per check and exit non-zero on failure.

## Layout

```
hydraulic_modeler/
  __init__.py                     classFactory
  hydraulic_modeler.py            plugin entry, toolbar/menu
  hydraulic_modeler_dockwidget.py dock widget logic
  hydraulic_modeler_dockwidget_base.ui
  core/
    constants.py   EN_* constants, unit tables
    units.py       display-unit conversions
    model.py       Network, Node, Link, Pattern, Curve, Control, ...
    headloss.py    headloss formulas and pump/valve curves
    inp.py         INP reader and writer
    solver.py      Global Gradient Algorithm solver (steady state + EPS)
    toolkit.py     EPANET Toolkit compatible facade
    qgis_io.py     QGIS layer <-> Network bridge
  dev/             validation: oracle, self-tests and reference INPs
  test/            Plugin Builder test scaffolding
```

## Notes and limitations

- Water quality simulation (age, trace, chemical transport) is not
  implemented; the toolkit quality calls return error 251.
- Rule-based controls are not applied (simple controls are).
- Pump efficiency curves are not modelled; energy is reported at 75%
  efficiency.
- PRV/PSV/PBV/FCV status review during iteration follows the standard
  fixed-point update, which can be less robust than EPANET's on hard valve
  configurations.
