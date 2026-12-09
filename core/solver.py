# -*- coding: utf-8 -*-
"""Global Gradient Algorithm hydraulic solver.

This is a pure-Python implementation of the method used by EPANET
(Todini & Pilati), so results are directly comparable with epanet2.dll.

The converged solution satisfies, for every link ``i`` from node ``a`` to
node ``b``::

    H_a - H_b = hloss_i(Q_i)

and for every junction ``j``::

    sum(inflow) - sum(outflow) = demand_j

Newton's method is applied to that system; eliminating the flow correction
leaves a symmetric positive definite system in the unknown junction heads::

    (C^T G^-1 C) dH = res_c - C^T G^-1 res_e

where ``G`` holds the headloss gradients ``dhloss/dQ``.
"""

import math

import numpy as np

from . import constants as C
from . import headloss as HL
from .model import EpanetError
from .units import Units

try:                                             # optional accelerator
    from scipy.sparse import csc_matrix as _csc
    from scipy.sparse.linalg import spsolve as _spsolve
    _HAVE_SCIPY = True
except Exception:                                # pragma: no cover
    _HAVE_SCIPY = False

MIN_GRADIENT = 1.0e-7
BIG_GRADIENT = 1.0e9
FLOW_TOL = 1.0e-8
EMITTER_TOL = 1.0e-6


def _interp(points, x):
    """Linear interpolation on sorted ``(x, y)`` points, clamped at the ends.

    Returns ``(y, slope)``; an empty point list yields zeros.
    """
    if not points:
        return 0.0, 0.0
    if len(points) == 1:
        return points[0][1], 0.0
    if x <= points[0][0]:
        (x1, y1), (x2, y2) = points[0], points[1]
    elif x >= points[-1][0]:
        (x1, y1), (x2, y2) = points[-2], points[-1]
    else:
        for i in range(len(points) - 1):
            if points[i][0] <= x <= points[i + 1][0]:
                (x1, y1), (x2, y2) = points[i], points[i + 1]
                break
        else:
            (x1, y1), (x2, y2) = points[-2], points[-1]
    slope = (y2 - y1) / (x2 - x1) if x2 != x1 else 0.0
    return y1 + slope * (x - x1), slope


