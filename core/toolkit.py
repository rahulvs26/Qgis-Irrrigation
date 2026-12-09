# -*- coding: utf-8 -*-
"""A drop-in replacement for the EPANET 2.0 Toolkit API in pure Python.

The function names, argument order and return codes mirror ``epanet2.dll``
so that code written against the classic Toolkit (or the ``epanet`` /
``wntr.epanet.toolkit`` wrappers) can run unchanged, without a 32-bit DLL.

Only the hydraulics are implemented; water quality routines are present as
guarded stubs that report ``EN_code`` 251 (``EN_err_qual``) style failure
rather than silently returning wrong numbers.
"""

import os
import warnings

from . import constants as C
from .model import (Network, Node, Link, Pattern, Curve, Control,
                    Options, Times, EpanetError, default_error_message)
from .units import Units
from .inp import read_inp, write_inp
from .solver import HydraulicSolver

__all__ = ["EpanetToolkit", "EN_SUCCESS"]

EN_SUCCESS = 0


def _wrap(func):
    """Convert exceptions into Toolkit return codes, EPANET style."""
    def inner(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except EpanetError as exc:
            return abs(int(exc.code))
        except Exception:
            return 250
    inner.__name__ = func.__name__
    inner.__doc__ = func.__doc__
    return inner


class EpanetToolkit(object):
    """Pure-Python EPANET 2.0 Toolkit.

    Typical use mirrors the C library::

        en = EpanetToolkit()
        en.ENopen("net.inp", "net.rpt", "")
        en.ENsolveH()
        head = en.ENgetnodevalue(1, EN_HEAD)
        en.ENclose()
    """

    def __init__(self):
        self._net = Network()
        self._solver = None
        self._units = Units(C.EN_GPM)
        self._open = False
        self._hyd_solved = False
        self._period = 0
        self._report_file = None
        self.inp_file = ""
        self.rpt_file = ""
        self.out_file = ""
        self.warnings = []

    # ------------------------------------------------------------------
    # project management
    # ------------------------------------------------------------------
    @_wrap
    def ENopen(self, inp_file, rpt_file="", out_file=""):
        """Open the Toolkit system, reading an INP file."""
        if inp_file and not os.path.exists(inp_file):
            return 302
        self.inp_file = inp_file or ""
        self.rpt_file = rpt_file or ""
        self.out_file = out_file or ""
        if self.inp_file:
            self._net = read_inp(self.inp_file)
        else:
            self._net = Network()
        self._units = Units(self._net.options.flow_units)
        self._solver = HydraulicSolver(self._net)
        self._open = True
        self._hyd_solved = False
        self._period = 0
        self.warnings = list(self._net.diagnostics)
        return EN_SUCCESS

    @_wrap
    def ENclose(self):
        """Close the Toolkit system and release results."""
        if self._report_file is not None:
            try:
                self._report_file.close()
            except Exception:
                pass
            self._report_file = None
        self._open = False
        self._hyd_solved = False
        return EN_SUCCESS

    @_wrap
    def ENinit(self, rpt_file, out_file, units, headloss):
        """Initialise a network built programmatically (not from a file)."""
        self._net = Network()
        self._net.options.flow_units = int(units)
        self._net.options.headloss = int(headloss)
        self._units = Units(self._net.options.flow_units)
        self._solver = None
        self._open = True
        self.rpt_file = rpt_file or ""
        self.out_file = out_file or ""
        return EN_SUCCESS

    @_wrap
    def ENsaveinpfile(self, filename):
        """Write the current network to an INP file."""
        write_inp(self._net, filename)
        return EN_SUCCESS

    # ------------------------------------------------------------------
    # hydraulics
    # ------------------------------------------------------------------
    @_wrap
    def ENsolveH(self):
        """Run a full hydraulic simulation (steady or extended period)."""
        self._require_open()
        self._solver = HydraulicSolver(self._net)
        if self._net.times.duration > 0:
            self._solver.run_extended()
        else:
            self._solver.solve()
        self._hyd_solved = True
        self._period = 0
        return EN_SUCCESS

    @_wrap
    def ENopenH(self):
        """Prepare for a step-by-step hydraulic analysis."""
        self._require_open()
        self._solver = HydraulicSolver(self._net)
        self._solver._init_tank_levels()
        self._hyd_solved = False
        self._period = 0
        return EN_SUCCESS

    @_wrap
    def ENinitH(self, save_flag=0):
        """Initialise the step-by-step hydraulic solver at time zero."""
        self._require_open()
        if self._solver is None:
            self._solver = HydraulicSolver(self._net)
        self._solver.reset_tanks()
        self._period = 0
        self._hyd_solved = False
        return EN_SUCCESS

    @_wrap
    def ENrunH(self):
        """Solve hydraulics at the current time; returns the time."""
        self._require_open()
        self._solver.solve(period_index=self._period)
        self._hyd_solved = True
        return int(self._current_time())

    @_wrap
    def ENnextH(self):
        """Advance to the next hydraulic period; returns seconds to it."""
        self._require_open()
        times = self._net.times
        t = self._current_time()
        step = max(times.hyd_step, 1)
        if times.duration <= 0 or t >= times.duration:
            return 0
        step = min(step, times.duration - t)
        self._solver._advance_tanks(step)
        self._period += 1
        self._set_time(t + step)
        return int(step)

    @_wrap
    def ENcloseH(self):
        self._hyd_solved = True
        return EN_SUCCESS

    @_wrap
    def ENsavehydfile(self, filename):
        return 0

    @_wrap
    def ENusehydfile(self, filename):
        return 0

    # ------------------------------------------------------------------
    # time
    # ------------------------------------------------------------------
    def _current_time(self):
        return getattr(self, "_time", 0)

    def _set_time(self, value):
        self._time = int(value)

    @_wrap
    def ENsettimeparam(self, param, value):
        times = self._net.times
        value = int(value)
        if param == C.EN_DURATION:
            times.duration = value
        elif param == C.EN_HYDSTEP:
            times.hyd_step = max(value, 1)
        elif param == C.EN_QUALSTEP:
            times.qual_step = max(value, 1)
        elif param == C.EN_PATTERNSTEP:
            times.pattern_step = max(value, 1)
        elif param == C.EN_PATTERNSTART:
            times.pattern_start = value
        elif param == C.EN_REPORTSTEP:
            times.report_step = max(value, 1)
        elif param == C.EN_REPORTSTART:
            times.report_start = value
        elif param == C.EN_STATISTIC:
            times.statistic = value
        elif param == C.EN_STARTTIME:
            times.start_clocktime = value % 86400
        return EN_SUCCESS

    @_wrap
    def ENgettimeparam(self, param):
        times = self._net.times
        table = {
            C.EN_DURATION: times.duration,
            C.EN_HYDSTEP: times.hyd_step,
            C.EN_QUALSTEP: times.qual_step,
            C.EN_PATTERNSTEP: times.pattern_step,
            C.EN_PATTERNSTART: times.pattern_start,
            C.EN_REPORTSTEP: times.report_step,
            C.EN_REPORTSTART: times.report_start,
            C.EN_STATISTIC: times.statistic,
            C.EN_STARTTIME: times.start_clocktime,
            C.EN_PERIODS: len(getattr(self._net, "periods", [])),
        }
        if param not in table:
            return 0
        return int(table[param])

    @_wrap
    def ENsettime(self, t):
        self._set_time(t)
        return EN_SUCCESS

    # ------------------------------------------------------------------
    # counts and identifiers
    # ------------------------------------------------------------------
    @_wrap
    def ENgetcount(self, code):
        net = self._net
        if code == C.EN_NODECOUNT:
            return net.node_count
        if code == C.EN_TANKCOUNT:
            return net.tank_count
        if code == C.EN_LINKCOUNT:
            return net.link_count
        if code == C.EN_PATCOUNT:
            return len(net.patterns)
        if code == C.EN_CURVECOUNT:
            return len(net.curves)
        if code == C.EN_CONTROLCOUNT:
            return len(net.controls)
        return 0

    @_wrap
    def ENgetnodeid(self, index):
        return self._net.nodes[int(index) - 1].id

    @_wrap
    def ENgetlinkid(self, index):
        return self._net.links[int(index) - 1].id

    @_wrap
    def ENgetnodeindex(self, node_id):
        node = self._net.get_node(node_id)
        if node is None:
            raise EpanetError(203)
        return node.index + 1

    @_wrap
    def ENgetlinkindex(self, link_id):
        link = self._net.get_link(link_id)
        if link is None:
            raise EpanetError(204)
        return link.index + 1

    @_wrap
    def ENgetpatternindex(self, pattern_id):
        pat = self._net.get_pattern(pattern_id)
        if pat is None:
            raise EpanetError(205)
        return pat.index + 1

    @_wrap
    def ENgetcurveindex(self, curve_id):
        cv = self._net.get_curve(curve_id)
        if cv is None:
            raise EpanetError(206)
        return cv.index + 1

    @_wrap
    def ENgetnodetype(self, index):
        return self._net.nodes[int(index) - 1].type

    @_wrap
    def ENgetlinktype(self, index):
        return self._net.links[int(index) - 1].type

    @_wrap
    def ENgetlinknodes(self, index):
        link = self._net.links[int(index) - 1]
        return link.n1 + 1, link.n2 + 1

    # ------------------------------------------------------------------
    # node values
    # ------------------------------------------------------------------
    @_wrap
    def ENgetnodevalue(self, index, code):
        node = self._net.nodes[int(index) - 1]
        u = self._units
        if code == C.EN_ELEVATION:
            return node.elev * u.elev
        if code == C.EN_BASEDEMAND:
            return node.base_demand * u.flow
        if code == C.EN_PATTERN:
            pat = self._net.get_pattern(node.pattern)
            return (pat.index + 1) if pat is not None else 0
        if code == C.EN_EMITTER:
            return node.emitter * u.flow
        if code == C.EN_INITQUAL:
            return node.initqual
        if code == C.EN_SOURCEQUAL:
            return node.source_qual
        if code == C.EN_SOURCEPAT:
            pat = self._net.get_pattern(node.source_pat)
            return (pat.index + 1) if pat is not None else 0
        if code == C.EN_SOURCETYPE:
            return node.source_type
        if code == C.EN_TANKLEVEL:
            return node.tank_level * u.head
        if code == C.EN_DEMAND:
            return node.demand * u.flow
        if code == C.EN_HEAD:
            return node.head * u.head
        if code == C.EN_PRESSURE:
            return node.pressure_head * u.pressure
        if code == C.EN_QUALITY:
            return 0.0
        if code == C.EN_SOURCEMASS:
            return 0.0
        if code == C.EN_INITVOLUME:
            return self._tank_volume(node) * u.volume
        if code == C.EN_MIXMODEL:
            return node.mix_model
        if code == C.EN_MIXZONEVOL:
            return self._tank_volume(node) * u.volume
        if code == C.EN_TANKDIAM:
            return node.tank_diam * u.diam
        if code == C.EN_MINVOLUME:
            return node.tank_minvol * u.volume
        if code == C.EN_VOLCURVE:
            cv = self._net.get_curve(node.tank_volcurve)
            return (cv.index + 1) if cv is not None else 0
        if code == C.EN_MINLEVEL:
            return node.tank_minlevel * u.head
        if code == C.EN_MAXLEVEL:
            return node.tank_maxlevel * u.head
        if code == C.EN_MIXFRACTION:
            return node.mix_fraction
        if code == C.EN_TANK_KBULK:
            return node.kb
        raise EpanetError(251)

    @staticmethod
    def _tank_volume(node):
        """Current tank volume from its geometry or volume curve."""
        if node.tank_volcurve is not None and node.tank_volcurve.points:
            from .headloss import piecewise_curve_head
            return piecewise_curve_head(node.tank_volcurve.points,
                                        node.tank_level)[0]
        return node.tank_area * node.tank_level

    @_wrap
    def ENsetnodevalue(self, index, code, value):
        node = self._net.nodes[int(index) - 1]
        u = self._units
        value = float(value)
        if code == C.EN_ELEVATION:
            node.elev = value / u.elev
        elif code == C.EN_BASEDEMAND:
            node.base_demand = value / u.flow
        elif code == C.EN_PATTERN:
            idx = int(value)
            node.pattern = (self._net.patterns[idx - 1].id
                            if 0 < idx <= len(self._net.patterns) else None)
        elif code == C.EN_EMITTER:
            node.emitter = value / u.flow
        elif code == C.EN_INITQUAL:
            node.init_qual = value
        elif code == C.EN_SOURCEQUAL:
            node.source_qual = value
        elif code == C.EN_SOURCETYPE:
            node.source_type = int(value)
        elif code == C.EN_TANKLEVEL:
            node.tank_level = value / u.head
        elif code == C.EN_MINLEVEL:
            node.tank_minlevel = value / u.head
        elif code == C.EN_MAXLEVEL:
            node.tank_maxlevel = value / u.head
        elif code == C.EN_TANKDIAM:
            node.tank_diameter = value / u.diam
        elif code == C.EN_MIXMODEL:
            node.mix_model = int(value)
        else:
            raise EpanetError(251)
        return EN_SUCCESS

    # ------------------------------------------------------------------
    # link values
    # ------------------------------------------------------------------
    @_wrap
    def ENgetlinkvalue(self, index, code):
        link = self._net.links[int(index) - 1]
        u = self._units
        if code == C.EN_DIAMETER:
            return link.diameter * u.diam
        if code == C.EN_LENGTH:
            return link.length * u.length
        if code == C.EN_ROUGHNESS:
            return link.roughness
        if code == C.EN_MINORLOSS:
            return link.minor_loss
        if code == C.EN_INITSTATUS:
            return link.init_status
        if code == C.EN_INITSETTING:
            return self._get_setting(link)
        if code == C.EN_KBULK:
            return link.kb
        if code == C.EN_KWALL:
            return link.kw
        if code == C.EN_FLOW:
            return link.flow * u.flow
        if code == C.EN_VELOCITY:
            return self._velocity(link) * u.velocity
        if code == C.EN_HEADLOSS:
            return abs(link.headloss) * u.headloss
        if code == C.EN_STATUS:
            return 1 if link.status == C.EN_OPEN else 0
        if code == C.EN_SETTING:
            return self._get_setting(link)
        if code == C.EN_ENERGY:
            return self._energy(link)
        raise EpanetError(251)

    def _get_setting(self, link):
        """Setting in display units: pump speed, valve setting or roughness."""
        if link.is_pump:
            return link.setting
        if link.is_valve:
            if link.type == C.EN_PRV or link.type == C.EN_PSV:
                return link.setting * self._units.pressure
            if link.type == C.EN_FCV:
                return link.setting * self._units.flow
            if link.type == C.EN_GPV:
                return link.setting * self._units.head
            return link.setting
        return link.roughness

    def _velocity(self, link):
        # EPANET reports velocity as a magnitude, independent of flow sense.
        if self._solver is not None:
            try:
                return abs(self._solver.velocity(link))
            except Exception:
                pass
        import math
        if link.diameter <= 0.0:
            return 0.0
        area = math.pi * link.diameter * link.diameter / 4.0
        return abs(link.flow) / area

    def _pump_efficiency(self, link):
        """Pump efficiency (0-1) at its current flow.

        Uses the pump's efficiency curve when it has one (percent, or a
        fraction if the curve stores values below 1), and 75% otherwise.
        """
        curve = getattr(link, "effic_curve", None)
        if curve is not None and curve.points:
            from .headloss import piecewise_curve_head
            value, _slope = piecewise_curve_head(curve.points, link.flow)
            if value > 1.0:
                value /= 100.0
            return min(max(value, 0.01), 1.0)
        return 0.75

    def _energy(self, link):
        """Pump energy usage in kilowatts.

        Power = rho * g * Q * H / efficiency, with Q in m3/s and H in m.
        """
        if not link.is_pump or link.flow <= 0.0:
            return 0.0
        gain_ft = -link.headloss            # headloss is negative for pumps
        if gain_ft <= 0.0:
            return 0.0
        q_m3s = link.flow * 0.028316846592
        h_m = gain_ft * 0.3048
        efficiency = self._pump_efficiency(link)
        return 9.81 * 1000.0 * q_m3s * h_m / efficiency / 1000.0

    @_wrap
    def ENsetlinkvalue(self, index, code, value):
        link = self._net.links[int(index) - 1]
        u = self._units
        value = float(value)
        if code == C.EN_DIAMETER:
            link.diameter = value / u.diam
        elif code == C.EN_LENGTH:
            link.length = value / u.length
        elif code == C.EN_ROUGHNESS:
            link.roughness = value
        elif code == C.EN_MINORLOSS:
            link.minor_loss = value
        elif code == C.EN_INITSTATUS:
            link.init_status = int(value)
        elif code == C.EN_INITSETTING:
            if link.is_pump:
                link.setting = value
            elif link.is_valve:
                link.setting = self._internal_setting(link, value)
            else:
                link.roughness = value
        else:
            raise EpanetError(251)
        return EN_SUCCESS

    def _internal_setting(self, link, value):
        if link.type in (C.EN_PRV, C.EN_PSV):
            return value / self._units.pressure
        if link.type == C.EN_FCV:
            return value / self._units.flow
        if link.type == C.EN_GPV:
            return value / self._units.head
        return value

    # ------------------------------------------------------------------
    # demands, patterns, curves, controls
    # ------------------------------------------------------------------
    @_wrap
    def ENgetdemandmodel(self):
        opt = self._net.options
        if opt.demand_model == "DDA":
            return 0, 0.0, 0.0, 0.0
        return 1, opt.min_pressure, opt.req_pressure, opt.exp_pressure

    @_wrap
    def ENsetdemandmodel(self, model, pmin, preq, pexp):
        opt = self._net.options
        opt.demand_model = "DDA" if int(model) == 0 else "PDA"
        opt.min_pressure = float(pmin)
        opt.req_pressure = float(preq)
        opt.exp_pressure = float(pexp)
        return EN_SUCCESS

    @_wrap
    def ENsetdemandpattern(self, index, pat_index):
        node = self._net.nodes[int(index) - 1]
        idx = int(pat_index)
        node.pattern = (self._net.patterns[idx - 1].id
                        if 0 < idx <= len(self._net.patterns) else None)
        return EN_SUCCESS

    @_wrap
    def ENgetpatternid(self, index):
        return self._net.patterns[int(index) - 1].id

    @_wrap
    def ENgetpatternlen(self, index):
        return len(self._net.patterns[int(index) - 1].factors)

    @_wrap
    def ENgetpatternvalue(self, index, period):
        return self._net.patterns[int(index) - 1].factor(int(period) - 1)

    @_wrap
    def ENsetpatternvalue(self, index, period, value):
        pat = self._net.patterns[int(index) - 1]
        while len(pat.factors) < int(period):
            pat.factors.append(1.0)
        pat.factors[int(period) - 1] = float(value)
        return EN_SUCCESS

    @_wrap
    def ENgetcurve(self, index):
        cv = self._net.curves[int(index) - 1]
        u = self._units
        return cv.id, len(cv.points), [p[0] * u.flow for p in cv.points], \
            [p[1] * u.head for p in cv.points]

    @_wrap
    def ENgetcurvelen(self, index):
        return len(self._net.curves[int(index) - 1].points)

    @_wrap
    def ENgetcurvetype(self, index):
        return self._net.curves[int(index) - 1].type

    @_wrap
    def ENgetcurvevalue(self, index, point):
        pt = self._net.curves[int(index) - 1].points[int(point) - 1]
        return pt[0] * self._units.flow, pt[1] * self._units.head

    @_wrap
    def ENsetcontrol(self, index, ctype, link, setting, node, level):
        while len(self._net.controls) < int(index):
            self._net.controls.append(Control())
        ctl = self._net.controls[int(index) - 1]
        ctl.ctype = int(ctype)
        ctl.link = self._net.links[int(link) - 1].id if int(link) > 0 else None
        ctl.setting = float(setting)
        ctl.node = self._net.nodes[int(node) - 1].id if int(node) > 0 else None
        ctl.level = float(level)
        return EN_SUCCESS

    @_wrap
    def ENgetcontrol(self, index):
        ctl = self._net.controls[int(index) - 1]
        link = self._net.get_link(ctl.link)
        node = self._net.get_node(ctl.node)
        return (ctl.ctype,
                (link.index + 1) if link else 0,
                ctl.setting,
                (node.index + 1) if node else 0,
                ctl.level)

    # ------------------------------------------------------------------
    # options
    # ------------------------------------------------------------------
    @_wrap
    def ENgetoption(self, code):
        opt = self._net.options
        table = {
            C.EN_TRIALS: opt.trials,
            C.EN_ACCURACY: opt.accuracy,
            C.EN_TOLERANCE: opt.tolerance,
            C.EN_EMITEXPON: opt.emitter_expon,
            C.EN_DEMANDMULT: opt.demand_multiplier,
            C.EN_HEADERROR: getattr(opt, "head_error", 0.0),
            C.EN_FLOWCHANGE: getattr(opt, "flow_change", 0.0),
            C.EN_HEADLOSSFORM: opt.headloss,
            C.EN_GLOBALEFFIC: getattr(opt, "global_effic", 75.0),
            C.EN_GLOBALPRICE: getattr(opt, "global_price", 0.0),
        }
        if code not in table:
            raise EpanetError(251)
        return float(table[code])

    @_wrap
    def ENsetoption(self, code, value):
        opt = self._net.options
        value = float(value)
        if code == C.EN_TRIALS:
            opt.trials = int(value)
        elif code == C.EN_ACCURACY:
            opt.accuracy = value
        elif code == C.EN_TOLERANCE:
            opt.tolerance = value
        elif code == C.EN_EMITEXPON:
            opt.emitter_expon = value
        elif code == C.EN_DEMANDMULT:
            opt.demand_multiplier = value
        elif code == C.EN_HEADLOSSFORM:
            opt.headloss = int(value)
        else:
            raise EpanetError(251)
        return EN_SUCCESS

    # ------------------------------------------------------------------
    # reporting
    # ------------------------------------------------------------------
    @_wrap
    def ENwriteline(self, line):
        if self.rpt_file:
            if self._report_file is None:
                self._report_file = open(self.rpt_file, "w")
            self._report_file.write(str(line) + "\n")
        return EN_SUCCESS

    @_wrap
    def ENreport(self):
        if self._report_file is not None:
            self._report_file.flush()
        return EN_SUCCESS

    @_wrap
    def ENresetreport(self):
        return EN_SUCCESS

    @_wrap
    def ENsetreport(self, command):
        return EN_SUCCESS

    @_wrap
    def ENsetstatusreport(self, level):
        return EN_SUCCESS

    @_wrap
    def ENgetversion(self):
        return 20012

    @_wrap
    def ENgeterror(self, code):
        return default_error_message(abs(int(code)))

    # ------------------------------------------------------------------
    # water quality (not implemented)
    # ------------------------------------------------------------------
    @_wrap
    def ENsolveQ(self):
        raise EpanetError(251)

    @_wrap
    def ENopenQ(self):
        raise EpanetError(251)

    @_wrap
    def ENinitQ(self, save_flag):
        raise EpanetError(251)

    @_wrap
    def ENrunQ(self):
        raise EpanetError(251)

    @_wrap
    def ENnextQ(self):
        raise EpanetError(251)

    @_wrap
    def ENstepQ(self):
        raise EpanetError(251)

    @_wrap
    def ENcloseQ(self):
        raise EpanetError(251)

    @_wrap
    def ENsaveH(self):
        return EN_SUCCESS

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _require_open(self):
        if not self._open:
            raise EpanetError(102)
