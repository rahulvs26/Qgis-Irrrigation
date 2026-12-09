# -*- coding: utf-8 -*-
"""In-memory representation of an EPANET network.

All hydraulic quantities are held in EPANET's internal units
(feet, cubic feet per second, seconds) so the solver is unit agnostic.
Conversion to the user's display units happens only at the API edge.
"""

from . import constants as C


class EpanetError(Exception):
    """Error raised for analysis problems, carrying an EPANET style code."""

    def __init__(self, code, message=None):
        self.code = code
        self.message = message or default_error_message(code)
        Exception.__init__(self, "[%d] %s" % (code, self.message))


_ERRORS = {
    100: "Out of memory.",
    101: "No network data available.",
    102: "No hydraulics for water quality analysis.",
    103: "Water quality analysis needs a hydraulic analysis.",
    104: "Input file does not exist.",
    105: "Could not open input file.",
    106: "Could not open report file.",
    110: "Cannot solve network hydraulic equations.",
    120: "Cannot solve water quality transport equations.",
    200: "One or more errors in the input file.",
    202: "Illegal numeric value in input file.",
    203: "Undefined node in input file.",
    204: "Undefined link in input file.",
    205: "Undefined time pattern in input file.",
    206: "Undefined curve in input file.",
    207: "Attempt to control a CV/GPV link.",
    208: "Illegal PDA pressure limits in input file.",
    209: "Illegal node property value in input file.",
    211: "Illegal link property value in input file.",
    213: "Invalid option value in input file.",
    214: "Too few nodes in input file.",
    215: "No tanks or reservoirs in input file.",
    216: "Undefined pump in input file.",
    217: "Invalid pump energy data in input file.",
    219: "Illegal valve connection to tank node in input file.",
    220: "Illegal valve connection to another valve in input file.",
    221: "Misplaced rule clause in input file.",
    222: "Link assigned same start and end nodes in input file.",
    223: "No rule premises in input file.",
    224: "Not enough nodes in rule premises in input file.",
    225: "Same priority level assigned to multiple rules in input file.",
    230: "Nonincreasing x-values for curve in input file.",
    233: "Network has unconnected node.",
    240: "File name too long.",
    241: "Function argument has invalid format.",
    250: "Function argument has invalid format.",
    251: "Function argument refers to non-existent object.",
    252: "Function argument is outside of valid range.",
    253: "Function argument is illegal for this type of object.",
    254: "No computations can be made on node.",
    255: "No computations can be made on link.",
    257: "Water quality analysis not performed.",
    260: "Cannot use demand model with no pressure dependent demand.",
    261: "Cannot use rule-based controls with no rules.",
    262: "Cannot change time parameter during a run.",
    263: "Invalid link setting.",
    264: "Node has no coordinates.",
}


def default_error_message(code):
    return _ERRORS.get(code, "Unknown error code %d." % code)


class Node(object):
    """Junction, reservoir or tank."""

    __slots__ = (
        "id", "index", "type", "elev", "base_demand", "pattern",
        "emitter", "initqual", "source_qual", "source_pat", "source_type",
        "tank_level", "tank_area", "tank_minvol", "tank_maxvol",
        "tank_diam", "tank_minlevel", "tank_maxlevel", "tank_initvol",
        "tank_volcurve", "mix_model", "mix_fraction", "kb",
        "x", "y", "comment",
        # results
        "head", "demand", "quality",
    )

    def __init__(self, nid, ntype, index=-1):
        self.id = nid
        self.index = index
        self.type = ntype
        self.elev = 0.0
        self.base_demand = 0.0
        self.pattern = None
        self.emitter = 0.0
        self.initqual = 0.0
        self.source_qual = 0.0
        self.source_pat = None
        self.source_type = C.EN_CONCEN
        # tank / reservoir parameters
        self.tank_level = 0.0
        self.tank_area = 0.0
        self.tank_minvol = 0.0
        self.tank_maxvol = 0.0
        self.tank_diam = 0.0
        self.tank_minlevel = 0.0
        self.tank_maxlevel = 0.0
        self.tank_initvol = 0.0
        self.tank_volcurve = None
        self.mix_model = C.EN_MIX1
        self.mix_fraction = 1.0
        self.kb = 0.0
        self.x = 0.0
        self.y = 0.0
        self.comment = ""
        self.head = 0.0
        self.demand = 0.0
        self.quality = 0.0

    @property
    def is_junction(self):
        return self.type == C.EN_JUNCTION

    @property
    def is_reservoir(self):
        return self.type == C.EN_RESERVOIR

    @property
    def is_tank(self):
        return self.type == C.EN_TANK

    @property
    def pressure_head(self):
        """Pressure expressed as head of water (feet)."""
        return self.head - self.elev

    def __repr__(self):
        return "<Node %s %s>" % (self.id, C.NODE_TYPE_NAMES.get(self.type))


