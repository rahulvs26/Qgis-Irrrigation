"""Self-contained checks for the hydraulic engine (no QGIS required).

Run with any Python that has numpy::

    python dev/selftest.py

The script prints one line per check and exits non-zero if anything fails, so
it can also be used from CI.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from core import read_inp, write_inp                    # noqa: E402
from core import constants as C                        # noqa: E402
from core import validate as VAL                       # noqa: E402
from core.model import Network, Node, Link, Curve      # noqa: E402
from core.solver import HydraulicSolver                 # noqa: E402
from core.toolkit import EpanetToolkit                  # noqa: E402
from core.sectors import classify_sectors, sector_summary  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  ok    %s" % name)
    else:
        print("  FAIL  %s  %s" % (name, detail))
        FAILS.append(name)


def approx(a, b, tol=1.0e-6):
    return abs(a - b) <= tol


MINI_INP = """\
[TITLE]
mini network

[JUNCTIONS]
 J1  100  50
 J2   90  25

[RESERVOIRS]
 R1  150

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  J1  J2   800  10  120  0  Open

[PATTERNS]
 PX  1.0 2.0 0.5

[OPTIONS]
 UNITS                GPM
 HEADLOSS             H-W
 DEMAND MULTIPLIER    1.5
 EMITTER EXPONENT     0.6
 SPECIFIC GRAVITY     0.98
 PATTERN              PX
 TRIALS               55
 ACCURACY             0.0001

[CONTROLS]
 LINK P2 CLOSED IF NODE J2 BELOW 95

