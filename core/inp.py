# -*- coding: utf-8 -*-
"""EPANET INP file reader and writer.

Supports the EPANET 2.0 section set, including ``[COORDINATES]`` and
``[VERTICES]`` so networks round-trip to and from QGIS layers.
"""

import os
import re

from . import constants as C
from . import headloss as HL
from .model import (Network, Node, Link, Pattern, Curve, Control,
                    EpanetError)
from .units import Units
from .rules import parse_rules_section

SECTIONS = {
    "TITLE", "JUNCTIONS", "RESERVOIRS", "TANKS", "PIPES", "PUMPS",
    "VALVES", "EMITTERS", "DEMANDS", "PATTERNS", "CURVES", "STATUS",
    "CONTROLS", "RULES", "ENERGY", "QUALITY", "SOURCES", "REACTIONS",
    "MIXING", "OPTIONS", "TIMES", "REPORT", "COORDINATES", "VERTICES",
    "LABELS", "BACKDROP", "TAGS", "END",
}

# Sections whose lines are parsed representationally (we keep them verbatim)
VERBATIM_SECTIONS = {"LABELS", "BACKDROP", "TAGS", "ENERGY", "REPORT",
                     "REACTIONS", "MIXING", "SOURCES", "RULES", "QUALITY"}

# [OPTIONS] keys that EPANET writes as two words.
TWO_WORD_OPTIONS = frozenset((
    "DEMAND MODEL", "DEMAND MULTIPLIER", "SPECIFIC GRAVITY",
    "EMITTER EXPONENT", "HEADLOSS FORMULA", "MINIMUM PRESSURE",
    "REQUIRED PRESSURE",
))


def _strip_comment(line):
    """Remove a trailing ``;`` comment, honouring nothing else."""
    idx = line.find(";")
    if idx >= 0:
        line = line[:idx]
    return line.strip()


def _tokens(line):
    return _strip_comment(line).split()


def _as_float(tok, default=0.0):
    try:
        return float(tok)
    except (TypeError, ValueError):
        return default


def _is_number(tok):
    try:
        float(tok)
        return True
    except (TypeError, ValueError):
        return False


def _parse_multiplier(tok, default=1.0):
    """Parse a demand multiplier.

    ``[OPTIONS] DEMAND MULTIPLIER`` is numeric, but some files put a pattern
    id there instead; in that case keep the default rather than failing.
    """
    if _is_number(tok):
        return float(tok)
    return default


def clock_to_seconds(tok):
    """Convert ``H:MM`` / ``H:MM:SS`` / ``decimal hours`` to seconds.

    A trailing ``AM`` or ``PM`` is honoured, as EPANET allows it for clock
    times such as ``START CLOCKTIME 11:00 PM``.
    """
    if not tok:
        return 0
    s = str(tok).strip().upper()
    pm = s.endswith("PM")
    am = s.endswith("AM")
    if pm or am:
        s = s[:-2].strip()
    if ":" in s:
        parts = s.split(":")
        try:
            vals = [float(p) for p in parts]
        except ValueError:
            return 0
        while len(vals) < 3:
            vals.append(0.0)
        h, m, sec = vals[0], vals[1], vals[2]
        secs = h * 3600 + m * 60 + sec
    else:
        secs = _as_float(s) * 3600
    if pm and secs < 12 * 3600:
        secs += 12 * 3600
    if am and secs >= 12 * 3600:
        secs -= 12 * 3600
    return int(round(secs))


def seconds_to_clock(sec):
    """Format seconds as EPANET's ``H:MM:SS``."""
    sec = int(round(sec))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return "%d:%02d:%02d" % (h, m, s)