class Link(object):
    """Pipe, pump or valve."""

    __slots__ = (
        "id", "index", "type", "n1", "n2", "diameter", "length",
        "roughness", "minor_loss", "init_status", "init_setting",
        "kb", "kw", "curve", "valve_pt", "comment", "effic_curve",
        # parser scratch: unresolved node ids and pump power
        "_n1_id", "_n2_id", "_power", "vertices",
        # results
        "flow", "status", "setting", "headloss",
    )

    def __init__(self, lid, ltype, n1, n2, index=-1):
        self.id = lid
        self.index = index
        self.type = ltype
        self.n1 = n1
        self.n2 = n2
        self.diameter = 1.0     # feet
        self.length = 0.0       # feet
        self.roughness = 100.0
        self.minor_loss = 0.0
        self.init_status = C.EN_OPEN
        self.init_setting = None
        self.kb = 0.0
        self.kw = 0.0
        self.curve = None
        self.valve_pt = None
        self.effic_curve = None
        self.comment = ""
        self._n1_id = None
        self._n2_id = None
        self._power = 0.0
        self.vertices = []
        self.flow = 0.0
        self.status = C.EN_OPEN
        self.setting = 0.0
        self.headloss = 0.0

    @property
    def is_pipe(self):
        return self.type in (C.EN_PIPE, C.EN_CVPIPE)

    @property
    def is_pump(self):
        return self.type == C.EN_PUMP

    @property
    def is_valve(self):
        return self.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV,
                             C.EN_FCV, C.EN_TCV, C.EN_GPV)

    @property
    def is_check_valve(self):
        return self.type == C.EN_CVPIPE or (
            self.is_pump and self.curve is not None)

    @property
    def power(self):
        """Pump power from the INP POWER parameter (0 when not given)."""
        return self._power

    @power.setter
    def power(self, value):
        self._power = float(value or 0.0)

    def __repr__(self):
        return "<Link %s %s>" % (self.id, C.LINK_TYPE_NAMES.get(self.type))


class Pattern(object):
    __slots__ = ("id", "index", "factors", "comment")

    def __init__(self, pid, index=-1):
        self.id = pid
        self.index = index
        self.factors = []
        self.comment = ""

    def factor(self, period):
        if not self.factors:
            return 1.0
        return self.factors[period % len(self.factors)]


class Curve(object):
    __slots__ = ("id", "index", "type", "points", "comment")

    def __init__(self, cid, index=-1, ctype=C.EN_POWER_FUNC):
        self.id = cid
        self.index = index
        self.type = ctype
        self.points = []
        self.comment = ""


class Control(object):
    __slots__ = ("index", "link", "setting", "node", "grade", "ctype",
                 "time", "level")

    def __init__(self):
        self.index = -1
        self.link = None
        self.setting = 0.0
        self.node = None
        self.grade = 0.0
        self.ctype = C.EN_LOWLEVEL
        self.time = 0
        self.level = 0.0