[END]
"""


def _write_temp(text, name="_selftest.inp"):
    path = os.path.join(HERE, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def test_options():
    print("[OPTIONS] parsing")
    path = _write_temp(MINI_INP)
    try:
        net = read_inp(path)
    finally:
        os.remove(path)
    o = net.options
    check("flow units", o.flow_units == C.EN_GPM)
    check("headloss formula", o.headloss == C.EN_HW)
    check("DEMAND MULTIPLIER", approx(o.demand_multiplier, 1.5),
          o.demand_multiplier)
    check("EMITTER EXPONENT", approx(o.emitter_expon, 0.6), o.emitter_expon)
    check("SPECIFIC GRAVITY", approx(o.specific_gravity, 0.98),
          o.specific_gravity)
    check("TRIALS", o.trials == 55, o.trials)
    check("ACCURACY", approx(o.accuracy, 0.0001), o.accuracy)
    check("default pattern", o.default_pattern == "PX", o.default_pattern)
    check("default pattern applied",
          all(n.pattern == "PX" for n in net.nodes if n.is_junction),
          [n.pattern for n in net.nodes])
    check("pattern factors", net.get_pattern("PX").factors == [1.0, 2.0, 0.5],
          net.get_pattern("PX").factors)
    check("control parsed", len(net.controls) == 1, len(net.controls))
    check("control grade in feet",
          approx(net.controls[0].grade, 95.0), net.controls[0].grade)


def test_steady_state():
    print("Steady-state solution (net2.inp)")
    net = read_inp(os.path.join(HERE, "net2.inp"))
    solver = HydraulicSolver(net)
    solver.solve()
    # reference values from the independent Newton oracle
    check("J2 head", approx(net.get_node("J2").head, 126.80979, 1.0e-4),
          net.get_node("J2").head)
    check("P1 flow", approx(net.get_link("P1").flow, 0.78047, 1.0e-5),
          net.get_link("P1").flow)
    check("reservoir head", approx(net.get_node("R1").head, 140.0),
          net.get_node("R1").head)
    check("tank head", approx(net.get_node("T1").head, 125.0),
          net.get_node("T1").head)
    balance = {}
    for link in net.links:
        a, b = net.nodes[link.n1], net.nodes[link.n2]
        if b.is_junction:
            balance[b.id] = balance.get(b.id, 0.0) + link.flow
        if a.is_junction:
            balance[a.id] = balance.get(a.id, 0.0) - link.flow
    worst = max(abs(balance[n.id] - n.demand)
                for n in net.nodes if n.is_junction)
    check("continuity at every junction", worst < 1.0e-8, worst)


def test_extended_period():
    print("Extended-period simulation (net3.inp)")
    net = read_inp(os.path.join(HERE, "net3.inp"))
    solver = HydraulicSolver(net)
    periods = solver.run_extended()
    check("periods recorded", len(periods) == net.times.periods,
          (len(periods), net.times.periods))
    check("period count", net.times.periods == 5, net.times.periods)
    check("tank filled", net.get_node("T1").tank_level > 10.0,
          net.get_node("T1").tank_level)
    pump = net.get_link("PU1")
    check("pump adds head", -pump.headloss > 0.0, pump.headloss)
    check("pump flow positive", pump.flow > 0.0, pump.flow)


def test_roundtrip():
    print("INP write/read round trip")
    path = _write_temp(MINI_INP, "_selftest_rt.inp")
    out = os.path.join(HERE, "_selftest_out.inp")
    try:
        net = read_inp(path)
        write_inp(net, out)
        net2 = read_inp(out)
        check("demand multiplier kept",
              approx(net2.options.demand_multiplier, 1.5),
              net2.options.demand_multiplier)
        check("specific gravity kept",
              approx(net2.options.specific_gravity, 0.98),
              net2.options.specific_gravity)
        check("control grade kept",
              approx(net2.controls[0].grade, 95.0),
              net2.controls[0].grade)
        check("node count kept", net2.node_count == net.node_count)
        check("link count kept", net2.link_count == net.link_count)
    finally:
        for p in (path, out):
            if os.path.exists(p):
                os.remove(p)


def test_toolkit():
    print("Toolkit facade")
    tk = EpanetToolkit()
    path = os.path.join(HERE, "net2.inp")
    check("ENopen", tk.ENopen(path, "") == 0)
    check("ENsolveH", tk.ENsolveH() == 0)
    j2 = tk.ENgetnodeindex("J2")
    check("ENgetnodevalue head",
          approx(tk.ENgetnodevalue(j2, C.EN_HEAD), 126.80979, 1.0e-4),
          tk.ENgetnodevalue(j2, C.EN_HEAD))
    check("ENgetcount nodes", tk.ENgetcount(C.EN_NODECOUNT) == 7,
          tk.ENgetcount(C.EN_NODECOUNT))
    check("ENgetversion", tk.ENgetversion() == 20012, tk.ENgetversion())
    check("ENgeterror", "Undefined" in tk.ENgeterror(203))
    tk.ENclose()
    check("closed", tk.ENclose() == 0)


def test_tank_volume_curve():
    print("Tank volume curve")
    net = Network()
    net.options.flow_units = C.EN_GPM
    r = Node("R", C.EN_RESERVOIR)
    r.elev = 110.0
    net.add_node(r)
    j = Node("J", C.EN_JUNCTION)
    j.elev = 100.0
    net.add_node(j)
    t = Node("T", C.EN_TANK)
    t.elev = 100.0
    t.tank_level = 5.0
    t.tank_minlevel, t.tank_maxlevel = 0.0, 10.0
    cv = Curve("VC")
    cv.points = [(0.0, 0.0), (5.0, 500.0), (10.0, 2000.0)]  # (level, volume)
    t.tank_volcurve = cv
    t.tank_minvol, t.tank_maxvol = 0.0, 2000.0
    net.add_node(t)
    p = Link("P", C.EN_PIPE, net.get_node("R").index, net.get_node("J").index)
    p.length, p.diameter, p.roughness = 100.0, 12.0, 120.0
    net.add_link(p)
    p2 = Link("P2", C.EN_PIPE, net.get_node("J").index, net.get_node("T").index)
    p2.length, p2.diameter, p2.roughness = 100.0, 12.0, 120.0
    net.add_link(p2)
    solver = HydraulicSolver(net)
    check("area at 2.5 ft", approx(solver._tank_area(t, 2.5), 100.0, 1.0e-6),
          solver._tank_area(t, 2.5))
    check("area at 7.5 ft", approx(solver._tank_area(t, 7.5), 300.0, 1.0e-6),
          solver._tank_area(t, 7.5))
    check("volume at 7.5 ft", approx(solver._tank_volume(t, 7.5), 1250.0),
          solver._tank_volume(t, 7.5))
    check("level for 1250", approx(solver._tank_level(t, 1250.0), 7.5),
          solver._tank_level(t, 1250.0))


POWER_INP = """\
[JUNCTIONS]
 J1  100  50