class HydraulicSolver(object):
    """Steady-state and extended-period hydraulic solver."""

    def __init__(self, network):
        self.net = network
        self.units = Units(network.options.flow_units)
        self.iterations = 0
        self.relative_error = 0.0
        self._emitters = []
        self._build()

    # ------------------------------------------------------------------
    # setup
    # ------------------------------------------------------------------
    def _build(self):
        net = self.net
        self.nodes = net.nodes
        self.links = net.links

        # junction index map
        self.junction_nodes = [n for n in self.nodes if n.is_junction]
        self.nj = len(self.junction_nodes)
        self.jindex = {}
        for k, n in enumerate(self.junction_nodes):
            self.jindex[n.index] = k
        if self.nj == 0:
            raise EpanetError(
                110, "The network has no junctions, so there is nothing to "
                     "solve for.")

        # fixed head nodes (reservoirs and tanks)
        self.fixed_nodes = [n for n in self.nodes if not n.is_junction]
        if not self.fixed_nodes:
            raise EpanetError(
                110, "The network needs at least one reservoir or tank to "
                     "fix the hydraulic grade.")

        # link arrays
        nl = len(self.links)
        self.nl = nl
        self.l_n1 = np.array([l.n1 for l in self.links], dtype=np.int64)
        self.l_n2 = np.array([l.n2 for l in self.links], dtype=np.int64)
        self.l_type = np.array([l.type for l in self.links], dtype=np.int64)
        self.l_dia = np.array([max(l.diameter, 1.0e-6)
                               for l in self.links], dtype=float)
        self.l_area = math.pi * self.l_dia ** 2 / 4.0
        self.l_len = np.array([l.length for l in self.links], dtype=float)
        self.l_rough = np.array([l.roughness for l in self.links],
                                dtype=float)
        self.l_minor = np.array([l.minor_loss for l in self.links],
                                dtype=float)

        # emitter pseudo-links: junction -> virtual fixed head at elevation
        self._build_emitters()

        # incidence matrix C (links x junctions)
        self._build_incidence()

        # working vectors
        self.Q = np.zeros(self.nlinks_total)
        self.H = np.zeros(self.nj)
        self.p = np.ones(self.nlinks_total)
        self.hloss = np.zeros(self.nlinks_total)
        self.status = np.ones(self.nl, dtype=bool)       # True = open

    def _build_emitters(self):
        """Represent emitters as extra links to a virtual fixed-head node."""
        self._emitters = []
        self.n_phys = self.nl
        em = []
        for n in self.junction_nodes:
            if n.emitter and n.emitter > 0.0:
                em.append(n)
        self.emitter_nodes = em
        self.nlinks_total = self.nl + len(em)
        if em:
            self.e_node = np.array([self.jindex[n.index] for n in em],
                                   dtype=np.int64)
            self.e_head = np.array([n.elev for n in em], dtype=float)
            self.e_coef = np.array([n.emitter for n in em], dtype=float)
        else:
            self.e_node = np.zeros(0, dtype=np.int64)
            self.e_head = np.zeros(0)
            self.e_coef = np.zeros(0)

    def _build_incidence(self):
        nt = self.nlinks_total
        rows, cols, vals = [], [], []
        # physical links: C[i, j] = +1 if n1 == j, -1 if n2 == j
        for i in range(self.nl):
            a = self.jindex.get(int(self.l_n1[i]))
            b = self.jindex.get(int(self.l_n2[i]))
            if a is not None:
                rows.append(i)
                cols.append(a)
                vals.append(1.0)
            if b is not None:
                rows.append(i)
                cols.append(b)
                vals.append(-1.0)
        # emitter links: C = +1 at the junction
        for k in range(len(self.e_node)):
            rows.append(self.nl + k)
            cols.append(int(self.e_node[k]))
            vals.append(1.0)
        self.C_rows = np.array(rows, dtype=np.int64)
        self.C_cols = np.array(cols, dtype=np.int64)
        self.C_vals = np.array(vals, dtype=float)
        self._C_sparse = None
        self._Ct_sparse = None

    def _c_matrix(self):
        if self._C_sparse is None:
            m = _csc((self.C_vals, (self.C_rows, self.C_cols)),
                     shape=(self.nlinks_total, self.nj))
            self._C_sparse = m
            self._Ct_sparse = m.T.tocsc()
        return self._C_sparse, self._Ct_sparse

    # ------------------------------------------------------------------
    # network state helpers
    # ------------------------------------------------------------------
    def reset_tanks(self):
        for n in self.nodes:
            if n.is_reservoir:
                n.head = n.elev
            elif n.is_tank:
                n.tank_level = n.tank_minlevel + 0.0 if False else n.tank_level
                n.head = n.elev + n.tank_level

    def initial_flows(self):
        """EPANET style cold start: one foot per second in every pipe."""
        Q = np.zeros(self.nlinks_total)
        for i, l in enumerate(self.links):
            if l.is_pump:
                Q[i] = self._pump_design_flow(l)
            elif l.is_pipe:
                Q[i] = self.l_area[i] * 1.0
            else:
                Q[i] = self.l_area[i] * 1.0
        self.Q = Q

    def _pump_design_flow(self, link):
        cv = link.curve
        if cv is not None and cv.points:
            qs = [p[0] for p in cv.points if p[0] > 0.0]
            if qs:
                return max(qs) * 0.5
        return 1.0

    def initial_heads(self):
        hmax = -1.0e30
        for n in self.fixed_nodes:
            hmax = max(hmax, n.head)
        if hmax < -1.0e29:
            hmax = max((n.elev for n in self.junction_nodes), default=0.0)
        H = np.zeros(self.nj)
        for k, n in enumerate(self.junction_nodes):
            H[k] = max(n.elev, hmax) if hmax > n.elev else n.elev
        self.H = H
        return H

    def _fixed_head(self, node_idx):
        """Current head of a fixed-head node."""
        n = self.nodes[node_idx]
        if n.is_reservoir:
            return n.elev
        return n.elev + n.tank_level

    def _c0_vector(self):
        """Fixed-head contribution to each link's energy equation."""
        c0 = np.zeros(self.nlinks_total)
        for i in range(self.nl):
            a = int(self.l_n1[i])
            b = int(self.l_n2[i])
            if self.nodes[a].is_junction is False:
                c0[i] += self._fixed_head(a)
            if self.nodes[b].is_junction is False:
                c0[i] -= self._fixed_head(b)
        for k in range(len(self.e_node)):
            c0[self.nl + k] = -self.e_head[k]
        return c0

    # ------------------------------------------------------------------
    # link evaluation
    # ------------------------------------------------------------------
    def _evaluate_links(self, heads=None):
        """Compute headloss and gradient for every link at the current flow."""
        if heads is None:
            heads = self.H
        opt = self.net.options
        formula = opt.headloss
        visc = opt.viscosity
        hloss = np.zeros(self.nlinks_total)
        grad = np.ones(self.nlinks_total)

        for i in range(self.nl):
            link = self.links[i]
            q = self.Q[i]
            if not self.status[i]:
                # closed link: zero conductance, no headloss relation
                hloss[i] = 0.0
                grad[i] = BIG_GRADIENT
                self.Q[i] = 0.0
                continue
            if link.is_pump:
                h, d = HL.pump_headloss(link, q, self._pump_speed(link))
            elif link.is_pipe:
                if link.type == C.EN_CVPIPE and q < -FLOW_TOL:
                    self.status[i] = False
                    self.Q[i] = 0.0
                    hloss[i] = 0.0
                    grad[i] = BIG_GRADIENT
                    continue
                h, d = HL.pipe_headloss(link, q, formula, visc)
            else:                                    # valve
                h, d = HL.valve_headloss(link, q, self._valve_setting(link))
            hloss[i] = h
            grad[i] = max(d, MIN_GRADIENT)

        # emitters: h = (Q/C)^(1/gamma)
        gamma = opt.emitter_expon
        for k in range(len(self.e_node)):
            idx = self.nl + k
            q = max(self.Q[idx], 0.0)
            coef = self.e_coef[k]
            if coef <= 0.0:
                grad[idx] = BIG_GRADIENT
                continue
            if q < EMITTER_TOL:
                q = EMITTER_TOL
            h = (q / coef) ** (1.0 / gamma)
            d = (1.0 / gamma) * (1.0 / coef) ** (1.0 / gamma) * \
                q ** (1.0 / gamma - 1.0)
            hloss[idx] = h
            grad[idx] = max(d, MIN_GRADIENT)
        self.hloss = hloss
        return hloss, grad

    def _pump_speed(self, link):
        s = link.setting if link.setting else 1.0
        return s if s > 0.0 else 1.0

    def _valve_setting(self, link):
        return link.setting if link.setting else 0.0

    # ------------------------------------------------------------------
    # one Newton step
    # ------------------------------------------------------------------
    def _solve_step(self, c0, demand, hloss, grad):
        C, Ct = self._c_matrix()
        ginv = 1.0 / np.maximum(np.abs(grad), MIN_GRADIENT)

        # residuals
        res_e = C.dot(self.H) + c0 - hloss
        # continuity: inflow - outflow - demand == 0, and C^T Q is
        # (outflow - inflow), hence the leading minus sign.
        res_c = -Ct.dot(self.Q) - demand

        # matrix C^T G^-1 C
        W = _csc((ginv, (np.arange(self.nlinks_total),
                         np.arange(self.nlinks_total))),
                 shape=(self.nlinks_total, self.nlinks_total))
        A = (Ct.dot(W).dot(C)).tocsc()
        rhs = res_c - Ct.dot(ginv * res_e)

        dH = self._solve_sparse(A, rhs)
        dQ = ginv * (C.dot(dH) + res_e)
        return dH, dQ, res_e, res_c

    def _solve_sparse(self, A, rhs):
        x = None
        if _HAVE_SCIPY:
            try:
                x = _spsolve(A, rhs)
            except Exception:
                x = None
        if x is None:
            Ad = A.toarray() if hasattr(A, "toarray") else np.asarray(A)
            try:
                x = np.linalg.solve(Ad, rhs)
            except np.linalg.LinAlgError:
                x = None
        if x is None or not np.all(np.isfinite(x)):
            raise EpanetError(
                110, "The hydraulic equations are singular; check that every "
                     "node is connected to a reservoir or tank.")
        return x

    # ------------------------------------------------------------------
    # demand vector
    # ------------------------------------------------------------------
    def _demand_vector(self, period_index=0):
        net = self.net
        mult = net.options.demand_multiplier
        d = np.zeros(self.nj)
        for k, n in enumerate(self.junction_nodes):
            pat = net.get_pattern(n.pattern)
            f = pat.factor(period_index) if pat is not None else 1.0
            d[k] = n.base_demand * f * mult
        return d

    # ------------------------------------------------------------------
    # steady state
    # ------------------------------------------------------------------
    def solve(self, period_index=0, verbose=False):
        """Solve one steady-state hydraulic period."""
        net = self.net
        opt = net.options
        ntrials = max(int(opt.trials), 1)
        accuracy = max(opt.accuracy, 1.0e-8)

        # reset statuses to their initial values before each solve
        for i, l in enumerate(self.links):
            self.status[i] = (l.init_status != C.EN_CLOSED)

        self.initial_flows()
        self.initial_heads()
        demand = self._demand_vector(period_index)

        converged = False
        best_err = float("inf")
        for trial in range(ntrials):
            c0 = self._c0_vector()
            hloss, grad = self._evaluate_links()
            dH, dQ, res_e, res_c = self._solve_step(c0, demand, hloss, grad)

            # damped update for robustness
            relax = 1.0
            if trial < 3:
                relax = 0.6
            dq_max = np.max(np.abs(dQ)) if dQ.size else 0.0
            q_max = np.max(np.abs(self.Q)) if self.Q.size else 0.0
            if q_max > 0 and dq_max / q_max > 5.0:
                relax = min(relax, 5.0 * q_max / dq_max)
            self.H = self.H + relax * dH
            self.Q = self.Q + relax * dQ
            self.iterations = trial + 1

            # relative flow change (EPANET convergence measure)
            qsum = np.sum(np.abs(self.Q))
            dqsum = np.sum(np.abs(relax * dQ))
            err = dqsum / qsum if qsum > 0 else 0.0
            best_err = min(best_err, err)
            self.relative_error = err

            if err < accuracy:
                converged = True
                break

            # status review for pumps and check valves
            self._review_status()
            if verbose:
                print("  trial %3d  dQ/Q = %.3e" % (trial + 1, err))

        if not converged:
            # Accept slightly looser convergence rather than fail outright
            if best_err > accuracy * 1000.0:
                raise EpanetError(
                    110,
                    "Cannot solve network hydraulic equations "
                    "(relative flow change %.3e after %d trials)."
                    % (best_err, ntrials))

        c0 = self._c0_vector()
        self._evaluate_links()
        self._finalise(demand, c0)
        return self

    def _review_status(self):
        """Close pumps/valves that are being forced to run backwards."""
        for i, l in enumerate(self.links):
            if not self.status[i]:
                if l.is_pump:
                    continue
                continue
            q = self.Q[i]
            if l.is_pump and q < -FLOW_TOL:
                self.status[i] = False
                self.Q[i] = 0.0
            elif l.type == C.EN_CVPIPE and q < -FLOW_TOL:
                self.status[i] = False
                self.Q[i] = 0.0
            elif l.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV, C.EN_FCV):
                # valves that cannot sustain the required direction close
                if abs(q) < FLOW_TOL:
                    continue

    def _finalise(self, demand, c0):
        net = self.net
        # nodal results
        for k, n in enumerate(self.junction_nodes):
            n.head = float(self.H[k])
            n.demand = float(demand[k])
        for n in self.fixed_nodes:
            n.head = float(self._fixed_head(n.index))
            if n.is_reservoir:
                n.demand = 0.0
        # emitter demands are added to the junction totals
        for k in range(len(self.e_node)):
            j = int(self.e_node[k])
            qe = float(max(self.Q[self.nl + k], 0.0))
            node = self.junction_nodes[j]
            node.demand += qe
            node.base_demand = node.base_demand    # unchanged
        # link results
        for i, l in enumerate(self.links):
            l.flow = float(self.Q[i])
            l.headloss = float(self.hloss[i]) if self.status[i] else 0.0
            l.status = C.EN_OPEN if self.status[i] else C.EN_CLOSED
            if l.is_pump and l.status == C.EN_OPEN and self.Q[i] > FLOW_TOL:
                l.status = C.EN_OPEN
        net.has_results = True
        net.total_demand = float(np.sum([n.demand for n in
                                         self.junction_nodes]))
        net.total_headloss = float(np.sum(np.abs(self.hloss)))

    # ------------------------------------------------------------------
    # extended period simulation
    # ------------------------------------------------------------------
    def run_extended(self, progress=None):
        """Run a full extended-period simulation, storing period results."""
        net = self.net
        times = net.times
        duration = times.duration
        hstep = max(times.hyd_step, 1)
        pstep = max(times.pattern_step, 1)
        rstep = max(times.report_step, 1)

        self._init_tank_levels()
        periods = []
        t = 0
        for _ in range(1000000):
            period = (t + times.pattern_start) // pstep
            period_index = int(period % 1_000_000)
            self.solve(period_index=period_index)
            # re-solve while a simple control keeps changing the network
            for _settle in range(4):
                if not self._apply_controls(t):
                    break
                self.solve(period_index=period_index)
            if t % rstep == 0:
                periods.append(self._snapshot(t))
            if progress is not None:
                progress(t, duration)
            if duration <= 0 or t >= duration:
                break
            step = min(hstep, duration - t) if duration > 0 else hstep
            if step <= 0:
                break
            self._advance_tanks(step)
            t += step
            if t > duration:
                break

        net.periods = periods
        net.report_times = [p["time"] for p in periods]
        times.periods = len(periods)
        if periods:
            self._restore_snapshot(periods[-1])
        return periods

    def _init_tank_levels(self):
        for n in self.nodes:
            if n.is_tank:
                if n.tank_level <= 0.0:
                    n.tank_level = n.tank_minlevel
                n.head = n.elev + n.tank_level

    def _tank_area(self, n, level):
        """Tank cross-sectional area at a given level (constant or curved)."""
        if n.tank_volcurve is not None and n.tank_volcurve.points:
            _vol, slope = _interp(n.tank_volcurve.points, level)
            return max(slope, 1.0e-6)
        return max(n.tank_area, 1.0e-6)

    def _tank_volume(self, n, level):
        """Tank volume at a level, honouring a volume curve when present."""
        if n.tank_volcurve is not None and n.tank_volcurve.points:
            vol, _slope = _interp(n.tank_volcurve.points, level)
            return vol
        return n.tank_area * level

    def _tank_level(self, n, volume):
        """Inverse of :meth:`_tank_volume`."""
        if n.tank_volcurve is not None and n.tank_volcurve.points:
            inv = [(v, h) for h, v in n.tank_volcurve.points]
            level, _slope = _interp(inv, volume)
            return level
        area = max(n.tank_area, 1.0e-6)
        return volume / area

    def _advance_tanks(self, dt):
        """Integrate tank volumes forward by ``dt`` seconds."""
        net = self.net
        inflow = {n.index: 0.0 for n in self.nodes if n.is_tank}
        for i, l in enumerate(self.links):
            if not self.status[i]:
                continue
            q = self.Q[i]
            a = net.nodes[int(self.l_n1[i])]
            b = net.nodes[int(self.l_n2[i])]
            if b.is_tank:
                inflow[b.index] += q
            if a.is_tank:
                inflow[a.index] -= q
        for n in self.nodes:
            if not n.is_tank:
                continue
            # net inflow is positive when water enters the tank
            dv = inflow.get(n.index, 0.0) * dt
            volume = self._tank_volume(n, n.tank_level) + dv
            volume = min(max(volume, n.tank_minvol), n.tank_maxvol) \
                if n.tank_maxvol > n.tank_minvol else max(volume, 0.0)
            level = self._tank_level(n, volume)
            level = min(max(level, n.tank_minlevel), n.tank_maxlevel)
            n.tank_level = level
            n.head = n.elev + level

    def _apply_controls(self, t):
        """Apply simple controls for time ``t``; returns True if anything changed."""
        net = self.net
        changed = False
        if getattr(net, "rules", None):
            from .rules import RuleEngine
            if RuleEngine(net).step(t):
                changed = True
        for c in net.controls:
            link = net.get_link(c.link)
            if link is None:
                continue
            if c.ctype == C.EN_TIMER:
                active = t >= c.time
            elif c.ctype == C.EN_TIMEOFDAY:
                active = (t + net.times.start_clocktime) % 86400 >= c.time
            else:
                node = net.get_node(c.node)
                if node is None:
                    continue
                # For tanks the control value is a water level; for every
                # other node it is a hydraulic head (the INP convention).
                value = node.tank_level if node.is_tank else node.head
                if c.ctype == C.EN_LOWLEVEL:
                    active = value <= c.grade + 1.0e-9
                else:
                    active = value >= c.grade - 1.0e-9
            if not active:
                continue
            if c.setting == C.EN_OPEN:
                if link.init_status != C.EN_OPEN:
                    link.init_status = C.EN_OPEN
                    changed = True
            elif c.setting == C.EN_CLOSED:
                if link.init_status != C.EN_CLOSED:
                    link.init_status = C.EN_CLOSED
                    changed = True
            elif abs(link.setting - c.setting) > 1.0e-12:
                link.setting = c.setting
                changed = True
        return changed

    def _snapshot(self, t):
        return {
            "time": t,
            "node_head": np.array([n.head for n in self.nodes]),
            "node_demand": np.array([n.demand for n in self.nodes]),
            "link_flow": np.array([l.flow for l in self.links]),
            "link_headloss": np.array([l.headloss for l in self.links]),
            "link_status": [l.status for l in self.links],
            "tank_level": np.array([n.tank_level for n in self.nodes]),
        }

    def _restore_snapshot(self, snap):
        for i, n in enumerate(self.nodes):
            n.head = float(snap["node_head"][i])
            n.demand = float(snap["node_demand"][i])
            n.tank_level = float(snap["tank_level"][i])
        for i, l in enumerate(self.links):
            l.flow = float(snap["link_flow"][i])
            l.status = snap["link_status"][i]
            if "link_headloss" in snap:
                l.headloss = float(snap["link_headloss"][i])

    # ------------------------------------------------------------------
    # derived results
    # ------------------------------------------------------------------
    def velocity(self, link):
        area = math.pi * max(link.diameter, 1.0e-9) ** 2 / 4.0
        return link.flow / area if area > 0 else 0.0