class Options(object):
    """Analysis options; defaults follow EPANET 2.0."""

    def __init__(self):
        self.flow_units = C.EN_GPM
        self.headloss = C.EN_HW
        self.trials = 40
        self.accuracy = 0.001
        self.tolerance = 0.01
        self.emitter_expon = 0.5
        self.demand_multiplier = 1.0
        self.demand_model = "DDA"        # EPANET 2.0 = demand driven only
        self.default_pattern = None     # [OPTIONS] PATTERN
        self.min_pressure = 0.0
        self.req_pressure = 0.0
        self.specific_gravity = 1.0
        self.viscosity = 1.0             # relative to water at 20 deg C
        self.quality_type = C.EN_NONE
        self.chem_name = "Chemical"
        self.chem_units = "mg/L"
        self.trace_node = None
        self.inp_file = None
        self.rpt_file = None
        self.map_file = None


class Times(object):
    """Simulation time settings, stored in seconds."""

    def __init__(self):
        self.duration = 0
        self.hyd_step = 3600
        self.qual_step = 0
        self.pattern_step = 3600
        self.pattern_start = 0
        self.report_step = 3600
        self.report_start = 0
        self.start_clocktime = 0      # clock time at t=0 (START CLOCKTIME)
        self.rule_step = 360
        self.statistic = C.EN_SERIES
        self.periods = 1


class Network(object):
    """Complete network definition plus the last computed results."""

    def __init__(self):
        self.nodes = []
        self.links = []
        self.patterns = []
        self.curves = []
        self.controls = []
        self.rules = []          # core.rules.Rule objects
        self.options = Options()
        self.times = Times()
        self.title = []
        self.node_map = {}
        self.link_map = {}
        self.pattern_map = {}
        self.curve_map = {}
        self.has_results = False
        self.total_demand = 0.0
        self.total_headloss = 0.0
        self.diagnostics = []
        # stored extended-period snapshots (filled by the solver)
        self.periods = []
        self.report_times = []

    # -- construction helpers ----------------------------------------------
    def add_node(self, node):
        node.index = len(self.nodes)
        self.nodes.append(node)
        self.node_map[node.id] = node
        return node

    def add_link(self, link):
        link.index = len(self.links)
        self.links.append(link)
        self.link_map[link.id] = link
        return link

    def add_pattern(self, pattern):
        pattern.index = len(self.patterns)
        self.patterns.append(pattern)
        self.pattern_map[pattern.id] = pattern
        return pattern

    def add_curve(self, curve):
        curve.index = len(self.curves)
        self.curves.append(curve)
        self.curve_map[curve.id] = curve
        return curve

    def get_node(self, nid):
        return self.node_map.get(nid)

    def get_link(self, lid):
        return self.link_map.get(lid)

    def get_pattern(self, pid):
        return self.pattern_map.get(pid) if pid else None

    def get_curve(self, cid):
        return self.curve_map.get(cid) if cid else None

    # -- statistics --------------------------------------------------------
    @property
    def node_count(self):
        return len(self.nodes)

    @property
    def link_count(self):
        return len(self.links)

    @property
    def tank_count(self):
        return sum(1 for n in self.nodes if not n.is_junction)

    @property
    def junctions(self):
        return [n for n in self.nodes if n.is_junction]

    # -- stored simulation periods ----------------------------------------
    @property
    def period_count(self):
        return len(self.periods)

    def results_at(self, period_index):
        """Results of one stored period.

        Returns ``(time, node_rows, link_rows)`` where ``node_rows`` holds
        ``(node, head, demand)`` tuples and ``link_rows`` holds
        ``(link, flow, status, headloss)`` tuples.  ``period_index`` is
        clamped to the available periods.
        """
        if not self.periods:
            nodes = [(n, n.head, n.demand) for n in self.nodes]
            links = [(l, l.flow, l.status, l.headloss) for l in self.links]
            return 0, nodes, links
        index = max(0, min(int(period_index), len(self.periods) - 1))
        snap = self.periods[index]
        loss = snap.get("link_headloss")
        nodes = [(n, float(snap["node_head"][i]),
                  float(snap["node_demand"][i]))
                 for i, n in enumerate(self.nodes)]
        links = [(l, float(snap["link_flow"][i]),
                  snap["link_status"][i],
                  float(loss[i]) if loss is not None else l.headloss)
                 for i, l in enumerate(self.links)]
        return snap["time"], nodes, links

    def __repr__(self):
        return "<Network %d nodes, %d links>" % (
            len(self.nodes), len(self.links))