[RESERVOIRS]
 R1  150

[TANKS]
 T1  100  10  0  20  30  0  VC

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  J1  T1   800  10  120  0  Open

[PUMPS]
 PU1  R1  J1  POWER 50

[CURVES]
 VC  0   0
 VC  10  1000
 VC  20  4000

[OPTIONS]
 UNITS                GPM
 HEADLOSS             H-W
"""


def test_power_and_volume_curve_roundtrip():
    print("Pump power and tank volume curve")
    path = _write_temp(POWER_INP, "_selftest_power.inp")
    out = _write_temp("", "_selftest_power_out.inp")
    try:
        net = read_inp(path)
        check("pump power read", approx(net.get_link("PU1").power, 50.0),
              net.get_link("PU1").power)
        vol = net.get_node("T1").tank_volcurve
        check("tank volume curve read",
              vol is not None and len(vol.points) == 3, vol)
        write_inp(net, out)
        again = read_inp(out)
        check("pump power survives an INP round trip",
              approx(again.get_link("PU1").power, 50.0),
              again.get_link("PU1").power)
        vol = again.get_node("T1").tank_volcurve
        check("tank volume curve survives an INP round trip",
              vol is not None and len(vol.points) == 3, vol)
    finally:
        for p in (path, out):
            if p and os.path.exists(p):
                os.remove(p)


def test_period_browser():
    print("Period results")
    net = read_inp(os.path.join(HERE, "net3.inp"))
    HydraulicSolver(net).run_extended()
    check("period count", net.period_count == 5, net.period_count)
    t0, nodes0, links0 = net.results_at(0)
    t_end, nodes_end, _ = net.results_at(net.period_count - 1)
    check("first time", t0 == 0, t0)
    check("last time", t_end == 4 * 3600, t_end)
    h0 = dict((n.id, h) for n, h, _d in nodes0)["T1"]
    h_end = dict((n.id, h) for n, h, _d in nodes_end)["T1"]
    check("tank head changed", h_end > h0, (h0, h_end))
    check("index clamped", net.results_at(999)[0] == t_end)
    check("headloss stored", all(hl == hl for _l, _q, _s, hl in links0))
    check("demand stored", all(d == d for _n, _h, d in nodes0))


def test_validation():
    print("Model validation")
    net = read_inp(os.path.join(HERE, "net2.inp"))
    issues = VAL.validate_network(net)
    errors = [str(i) for i in issues if i.level == VAL.ERROR]
    check("net2 has no errors", not errors, errors)

    net = read_inp(os.path.join(HERE, "net2.inp"))
    orphan = Node("ORPHAN", C.EN_JUNCTION)
    net.add_node(orphan)
    codes = {i.code for i in VAL.validate_network(net)}
    check("unconnected node found", "unconnected" in codes, codes)

    net = read_inp(os.path.join(HERE, "net2.inp"))
    for n in net.nodes:
        n.type = C.EN_JUNCTION
    codes = {i.code for i in VAL.validate_network(net)}
    check("missing fixed head", "no-fixed-head" in codes, codes)

    net = read_inp(os.path.join(HERE, "net2.inp"))
    net.links[0].diameter = 0.0
    codes = {i.code for i in VAL.validate_network(net)}
    check("zero diameter", "no-diameter" in codes, codes)

    net = read_inp(os.path.join(HERE, "net2.inp"))
    net.get_node("T1").tank_minlevel = 30.0
    net.get_node("T1").tank_maxlevel = 10.0
    codes = {i.code for i in VAL.validate_network(net)}
    check("bad tank levels", "tank-levels" in codes, codes)

    # result validation: starve the network so pressures go negative
    net = read_inp(os.path.join(HERE, "net2.inp"))
    net.get_node("R1").elev = 90.0
    HydraulicSolver(net).solve()
    results = VAL.validate_results(net)
    codes = {i.code for i in results}
    check("negative pressure flagged", "negative-pressure" in codes, codes)
    check("summary text", "warning" in VAL.summary(results),
          VAL.summary(results))


def test_sectors():
    print("Hydraulic sectors")
    net = read_inp(os.path.join(HERE, "net2.inp"))
    sectors = classify_sectors(net)
    check("net2 is one sector", len(sectors) == 1, len(sectors))
    check("net2 sector is type A", sectors[0].kind == "A", sectors[0].kind)
    check("net2 sector holds all nodes", len(sectors[0]) == net.node_count,
          len(sectors[0]))
    check("summary text", sector_summary(sectors) == "1 x A",
          sector_summary(sectors))

    net = read_inp(os.path.join(HERE, "net2.inp"))
    for node in net.nodes:
        node.base_demand = 0.0
    check("source without demand is type B",
          classify_sectors(net)[0].kind == "B")

    net = read_inp(os.path.join(HERE, "net2.inp"))
    for node in net.nodes:
        node.type = C.EN_JUNCTION
    kinds = [s.kind for s in classify_sectors(net)]
    check("demand without source is type C", kinds == ["C"], kinds)

    net = read_inp(os.path.join(HERE, "net2.inp"))
    for node in net.nodes:
        node.type = C.EN_JUNCTION
        node.base_demand = 0.0
    check("no source and no demand is type D",
          classify_sectors(net)[0].kind == "D")

    net = read_inp(os.path.join(HERE, "net2.inp"))
    net.links[0].init_status = C.EN_CLOSED
    split = classify_sectors(net)
    check("closing a link splits the network", len(split) > 1, len(split))
    check("closed link is not in a sector",
          net.links[0].id not in [lid for s in split for lid in s.link_ids],
          [s.link_ids for s in split])


RULE_INP = """\
[JUNCTIONS]
 J1  100  50
 J2   90  25

