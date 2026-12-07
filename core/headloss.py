# -*- coding: utf-8 -*-
"""Link headloss laws for the global gradient algorithm.

All functions operate in EPANET internal units (feet, cfs) and return a
``(headloss, dheadloss/dQ)`` pair.  ``headloss`` is positive when flow runs
from the link's start node to its end node.
"""

import math

from . import constants as C

GRAVITY = 32.174          # ft/s^2
VISCOSITY = 1.1e-5        # kinematic viscosity of water at 20 C, ft^2/s
HW_EXPONENT = 1.852
HW_RESIST = 4.727         # US customary constant in the Hazen-Williams form
DW_RESIST = 0.02517       # 8 / (pi^2 * g)
CM_RESIST = 4.66          # Chezy-Manning constant
Q_MIN = 1.0e-8            # flow floor used to keep derivatives finite
CV_TOL = 1.0e-4


def _signed_pow(q, n, dq):
    """Return ``q * |q|**(n-1)`` and its derivative, safely."""
    aq = abs(q)
    if aq < dq:
        aq = dq
        if q < 0.0:
            aq = -aq
    return q * (abs(q) if abs(q) > 0.0 else dq) ** (n - 1.0), n * aq ** (n - 1.0)


def hazen_williams(length, diam, roughness, q):
    """Hazen-Williams headloss for a full circular pipe."""
    if diam <= 0.0 or roughness <= 0.0:
        return C.BIG * q, C.BIG
    r = HW_RESIST * length / (roughness ** HW_EXPONENT * diam ** 4.871)
    aq = max(abs(q), Q_MIN)
    h = r * q * aq ** (HW_EXPONENT - 1.0)
    d = HW_EXPONENT * r * aq ** (HW_EXPONENT - 1.0)
    return h, d


def darcy_friction(re, diam, roughness):
    """Darcy-Weisbach friction factor (Colebrook-White with laminar branch)."""
    if re <= 0.0:
        return 0.0
    if re < 2000.0:
        return 64.0 / re
    rr = roughness / (3.7 * diam)
    # Solve 1/sqrt(f) = -2 log10(rr + 2.51/(Re sqrt(f))) by fixed point.
    x = 1.0 / math.sqrt(0.03)
    for _ in range(8):
        nx = -2.0 * math.log10(rr + 2.51 * x / re)
        if not (nx == nx) or nx <= 0.0:      # NaN guard
            break
        if abs(nx - x) < 1.0e-9:
            x = nx
            break
        x = nx
    return 1.0 / (x * x)


def darcy_weisbach(length, diam, roughness, q, viscosity=1.0):
    """Darcy-Weisbach headloss; ``roughness`` is the absolute roughness."""
    if diam <= 0.0:
        return C.BIG * q, C.BIG
    area = math.pi * diam * diam / 4.0
    vel = abs(q) / area
    re = vel * diam / (VISCOSITY * viscosity)
    if re <= 0.0:
        return 0.0, 1.0e-6
    f = darcy_friction(re, diam, roughness)
    r = DW_RESIST * f * length / diam ** 5
    aq = max(abs(q), Q_MIN)
    h = r * q * aq
    d = 2.0 * r * aq
    return h, d


def chezy_manning(length, diam, roughness, q):
    """Chezy-Manning headloss; ``roughness`` is Manning's n (milled feet)."""
    n = roughness
    if diam <= 0.0 or n <= 0.0:
        return C.BIG * q, C.BIG
    r = CM_RESIST * n * n * length / diam ** (16.0 / 3.0)
    aq = max(abs(q), Q_MIN)
    h = r * q * aq
    d = 2.0 * r * aq
    return h, d


def minor_loss(diam, coeff, q):
    """Minor (local) loss for a fitting."""
    if diam <= 0.0 or coeff <= 0.0:
        return 0.0, 0.0
    area = math.pi * diam * diam / 4.0
    k = coeff / (2.0 * GRAVITY * area * area)
    aq = max(abs(q), Q_MIN)
    return k * q * aq, 2.0 * k * aq


def pipe_headloss(link, q, formula, viscosity=1.0):
    """Combined friction + minor headloss for a pipe."""
    if link.length <= 0.0:
        h, d = 0.0, 0.0
    elif formula == C.EN_HW:
        h, d = hazen_williams(link.length, link.diameter, link.roughness, q)
    elif formula == C.EN_DW:
        h, d = darcy_weisbach(
            link.length, link.diameter, link.roughness / 1000.0, q, viscosity)
    else:
        h, d = chezy_manning(link.length, link.diameter,
                             link.roughness / 1000.0, q)
    if link.minor_loss > 0.0:
        hm, dm = minor_loss(link.diameter, link.minor_loss, q)
        h += hm
        d += dm
    return h, d


# --- pump curves ---------------------------------------------------------