class InpReader(object):
    """Parse an EPANET .inp file into a :class:`Network`."""

    def __init__(self):
        self.net = Network()
        self._pending_demands = []
        self._pending_status = []
        self._pending_pump_curves = []
        self._dying = []

    # ------------------------------------------------------------------
    def read(self, filename):
        if not os.path.exists(filename):
            raise EpanetError(104)
        with open(filename, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        self.read_string(text)
        self.net.options.inp_file = filename
        return self.net

    # ------------------------------------------------------------------
    def read_string(self, text):
        net = self.net
        section = None
        raw = {}
        for lineno, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            if s.startswith("["):
                end = s.find("]")
                if end < 0:
                    continue
                name = s[1:end].strip().upper()
                section = name
                raw.setdefault(name, [])
                continue
            if s.startswith(";"):
                if section == "TITLE":
                    pass
                continue
            if section is None:
                continue
            raw.setdefault(section, []).append((lineno, line))

        self._raw = raw
        if "TITLE" in raw:
            for _ln, line in raw["TITLE"]:
                net.title.append(_strip_comment(line))

        self._read_options(raw.get("OPTIONS", []))
        self._read_times(raw.get("TIMES", []))
        self._read_patterns(raw.get("PATTERNS", []))
        self._read_curves(raw.get("CURVES", []))
        self._read_junctions(raw.get("JUNCTIONS", []))
        self._read_reservoirs(raw.get("RESERVOIRS", []))
        self._read_tanks(raw.get("TANKS", []))
        self._read_pipes(raw.get("PIPES", []))
        self._read_pumps(raw.get("PUMPS", []))
        self._read_energy(raw.get("ENERGY", []))
        self._read_valves(raw.get("VALVES", []))
        self._read_demands(raw.get("DEMANDS", []))
        self._read_emitters(raw.get("EMITTERS", []))
        self._read_status(raw.get("STATUS", []))
        self._read_controls(raw.get("CONTROLS", []))
        net.rules = parse_rules_section(raw.get("RULES", []))
        self._read_coordinates(raw.get("COORDINATES", []))
        self._read_vertices(raw.get("VERTICES", []))
        self._resolve()
        self._validate()
        return net

    # ------------------------------------------------------------------
    # options / times
    # ------------------------------------------------------------------
    def _read_options(self, rows):
        net = self.net
        o = net.options
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            key = tok[0].upper()
            val = tok[1]
            # EPANET writes some option names as two words; match those
            # before falling back to the single-token key.
            if len(tok) >= 3:
                two = key + " " + tok[1].upper()
                if two in TWO_WORD_OPTIONS:
                    key = two
                    val = tok[2]
            uval = val.upper()
            if key == "UNITS":
                o.flow_units = C.FLOW_UNIT_BY_NAME.get(uval, C.EN_GPM)
            elif key in ("HEADLOSS", "HEADLOSS FORMULA"):
                o.headloss = {"H-W": C.EN_HW, "HW": C.EN_HW,
                              "D-W": C.EN_DW, "DW": C.EN_DW,
                              "C-M": C.EN_CM, "CM": C.EN_CM}.get(uval, C.EN_HW)
            elif key == "TRIALS":
                o.trials = int(_as_float(val, 40))
            elif key == "ACCURACY":
                o.accuracy = _as_float(val, 0.001)
            elif key == "TOLERANCE":
                o.tolerance = _as_float(val, 0.01)
            elif key in ("EMITEXPON", "EMITTER EXPONENT"):
                o.emitter_expon = _as_float(val, 0.5)
            elif key in ("DEMANDMULT", "DEMAND MULTIPLIER"):
                o.demand_multiplier = _parse_multiplier(val, 1.0)
            elif key == "DEMAND MODEL":
                o.demand_model = uval
            elif key in ("MINPRESSURE", "MINIMUM PRESSURE"):
                o.min_pressure = _as_float(val, 0.0)
            elif key in ("REQUIREDPRESSURE", "REQUIRED PRESSURE"):
                o.req_pressure = _as_float(val, 0.0)
            elif key == "SPECIFIC GRAVITY":
                o.specific_gravity = _as_float(val, 1.0)
            elif key == "VISCOSITY":
                o.viscosity = _as_float(val, 1.0)
            elif key == "PATTERN":
                o.default_pattern = val
            elif key == "QUALITY":
                if uval in ("NONE",):
                    o.quality_type = C.EN_NONE
                elif uval in ("AGE",):
                    o.quality_type = C.EN_AGE
                elif uval in ("TRACE",):
                    o.quality_type = C.EN_TRACE
                else:
                    o.quality_type = C.EN_CHEM
                    o.chem_name = val

    def _read_times(self, rows):
        t = self.net.times
        # Keys are one or two words; the value may itself be two tokens
        # ("11:00 PM").
        two_word = ("HYDRAULIC TIMESTEP", "QUALITY TIMESTEP",
                    "PATTERN TIMESTEP", "PATTERN START", "REPORT TIMESTEP",
                    "REPORT START", "RULE TIMESTEP", "START CLOCKTIME")
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            key = tok[0].upper()
            if len(tok) > 2 and (key + " " + tok[1].upper()) in two_word:
                key = key + " " + tok[1].upper()
                val = " ".join(tok[2:])
            else:
                val = " ".join(tok[1:])
            if key == "DURATION":
                t.duration = clock_to_seconds(val)
            elif key == "HYDRAULIC TIMESTEP":
                t.hyd_step = clock_to_seconds(val) or 3600
            elif key == "QUALITY TIMESTEP":
                t.qual_step = clock_to_seconds(val)
            elif key == "PATTERN TIMESTEP":
                t.pattern_step = clock_to_seconds(val) or 3600
            elif key == "PATTERN START":
                t.pattern_start = clock_to_seconds(val)
            elif key == "REPORT TIMESTEP":
                t.report_step = clock_to_seconds(val) or 3600
            elif key == "REPORT START":
                t.report_start = clock_to_seconds(val)
            elif key == "RULE TIMESTEP":
                t.rule_step = clock_to_seconds(val) or 360
            elif key == "START CLOCKTIME":
                t.start_clocktime = clock_to_seconds(val)
            elif key == "STATISTIC":
                t.statistic = {"NONE": C.EN_SERIES, "SERIES": C.EN_SERIES,
                               "AVERAGE": C.EN_AVERAGE,
                               "MINIMUM": C.EN_MINIMUM,
                               "MAXIMUM": C.EN_MAXIMUM,
                               "RANGE": C.EN_RANGE}.get(
                                   val.upper(), C.EN_SERIES)

    # ------------------------------------------------------------------
    # patterns / curves
    # ------------------------------------------------------------------
    def _read_patterns(self, rows):
        net = self.net
        current = None
        for _ln, line in rows:
            tok = _tokens(line)
            if not tok:
                continue
            if _is_number(tok[0]):
                # continuation line: multipliers only
                if current is not None:
                    for v in tok:
                        if _is_number(v):
                            current.factors.append(_as_float(v, 1.0))
                continue
            current = net.get_pattern(tok[0])
            if current is None:
                current = Pattern(tok[0])
                net.add_pattern(current)
            for v in tok[1:]:
                if _is_number(v):
                    current.factors.append(_as_float(v, 1.0))

    def _read_curves(self, rows):
        net = self.net
        current = None
        for _ln, line in rows:
            tok = _tokens(line)
            if not tok:
                continue
            if len(tok) >= 2 and _is_number(tok[0]) and _is_number(tok[1]):
                if current is not None:
                    current.points.append((_as_float(tok[0]),
                                           _as_float(tok[1])))
                continue
            cid = tok[0]
            current = net.get_curve(cid)
            if current is None:
                current = net.add_curve(Curve(cid))
            rest = tok[1:]
            for i in range(0, len(rest) - 1, 2):
                if _is_number(rest[i]) and _is_number(rest[i + 1]):
                    current.points.append((_as_float(rest[i]),
                                           _as_float(rest[i + 1])))

    # ------------------------------------------------------------------
    # nodes
    # ------------------------------------------------------------------
    def _read_junctions(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            n = Node(tok[0], C.EN_JUNCTION)
            n.elev = _as_float(tok[1]) / u.elev if u.elev != 1.0 else \
                _as_float(tok[1])
            # normalise to feet regardless of the unit system
            n.elev = _as_float(tok[1]) / (u.elev if u.elev else 1.0)
            if len(tok) > 2:
                n.base_demand = _as_float(tok[2]) / u.flow
            if len(tok) > 3 and not _is_number(tok[3]):
                n.pattern = tok[3]
            if len(tok) > 3 and _is_number(tok[3]):
                n.pattern = None
            net.add_node(n)

    def _read_reservoirs(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            n = Node(tok[0], C.EN_RESERVOIR)
            n.elev = _as_float(tok[1]) / (u.elev if u.elev else 1.0)
            n.head = n.elev
            if len(tok) > 2 and not _is_number(tok[2]):
                n.pattern = tok[2]
            net.add_node(n)

    def _read_tanks(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 7:
                continue
            n = Node(tok[0], C.EN_TANK)
            # [TANKS] ID Elev InitLvl MinLvl MaxLvl Diam MinVol VolCurve
            n.elev = _as_float(tok[1]) / (u.elev or 1.0)
            n.tank_initvol = 0.0
            n.tank_minlevel = _as_float(tok[3]) / (u.head or 1.0)
            n.tank_maxlevel = _as_float(tok[4]) / (u.head or 1.0)
            n.tank_diam = _as_float(tok[5]) / (u.length or 1.0)
            n.tank_minvol = _as_float(tok[6]) / (u.volume or 1.0) \
                if len(tok) > 6 and _is_number(tok[6]) else 0.0
            if len(tok) > 7 and not _is_number(tok[7]):
                n.tank_volcurve = tok[7]
            init = _as_float(tok[2])
            n.tank_level = init / (u.head or 1.0)
            n.head = n.elev + n.tank_level
            n.tank_area = 3.141592653589793 * (n.tank_diam ** 2) / 4.0
            if n.tank_maxlevel > 0:
                n.tank_maxvol = n.tank_area * n.tank_maxlevel
            net.add_node(n)

    # ------------------------------------------------------------------
    # links
    # ------------------------------------------------------------------
    def _read_pipes(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 6:
                continue
            ltype = C.EN_PIPE
            lid = tok[0]
            if lid.upper() == "CV":
                continue
            n1, n2 = tok[1], tok[2]
            link = Link(lid, ltype, -1, -1)
            link._n1_id = n1
            link._n2_id = n2
            link.length = _as_float(tok[3]) / (u.length or 1.0)
            link.diameter = _as_float(tok[4]) / (u.diam or 1.0)
            link.roughness = _as_float(tok[5], 100.0)
            if len(tok) > 6:
                link.minor_loss = _as_float(tok[6])
            if len(tok) > 7:
                st = tok[7].upper()
                link.init_status = (C.EN_CLOSED if st.startswith("CLOSED")
                                    else C.EN_OPEN)
            link.init_setting = link.roughness
            net.add_link(link)

    def _read_pumps(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 3:
                continue
            link = Link(tok[0], C.EN_PUMP, -1, -1)
            link._n1_id = tok[1]
            link._n2_id = tok[2]
            link.length = 0.0
            link.diameter = 1.0
            link.roughness = 0.0
            params = {}
            rest = tok[3:]
            for i in range(0, len(rest) - 1):
                key = rest[i].upper()
                if key in ("POWER", "HEAD", "SPEED", "PATTERN"):
                    params[key] = rest[i + 1]
            if "HEAD" in params:
                link.curve = params["HEAD"]
            if "SPEED" in params:
                link.init_setting = _as_float(params["SPEED"], 1.0)
                link.setting = link.init_setting
            else:
                link.init_setting = 1.0
                link.setting = 1.0
            if "POWER" in params:
                link.power = _as_float(params["POWER"])
            net.add_link(link)

    def _read_valves(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        vtypes = {"PRV": C.EN_PRV, "PSV": C.EN_PSV, "PBV": C.EN_PBV,
                  "FCV": C.EN_FCV, "TCV": C.EN_TCV, "GPV": C.EN_GPV}
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 6:
                continue
            vt = vtypes.get(tok[4].upper())
            if vt is None:
                continue
            link = Link(tok[0], vt, -1, -1)
            link._n1_id = tok[1]
            link._n2_id = tok[2]
            link.diameter = _as_float(tok[3]) / (u.diam or 1.0)
            link.length = 0.0
            link.roughness = 0.0
            setting = _as_float(tok[5], 0.0)
            if vt == C.EN_GPV:
                link.curve = tok[5]
                setting = 0.0
            elif vt in (C.EN_PRV, C.EN_PSV, C.EN_PBV):
                # pressure settings are stored as head in feet
                from .units import PSI_PER_FT, FT_TO_M
                link.setting = setting / PSI_PER_FT if not u.si \
                    else setting / FT_TO_M
                link.init_setting = link.setting
            elif vt == C.EN_FCV:
                link.setting = setting / u.flow
                link.init_setting = link.setting
            else:
                link.setting = setting
                link.init_setting = setting
            link.init_status = C.EN_ACTIVE
            if len(tok) > 6:
                link.minor_loss = _as_float(tok[6])
            net.add_link(link)

    # ------------------------------------------------------------------
    # auxiliary tables
    # ------------------------------------------------------------------
    def _read_demands(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            node = net.get_node(tok[0])
            if node is None:
                continue
            self._pending_demands.append(
                (node, _as_float(tok[1]) / u.flow,
                 tok[2] if len(tok) > 2 else None))

    def _read_emitters(self, rows):
        net = self.net
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            node = net.get_node(tok[0])
            if node is not None:
                node.emitter = _as_float(tok[1])

    def _read_energy(self, rows):
        """Read the pump efficiency curves from [ENERGY].

        The section is also kept verbatim for writing, so only the entries we
        understand are interpreted here: ``PUMP id EFFIC curve``.
        """
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 4 or tok[0].upper() != "PUMP":
                continue
            if tok[2].upper() != "EFFIC":
                continue
            link = self.net.get_link(tok[1])
            if link is not None and link.is_pump:
                link.effic_curve = tok[3]

    def _read_status(self, rows):
        net = self.net
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 2:
                continue
            self._pending_status.append((tok[0], tok[1]))

    def _read_controls(self, rows):
        net = self.net
        u = Units(net.options.flow_units)
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 5:
                continue
            ctrl = Control()
            rest = " ".join(tok[1:]).upper()
            m = re.match(r"(\S+)\s+(OPEN|CLOSED)\s+IF\s+NODE\s+(\S+)"
                         r"\s+(BELOW|ABOVE)\s+(\S+)", rest)
            if m:
                ctrl.link = m.group(1)
                ctrl.setting = (C.EN_OPEN if m.group(2) == "OPEN"
                                else C.EN_CLOSED)
                ctrl.node = m.group(3)
                ctrl.ctype = (C.EN_LOWLEVEL if m.group(4) == "BELOW"
                              else C.EN_HILEVEL)
                ctrl.grade = u.from_display_head(_as_float(m.group(5)))
                net.controls.append(ctrl)
                continue
            m = re.match(r"(\S+)\s+(\S+)\s+AT\s+TIME\s+(\S+)", rest)
            if m:
                ctrl.link = m.group(1)
                s = m.group(2)
                ctrl.setting = (C.EN_OPEN if s == "OPEN" else
                                C.EN_CLOSED if s == "CLOSED" else
                                _as_float(s))
                ctrl.ctype = C.EN_TIMER
                ctrl.time = clock_to_seconds(m.group(3))
                net.controls.append(ctrl)
                continue
            m = re.match(r"(\S+)\s+(\S+)\s+AT\s+CLOCKTIME\s+(\S+)",
                         rest)
            if m:
                ctrl.link = m.group(1)
                s = m.group(2)
                ctrl.setting = (C.EN_OPEN if s == "OPEN" else
                                C.EN_CLOSED if s == "CLOSED" else
                                _as_float(s))
                ctrl.ctype = C.EN_TIMEOFDAY
                ctrl.time = clock_to_seconds(m.group(3))
                net.controls.append(ctrl)

    def _read_coordinates(self, rows):
        net = self.net
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 3:
                continue
            node = net.get_node(tok[0])
            if node is None:
                continue
            node.x = _as_float(tok[1])
            node.y = _as_float(tok[2])

    def _read_vertices(self, rows):
        self._vertices = {}
        for _ln, line in rows:
            tok = _tokens(line)
            if len(tok) < 3:
                continue
            self._vertices.setdefault(tok[0], []).append(
                (_as_float(tok[1]), _as_float(tok[2])))

    # ------------------------------------------------------------------
    # resolution
    # ------------------------------------------------------------------
    def _resolve(self):
        net = self.net
        o = net.options
        u = Units(o.flow_units)
        # link endpoints
        for link in net.links:
            n1 = getattr(link, "_n1_id", None)
            n2 = getattr(link, "_n2_id", None)
            a = net.get_node(n1) if n1 else None
            b = net.get_node(n2) if n2 else None
            if a is None or b is None:
                raise EpanetError(203 if a is None else 203,
                                  "Undefined node '%s' or '%s' on link %s."
                                  % (n1, n2, link.id))
            if a is b:
                raise EpanetError(222, "Link %s joins node '%s' to itself."
                                  % (link.id, n1))
            link.n1 = a.index
            link.n2 = b.index
        # patterns referenced before definition
        for n in net.nodes:
            if n.pattern and net.get_pattern(n.pattern) is None:
                net.add_pattern(Pattern(n.pattern))
        for link in net.links:
            if link.is_pump:
                cv = net.get_curve(link.curve) if isinstance(link.curve,
                                                             str) else None
                if cv is None and isinstance(link.curve, str):
                    cv = net.add_curve(Curve(link.curve))
                if isinstance(link.curve, str):
                    link.curve = cv
            elif link.type == C.EN_GPV:
                cv = net.get_curve(link.curve) if isinstance(link.curve,
                                                            str) else None
                if cv is None and isinstance(link.curve, str):
                    cv = net.add_curve(Curve(link.curve))
                link.curve = cv
        # extra demands
        for node, demand, pattern in self._pending_demands:
            node.base_demand += demand
            if pattern and net.get_pattern(pattern) is None:
                net.add_pattern(Pattern(pattern))
            if pattern:
                node.pattern = pattern
        # default demand pattern from [OPTIONS] PATTERN
        if o.default_pattern:
            if net.get_pattern(o.default_pattern) is None:
                net.add_pattern(Pattern(o.default_pattern))
            for n in net.nodes:
                if n.is_junction and not n.pattern:
                    n.pattern = o.default_pattern
        # curve axis units: X follows the usage, Y follows head/volume
        for link in net.links:
            cv = link.curve if isinstance(link.curve, Curve) else None
            if cv is None:
                continue
            if link.is_pump:
                cv.type = C.EN_POWER_FUNC
                cv.points = [(x / u.flow, y / u.head)
                             for x, y in cv.points]
            elif link.type == C.EN_GPV:
                cv.type = C.EN_CUSTOM
                cv.points = [(x / u.flow, y / u.head)
                             for x, y in cv.points]
        for n in net.nodes:
            if n.is_tank and isinstance(n.tank_volcurve, Curve):
                cv = n.tank_volcurve
                cv.points = [(x / u.head, y / u.volume)
                             for x, y in cv.points]
        # pump efficiency curves: X in flow units, Y is a percentage
        converted = set()
        for link in net.links:
            cv = link.effic_curve
            if cv is None:
                continue
            if isinstance(cv, str):
                cv = net.get_curve(cv) or net.add_curve(Curve(cv))
                link.effic_curve = cv
            if id(cv) in converted:
                continue
            converted.add(id(cv))
            cv.points = [(x / u.flow, y) for x, y in cv.points]
        # status overrides
        for lid, st in self._pending_status:
            link = net.get_link(lid)
            if link is None:
                continue
            s = st.upper()
            if s == "OPEN":
                link.init_status = C.EN_OPEN
            elif s == "CLOSED":
                link.init_status = C.EN_CLOSED
            elif _is_number(st):
                link.init_setting = _as_float(st)
                if link.is_pump:
                    link.setting = link.init_setting
        for link in net.links:
            if link.init_setting is None:
                link.init_setting = (link.roughness if link.is_pipe else 1.0)
            if not link.setting:
                link.setting = (link.init_setting
                                if link.is_pump else link.init_setting)
        # tank volume curve
        for n in net.nodes:
            if n.is_tank and n.tank_volcurve:
                cv = net.get_curve(n.tank_volcurve)
                if cv is not None:
                    n.tank_volcurve = cv
        # control link references
        for ctrl in net.controls:
            lk = net.get_link(ctrl.link) if isinstance(ctrl.link, str) else None
            if lk is not None:
                ctrl.link = lk
            nd = net.get_node(ctrl.node) if isinstance(ctrl.node, str) else None
            if nd is not None:
                ctrl.node = nd

    def _validate(self):
        net = self.net
        if len(net.nodes) < 2:
            raise EpanetError(214)
        if not any(not n.is_junction for n in net.nodes):
            raise EpanetError(215)
        # connectivity check from the first fixed-head node
        if net.links:
            self._check_connectivity()

    def _check_connectivity(self):
        net = self.net
        adj = {n.index: set() for n in net.nodes}
        for l in net.links:
            adj[l.n1].add(l.n2)
            adj[l.n2].add(l.n1)
        starts = [n.index for n in net.nodes if not n.is_junction]
        if not starts:
            return
        seen = set()
        stack = [starts[0]]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(adj[cur] - seen)
        orphan = [n.id for n in net.nodes if n.index not in seen]
        if orphan:
            net.diagnostics.append(
                "Warning 233: node(s) not connected to any fixed head source: "
                + ", ".join(orphan[:20]))


def read_inp(filename):
    """Convenience wrapper returning a :class:`Network`."""
    return InpReader().read(filename)


# ----------------------------------------------------------------------
# writer
# ----------------------------------------------------------------------
class InpWriter(object):
    """Serialise a :class:`Network` back to EPANET .inp text."""

    def __init__(self, network):
        self.net = network
        self.u = Units(network.options.flow_units)

    def to_string(self):
        net = self.net
        o = net.options
        u = self.u
        ts = net.times
        L = []
        L.append("[TITLE]")
        for t in net.title or ["Hydraulic Modeler export"]:
            L.append(t)
        L.append("")

        L.append("[JUNCTIONS]")
        L.append(";ID              \tElev        \tDemand      \tPattern")
        for n in net.nodes:
            if not n.is_junction:
                continue
            L.append("%-16s\t%12.4f\t%12.4f\t%s" % (
                n.id, n.elev * u.elev, n.base_demand * u.flow,
                n.pattern or ""))
        L.append("")

        res = [n for n in net.nodes if n.is_reservoir]
        if res:
            L.append("[RESERVOIRS]")
            L.append(";ID              \tHead        \tPattern")
            for n in res:
                L.append("%-16s\t%12.4f\t%s" % (
                    n.id, n.elev * u.head, n.pattern or ""))
            L.append("")

        tanks = [n for n in net.nodes if n.is_tank]
        if tanks:
            L.append("[TANKS]")
            L.append(";ID              \tElevation   \tInitLevel   "
                     "\tMinLevel    \tMaxLevel    \tDiameter    \tMinVol"
                     "\tVolCurve")
            for n in tanks:
                vol_curve = self._curve_id(n.tank_volcurve)
                L.append("%-16s\t%12.4f\t%12.4f\t%12.4f\t%12.4f\t%12.4f"
                         "\t%12.4f%s" % (
                             n.id, n.elev * u.head, n.tank_level * u.head,
                             n.tank_minlevel * u.head,
                             n.tank_maxlevel * u.head,
                             n.tank_diam * u.length,
                             n.tank_minvol * u.volume,
                             ("\t%s" % vol_curve) if vol_curve else ""))
            L.append("")

        L.append("[PIPES]")
        L.append(";ID              \tNode1           \tNode2           "
                 "\tLength      \tDiameter    \tRoughness   \tMinorLoss   "
                 "\tStatus")
        for l in net.links:
            if not l.is_pipe:
                continue
            L.append("%-16s\t%-16s\t%-16s\t%12.4f\t%12.4f\t%12.4f\t"
                     "%12.4f\t%s" % (
                         l.id, net.nodes[l.n1].id, net.nodes[l.n2].id,
                         l.length * u.length, l.diameter * u.diam,
                         l.roughness, l.minor_loss,
                         "Closed" if l.init_status == C.EN_CLOSED else "Open"))
        L.append("")

        pumps = [l for l in net.links if l.is_pump]
        if pumps:
            L.append("[PUMPS]")
            L.append(";ID              \tNode1           \tNode2           "
                     "\tParameters")
            for l in pumps:
                params = []
                if l.curve is not None:
                    params.append("HEAD %s" % self._curve_id(l.curve))
                if l.power:
                    params.append("POWER %.4f" % l.power)
                params.append("SPEED %.4f" % (l.init_setting or 1.0))
                L.append("%-16s\t%-16s\t%-16s\t%s" % (
                    l.id, net.nodes[l.n1].id, net.nodes[l.n2].id,
                    " ".join(params)))
            L.append("")

        valves = [l for l in net.links if l.is_valve]
        if valves:
            L.append("[VALVES]")
            L.append(";ID              \tNode1           \tNode2           "
                     "\tDiameter    \tType\tSetting     \tMinorLoss")
            for l in valves:
                setting = l.setting
                if l.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV):
                    from .units import PSI_PER_FT, FT_TO_M
                    setting = setting * PSI_PER_FT if not u.si \
                        else setting * FT_TO_M
                elif l.type == C.EN_FCV:
                    setting = setting * u.flow
                if l.type == C.EN_GPV:
                    setting = self._curve_id(l.curve)
                    L.append("%-16s\t%-16s\t%-16s\t%12.4f\t%s\t%-12s\t%12.4f"
                             % (l.id, net.nodes[l.n1].id,
                                net.nodes[l.n2].id, l.diameter * u.diam,
                                C.LINK_TYPE_NAMES[l.type], setting,
                                l.minor_loss))
                    continue
                L.append("%-16s\t%-16s\t%-16s\t%12.4f\t%s\t%12.4f\t%12.4f"
                         % (l.id, net.nodes[l.n1].id, net.nodes[l.n2].id,
                            l.diameter * u.diam,
                            C.LINK_TYPE_NAMES[l.type], setting,
                            l.minor_loss))
            L.append("")

        emitters = [n for n in net.nodes if n.emitter > 0]
        if emitters:
            L.append("[EMITTERS]")
            L.append(";ID              \tCoefficient")
            for n in emitters:
                L.append("%-16s\t%12.4f" % (n.id, n.emitter))
            L.append("")

        if net.patterns:
            L.append("[PATTERNS]")
            L.append(";ID              \tMultipliers")
            for p in net.patterns:
                factors = p.factors or [1.0]
                for i in range(0, len(factors), 6):
                    chunk = factors[i:i + 6]
                    L.append("%-16s\t%s" % (
                        p.id if i == 0 else "",
                        "\t".join("%10.4f" % f for f in chunk)))
            L.append("")

        if net.curves:
            L.append("[CURVES]")
            L.append(";ID              \tX-Value     \tY-Value")
            for c in net.curves:
                for i, (x, y) in enumerate(c.points):
                    L.append("%-16s\t%12.4f\t%12.4f" % (
                        c.id if i == 0 else "", x, y))
            L.append("")

        if net.controls:
            L.append("[CONTROLS]")
            for c in net.controls:
                lid = c.link.id if hasattr(c.link, "id") else c.link
                if c.ctype in (C.EN_LOWLEVEL, C.EN_HILEVEL):
                    nid = c.node.id if hasattr(c.node, "id") else c.node
                    L.append("LINK %s %s IF NODE %s %s %s" % (
                        lid,
                        "OPEN" if c.setting == C.EN_OPEN else "CLOSED",
                        nid,
                        "BELOW" if c.ctype == C.EN_LOWLEVEL else "ABOVE",
                        self._fmt(c.grade * u.head)))
                else:
                    L.append("LINK %s %s AT %s %s" % (
                        lid,
                        "OPEN" if c.setting == C.EN_OPEN else "CLOSED"
                        if c.setting == C.EN_CLOSED else self._fmt(c.setting),
                        "TIME" if c.ctype == C.EN_TIMER else "CLOCKTIME",
                        seconds_to_clock(c.time)))
            L.append("")

        if getattr(net, "rules", None):
            L.append("[RULES]")
            for r in net.rules:
                L.append("RULE %s" % r.id)
                for line in r.lines:
                    L.append(line)
                L.append("")

        L.append("[OPTIONS]")
        L.append(" UNITS               %s" % C.FLOW_UNIT_NAMES[o.flow_units])
        L.append(" HEADLOSS            %s" % C.HEADLOSS_FORMULAS[o.headloss])
        L.append(" VISCOSITY           %.6f" % o.viscosity)
        L.append(" SPECIFIC GRAVITY    %.4f" % o.specific_gravity)
        L.append(" TRIALS              %d" % o.trials)
        L.append(" ACCURACY            %.6f" % o.accuracy)
        L.append(" TOLERANCE           %.6f" % o.tolerance)
        L.append(" EMITTER EXPONENT    %.4f" % o.emitter_expon)
        L.append(" DEMAND MULTIPLIER   %.4f" % o.demand_multiplier)
        if o.default_pattern:
            L.append(" PATTERN             %s" % o.default_pattern)
        L.append("")

        L.append("[TIMES]")
        L.append(" DURATION            %s" % seconds_to_clock(ts.duration))
        L.append(" HYDRAULIC TIMESTEP  %s" % seconds_to_clock(ts.hyd_step))
        L.append(" PATTERN TIMESTEP    %s" % seconds_to_clock(ts.pattern_step))
        L.append(" PATTERN START       %s" % seconds_to_clock(ts.pattern_start))
        L.append(" REPORT TIMESTEP     %s" % seconds_to_clock(ts.report_step))
        L.append(" REPORT START        %s" % seconds_to_clock(ts.report_start))
        L.append(" RULE TIMESTEP       %s" % seconds_to_clock(ts.rule_step))
        L.append(" START CLOCKTIME     %s" % seconds_to_clock(ts.start_clocktime))
        L.append("")

        coords = [n for n in net.nodes if n.x or n.y]
        if coords:
            L.append("[COORDINATES]")
            L.append(";Node            \tX-Coord         \tY-Coord")
            for n in coords:
                L.append("%-16s\t%14.6f\t%14.6f" % (n.id, n.x, n.y))
            L.append("")

        verts = getattr(net, "vertices", None) or {}
        if verts:
            L.append("[VERTICES]")
            L.append(";Link            \tX-Coord         \tY-Coord")
            for lid, pts in verts.items():
                for x, y in pts:
                    L.append("%-16s\t%14.6f\t%14.6f" % (lid, x, y))
            L.append("")

        L.append("[END]")
        return "\n".join(L) + "\n"

    def _curve_id(self, curve):
        if isinstance(curve, str):
            return curve
        if curve is None:
            return ""
        return curve.id

    @staticmethod
    def _fmt(v):
        if v == int(v):
            return "%d" % int(v)
        return "%.4f" % v

    def write(self, filename, encoding="utf-8"):
        text = self.to_string()
        with open(filename, "w", encoding=encoding, newline="\n") as fh:
            fh.write(text)
        return filename


def write_inp(network, filename):
    return InpWriter(network).write(filename)