[RESERVOIRS]
 R1  150

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  J1  J2   800  10  120  0  Open
 P3  J1  J2   800  10  120  0  Open

[RULES]
RULE 1
IF SYSTEM TIME >= 2:00
AND NODE J2 PRESSURE ABOVE 1
THEN PIPE P3 STATUS IS CLOSED
PRIORITY 1

RULE 2
IF NODE J1 PRESSURE BELOW 0
THEN PIPE P2 STATUS IS CLOSED
ELSE PIPE P2 STATUS IS OPEN

[OPTIONS]
 UNITS                GPM
 HEADLOSS             H-W

[TIMES]
 DURATION             4:00
 HYDRAULIC TIMESTEP   1:00
"""


def test_rules():
    from core.rules import check_rules
    path = _write_temp(RULE_INP, "_selftest_rules.inp")
    net = read_inp(path)
    check("rules are read", len(net.rules) == 2, len(net.rules))
    check("rules reference real objects", not check_rules(net),
          check_rules(net))
    HydraulicSolver(net).run_extended()
    p3 = net.get_link("P3").index
    q = [abs(p["link_flow"][p3]) for p in net.periods]
    check("rule leaves P3 open before 2:00", q[0] > 1e-6 and q[1] > 1e-6, q)
    check("rule closes P3 from 2:00", q[2] < 1e-9 and q[4] < 1e-9, q)
    out = _write_temp("", "_selftest_rules_out.inp")
    write_inp(net, out)
    again = read_inp(out)
    check("rules survive an INP round trip",
          [r.text for r in again.rules] == [r.text for r in net.rules])
    bad = read_inp(_write_temp(RULE_INP.replace("THEN PIPE P3",
                                                "THEN PIPE PX"),
                               "_selftest_rules_bad.inp"))
    check("unknown link in a rule is reported", bool(check_rules(bad)))
    for p in (path, out, bad.options.inp_file):
        if p and os.path.exists(p):
            os.remove(p)


CLOCK_INP = """\
[JUNCTIONS]
 J1  100  50

[RESERVOIRS]
 R1  150

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  R1  J1   800  10  120  0  Open

[RULES]
RULE 1
IF SYSTEM CLOCKTIME >= 2:00
THEN PIPE P2 STATUS IS CLOSED
ELSE PIPE P2 STATUS IS OPEN

[OPTIONS]
 UNITS                GPM
 HEADLOSS             H-W

[TIMES]
 DURATION             4:00
 HYDRAULIC TIMESTEP   1:00
 START CLOCKTIME      11:00 PM