def fit_power_curve(points):
    """Fit ``h = h0 - r*q**m`` to published pump curve points.

    Returns ``(h0, r, m)`` or ``None`` when a fit is impossible.
    EPANET handles 1, 3 and n point curves with this same model.
    """
    pts = [p for p in points if p[0] >= 0.0]
    if not pts:
        return None
    pts.sort(key=lambda p: p[0])
    if len(pts) == 1:
        q1, h1 = pts[0]
        if q1 <= 0.0:
            return None
        h0 = 1.333333 * h1
        return h0, 0.333333 * h0 / (q1 * q1), 2.0
    if len(pts) == 2:
        (q1, h1), (q2, h2) = pts
        if q1 <= 0.0:
            # Shutoff head given directly: h0 = h1, exponent 2.
            if h1 <= h2 or q2 <= 0.0:
                return None
            return h1, (h1 - h2) / (q2 * q2), 2.0
        h0 = 1.333333 * h1
        if q2 <= q1 or h0 <= h2:
            return None
        return h0, (h0 - h2) / (q2 * q2), 2.0

    (q1, h1), (q2, h2), (q3, h3) = pts[0], pts[len(pts) // 2], pts[-1]
    if not (q1 < q2 < q3) or not (h1 > h2 > h3):
        # Rejecting a non-monotone set lets the caller fall back to a
        # piecewise interpolation of the published points.
        return None
    if q1 <= 0.0:
        # A curve pinned at zero flow states the shutoff head directly.
        if h1 <= h2 or q2 <= 0.0:
            return None
        ratio = (h1 - h2) / (h1 - h3)
        if not (0.0 < ratio < 1.0):
            return None
        m = math.log(ratio) / math.log(q2 / q3)
        if not (0.1 < m < 20.0):
            return None
        r = (h1 - h2) / (q2 ** m)
        if r <= 0.0:
            return None
        return h1, r, m

    m = _solve_curve_exponent(q1, h1, q2, h2, q3, h3)
    if m is None:
        return None
    denom = q2 ** m - q1 ** m
    if abs(denom) < 1.0e-12:
        return None
    r = (h1 - h2) / denom
    h0 = h1 + r * q1 ** m
    if r <= 0.0 or h0 <= 0.0:
        return None
    return h0, r, m


def _solve_curve_exponent(q1, h1, q2, h2, q3, h3):
    """Find m in (0.1, 20) satisfying the three point pump relation."""
    def residual(m):
        d2 = q2 ** m - q1 ** m
        d3 = q3 ** m - q1 ** m
        if abs(d2) < 1.0e-14 or abs(d3) < 1.0e-14:
            return None
        r2 = (h1 - h2) / d2
        r3 = (h1 - h3) / d3
        return r2 - r3

    lo, hi = 0.1, 20.0
    flo = residual(lo)
    fhi = residual(hi)
    if flo is None or fhi is None or flo * fhi > 0.0:
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        fm = residual(mid)
        if fm is None:
            return None
        if abs(fm) < 1.0e-10:
            return mid
        if flo * fm <= 0.0:
            hi = mid
            fhi = fm
        else:
            lo = mid
            flo = fm
    return 0.5 * (lo + hi)


def power_curve_head(shape, q):
    """Head gain and d(gain)/dQ for a fitted power curve."""
    h0, r, m = shape
    aq = max(abs(q), Q_MIN)
    gain = h0 - r * aq ** m
    slope = -m * r * aq ** (m - 1.0)
    return gain, slope


def piecewise_curve_head(points, q):
    """Head gain from a multi-point curve by linear interpolation."""
    pts = points
    if not pts:
        return 0.0, 0.0
    if q <= pts[0][0]:
        x1, y1 = pts[0]
        x2, y2 = pts[1] if len(pts) > 1 else pts[0]
        slope = (y2 - y1) / (x2 - x1) if x2 != x1 else -1.0e-6
        return y1 + slope * (q - x1), slope
    if q >= pts[-1][0]:
        x1, y1 = pts[-2] if len(pts) > 1 else pts[-1]
        x2, y2 = pts[-1]
        slope = (y2 - y1) / (x2 - x1) if x2 != x1 else -1.0e-6
        slope = min(slope, -1.0e-6)
        return y2 + slope * (q - x2), slope
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        if x1 <= q <= x2:
            slope = (y2 - y1) / (x2 - x1) if x2 != x1 else -1.0e-6
            return y1 + slope * (q - x1), slope
    return 0.0, 0.0


def pump_headloss(link, q, speed=1.0):
    """Head loss (negative gain) and derivative for a pump.

    ``speed`` is the relative speed setting; the affinity laws scale the
    curve as ``h(Q) -> s^2 h(Q/s)``.
    """
    if link.curve is None or not link.curve.points:
        # No curve: a constant power pump is not representable, so behave
        # as a very steep fixed-head source.
        return -C.BIG * 0.0, 1.0e-6
    s = max(speed, 1.0e-6)
    qs = q / s
    if link.curve.type == C.EN_CUSTOM or len(link.curve.points) > 3:
        gain, slope = piecewise_curve_head(link.curve.points, qs)
        gain *= s * s
        slope *= s
    else:
        shape = fit_power_curve(link.curve.points)
        if shape is None:
            gain, slope = piecewise_curve_head(link.curve.points, qs)
            gain *= s * s
            slope *= s
        else:
            gain, slope = power_curve_head(shape, qs)
            gain *= s * s
            slope *= s
    return -gain, -slope


def valve_headloss(link, q, setting):
    """Headloss and derivative for a throttling control valve."""
    if link.type == C.EN_TCV:
        if link.diameter <= 0.0:
            return C.BIG * q, C.BIG
        area = math.pi * link.diameter * link.diameter / 4.0
        k = setting / (2.0 * GRAVITY * area * area)
        aq = max(abs(q), Q_MIN)
        return k * q * aq, 2.0 * k * aq
    if link.type == C.EN_GPV:
        if link.curve is None or not link.curve.points:
            return 0.0, 1.0e-6
        pts = link.curve.points
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            aq = abs(q)
            if x1 <= aq <= x2:
                slope = (y2 - y1) / (x2 - x1) if x2 != x1 else 0.0
                h = y1 + slope * (aq - x1)
                if q < 0.0:
                    return -h, -slope
                return h, slope
        return 0.0, 1.0e-6
    # PRV / PSV / PBV / FCV are handled by status equations in the solver.
    h, d = minor_loss(link.diameter, link.minor_loss, q)
    return h, d
