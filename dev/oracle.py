"""Independent oracle: solve the same network with a completely separate
formulation (loop equations / Hardy-Cross style Newton on all unknowns)
and compare against the GGA engine. Shares no solver code."""

import sys, os, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import read_inp
from core import constants as C
from core.units import Units
from core import headloss as HL


def solve_independent(net):
    u = Units(net.options.flow_units)
    nodes = net.nodes
    links = net.links
    nn = len(nodes)
    nl = len(links)
    # unknowns: head at each junction + flow in each link
    jidx = {}
    for n in nodes:
        if n.is_junction:
            jidx[n.index] = len(jidx)
    nj = len(jidx)
    nx = nj + nl

    def fixed_head(n):
        return n.elev if n.is_reservoir else n.elev + n.tank_level

    def resid(x):
        H = np.zeros(nn)
        for n in nodes:
            if n.is_junction:
                H[n.index] = x[jidx[n.index]]
            else:
                H[n.index] = fixed_head(n)
        Q = x[nj:nj + nl]
        F = np.zeros(nx)
        # continuity at junctions
        for n in nodes:
            if not n.is_junction:
                continue
            r = 0.0
            for i, l in enumerate(links):
                if l.n2 == n.index:
                    r += Q[i]
                if l.n1 == n.index:
                    r -= Q[i]
            F[jidx[n.index]] = r - n.demand
        # energy on every link
        for i, l in enumerate(links):
            a, b = nodes[l.n1], nodes[l.n2]
            if l.is_pump:
                gain = -HL.pump_headloss(l, Q[i], 1.0)[0]
                F[nj + i] = H[a.index] + gain - H[b.index]
            else:
                hf = HL.pipe_headloss(l, Q[i], net.options.headloss)[0]
                F[nj + i] = H[a.index] - hf - H[b.index]
        return F, H, Q

    def jac(x):
        J = np.zeros((nx, nx))
        H = np.zeros(nn)
        for n in nodes:
            if n.is_junction:
                H[n.index] = x[jidx[n.index]]
            else:
                H[n.index] = fixed_head(n)
        Q = x[nj:nj + nl]
        for n in nodes:
            if not n.is_junction:
                continue
            for i, l in enumerate(links):
                if l.n2 == n.index:
                    J[jidx[n.index], nj + i] += 1.0
                if l.n1 == n.index:
                    J[jidx[n.index], nj + i] -= 1.0
        for i, l in enumerate(links):
            a, b = nodes[l.n1], nodes[l.n2]
            row = nj + i
            if a.is_junction:
                J[row, jidx[a.index]] += 1.0
            if b.is_junction:
                J[row, jidx[b.index]] -= 1.0
            if l.is_pump:
                d = HL.pump_headloss(l, Q[i], 1.0)[1]
            else:
                d = HL.pipe_headloss(l, Q[i], net.options.headloss)[1]
            J[row, nj + i] = -d
        return J

    x = np.zeros(nx)
    for n in nodes:
        if n.is_junction:
            x[jidx[n.index]] = 120.0
    for i, l in enumerate(links):
        x[nj + i] = 0.1 if l.is_pump else -0.05
    for it in range(100):
        F, H, Q = resid(x)
        err = np.max(np.abs(F))
        if err < 1e-10:
            break
        J = jac(x)
        dx = np.linalg.solve(J, -F)
        # damping
        lam = 1.0
        for _ in range(30):
            xn = x + lam * dx
            Fn, _, _ = resid(xn)
            if np.max(np.abs(Fn)) < err:
                break
            lam *= 0.5
        x = xn
    F, H, Q = resid(x)
    return H, Q, it, np.max(np.abs(F))


def compare(path):
    net = read_inp(path)
    u = Units(net.options.flow_units)
    for n in net.nodes:
        n.demand = n.base_demand
    # need demand vector applied
    from core.solver import HydraulicSolver
    s = HydraulicSolver(net)
    s.solve()
    print("=== %s ===" % os.path.basename(path))
    H2, Q2, it, err = solve_independent(net)
    print("independent oracle: iters=%d residual=%.2e" % (it, err))
    worst_h = 0.0
    worst_q = 0.0
    for n in net.nodes:
        d = abs(n.head - H2[n.index])
        worst_h = max(worst_h, d)
        print("  node %-4s gga=%10.5f  orac=%10.5f  diff=%.2e"
              % (n.id, n.head, H2[n.index], d))
    for i, l in enumerate(net.links):
        d = abs(l.flow - Q2[i])
        worst_q = max(worst_q, d)
        print("  link %-4s gga=%10.5f  orac=%10.5f  diff=%.2e"
              % (l.id, l.flow, Q2[i], d))
    print("  worst head diff %.3e ft, worst flow diff %.3e cfs" % (worst_h, worst_q))
    return worst_h, worst_q


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    tot_h = tot_q = 0.0
    for f in ("net2.inp", "net4.inp", "test.inp"):
        p = os.path.join(here, f)
        if not os.path.exists(p):
            continue
        try:
            h, q = compare(p)
            tot_h = max(tot_h, h)
            tot_q = max(tot_q, q)
        except Exception as e:
            print("  FAILED", f, type(e).__name__, e)
        print()
    print("WORST over all: head %.3e  flow %.3e" % (tot_h, tot_q))