"""


def test_start_clocktime():
    """Rules CLOCKTIME must follow START CLOCKTIME, not the report start."""
    path = _write_temp(CLOCK_INP, "_selftest_clock.inp")
    net = read_inp(path)
    check("start clocktime is read",
          net.times.start_clocktime == 23 * 3600,
          net.times.start_clocktime)
    check("start clocktime leaves the pattern start alone",
          net.times.pattern_start == 0, net.times.pattern_start)
    HydraulicSolver(net).run_extended()
    p2 = net.get_link("P2").index
    q = [abs(p["link_flow"][p2]) for p in net.periods]
    # 11 PM + 0:00 is past 2:00, so the rule closes P2 in the first period.
    check("rule clocktime uses the start clock", q[0] < 1e-9, q)
    check("rule clocktime reopens P2 after midnight", q[1] > 1e-6, q)
    out = _write_temp("", "_selftest_clock_out.inp")
    write_inp(net, out)
    again = read_inp(out)
    check("start clocktime survives an INP round trip",
          again.times.start_clocktime == 23 * 3600,
          again.times.start_clocktime)
    for p in (path, out):
        if p and os.path.exists(p):
            os.remove(p)


def _rule_net(lines, valve_status=None):
    """Small in-memory network with one valve V1 and one pipe P1."""
    from core.rules import Rule, RuleEngine
    net = Network()
    net.add_node(Node("J1", C.EN_JUNCTION))
    net.add_node(Node("J2", C.EN_JUNCTION))
    valve = Link("V1", C.EN_PRV, 0, 1)
    if valve_status is not None:
        valve.init_status = valve_status
    net.add_link(valve)
    net.add_link(Link("P1", C.EN_PIPE, 0, 1))
    net.rules = [Rule("1", lines)]
    return net, RuleEngine(net)


def test_rule_premises():
    from core.model import EpanetError
    from core.rules import Rule, CompiledRule

    net, eng = _rule_net(["IF VALVE V1 STATUS IS ACTIVE",
                          "THEN PIPE P1 STATUS IS CLOSED"])
    check("STATUS ACTIVE matches an open valve",
          eng.step(0) and net.get_link("P1").init_status == C.EN_CLOSED)

    net, eng = _rule_net(["IF VALVE V1 STATUS IS ACTIVE",
                          "THEN PIPE P1 STATUS IS CLOSED"],
                         valve_status=C.EN_CLOSED)
    check("STATUS ACTIVE is false for a closed valve", not eng.step(0))

    net, eng = _rule_net(["IF VALVE V1 STATUS IS ACTIVE",
                          "THEN PIPE P1 STATUS IS CLOSED"])
    net.get_link("V1").type = C.EN_PIPE
    check("STATUS ACTIVE is false for a pipe", not eng.step(0))

    for word, premise in (("FILLTIME", "TANK T1 FILLTIME > 1"),
                          ("DRAINTIME", "TANK T1 DRAINTIME > 1"),
                          ("POWER", "PUMP PU1 POWER > 1")):
        try:
            CompiledRule(Rule("1", ["IF " + premise,
                                    "THEN PIPE P1 STATUS IS CLOSED"]))
            msg = ""
        except EpanetError as exc:
            msg = str(exc)
        check("%s gives a clear message" % word,
              word in msg and "not supported" in msg, msg)


def test_valve_setting_units():
    print("Valve settings in display units")
    from core.units import (Units, link_setting_to_display,
                            link_setting_from_display)
    # PRV settings are psi with US flow units and metres of head with SI.
    for flow_units, factor, shown in ((C.EN_GPM, 0.4333, 40.0),
                                      (C.EN_LPS, 0.3048, 30.0)):
        u = Units(flow_units)
        valve = Link("V", C.EN_PRV, 0, 0)
        valve.setting = link_setting_from_display(valve, shown, u)
        check("%s valve setting is head"
              % u.flow_unit_name, approx(valve.setting, shown / factor),
              valve.setting)
        check("%s valve setting shown again"
              % u.flow_unit_name,
              approx(link_setting_to_display(valve, u), shown),
              link_setting_to_display(valve, u))
    u = Units(C.EN_GPM)
    fcv = Link("F", C.EN_FCV, 0, 0)
    fcv.setting = link_setting_from_display(fcv, 500.0, u)
    check("FCV setting is a flow", approx(fcv.setting, 500.0 / u.flow),
          fcv.setting)
    pump = Link("PU", C.EN_PUMP, 0, 0)
    pump.setting = 0.8
    check("pump speed is not converted",
          link_setting_to_display(pump, u) == 0.8 and
          link_setting_from_display(pump, 0.8, u) == 0.8)


PUMP_INP = """\
[JUNCTIONS]
 J1  100  0
 J2   90  0

[RESERVOIRS]
 R1  150

[PIPES]
 P1  R1  J1  100  12  120  0  Open

[PUMPS]
 PU1  J1  J2  HEAD CH1

[CURVES]
 CH1  0    120
 CH1  500  100
 CH1  1000 60
 CE1  0    60
 CE1  500  85
 CE1  1000 40

[ENERGY]
 PUMP  PU1  EFFIC  CE1

[OPTIONS]
 UNITS     GPM
 HEADLOSS  H-W

[END]
"""


def test_pump_efficiency():
    print("Pump efficiency curve")
    path = _write_temp(PUMP_INP, "_selftest_pump.inp")
    try:
        net = read_inp(path)
    finally:
        os.remove(path)
    pump = net.get_link("PU1")
    curve = pump.effic_curve
    check("efficiency curve attached", curve is not None, curve)
    # X is converted to internal cfs, Y stays a percentage
    check("curve X converted",
          approx(curve.points[1][0], 500.0 / 448.831, 1.0e-6),
          curve.points[1][0])
    check("curve Y kept", approx(curve.points[1][1], 85.0), curve.points[1][1])

    tk = EpanetToolkit()
    pump.flow = 500.0 / 448.831            # exactly the middle curve point
    check("efficiency from curve",
          approx(tk._pump_efficiency(pump), 0.85, 1.0e-6),
          tk._pump_efficiency(pump))
    pump.effic_curve = None
    check("efficiency default", approx(tk._pump_efficiency(pump), 0.75),
          tk._pump_efficiency(pump))

    # energy is lower with the curve's 85 % than with the 75 % default
    pump.effic_curve = curve
    pump.headloss = -50.0
    with_curve = tk._energy(pump)
    pump.effic_curve = None
    without = tk._energy(pump)
    check("energy uses the curve", with_curve < without,
          (with_curve, without))
    check("energy value",
          approx(with_curve, without * 0.75 / 0.85, 1.0e-6),
          (with_curve, without))


def test_package():
    print("Packaging")
    import shutil
    import zipfile
    from build_zip import build

    out = os.path.join(HERE, "_tmp_pkg")
    os.makedirs(out, exist_ok=True)
    try:
        path, entries = build(out)
        check("zip created", os.path.exists(path), path)
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            bad = archive.testzip()
        check("zip is valid", bad is None, bad)
        check("has plugin init", "hydraulic_modeler/__init__.py" in names)
        check("has entry module",
              "hydraulic_modeler/hydraulic_modeler.py" in names)
        check("has solver", "hydraulic_modeler/core/solver.py" in names)
        check("has metadata", "hydraulic_modeler/metadata.txt" in names)
        check("has ui",
              "hydraulic_modeler/hydraulic_modeler_dockwidget_base.ui"
              in names)
        check("no dev files",
              not any(n.startswith("hydraulic_modeler/dev/") for n in names))
        check("no caches", not any("__pycache__" in n for n in names))
        check("single package folder",
              {n.split("/")[0] for n in names} == {"hydraulic_modeler"},
              {n.split("/")[0] for n in names})
    finally:
        shutil.rmtree(out, ignore_errors=True)


def main():
    test_options()
    test_steady_state()
    test_extended_period()
    test_roundtrip()
    test_toolkit()
    test_tank_volume_curve()
    test_power_and_volume_curve_roundtrip()
    test_valve_setting_units()
    test_period_browser()
    test_validation()
    test_sectors()
    test_pump_efficiency()
    test_package()
    test_rules()
    test_start_clocktime()
    test_rule_premises()
    print()
    if FAILS:
        print("%d check(s) FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
