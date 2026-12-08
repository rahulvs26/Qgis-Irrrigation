# -*- coding: utf-8 -*-
"""Consistency checks for a hydraulic model.

:func:`validate_network` inspects the model *before* it is solved and
:func:`validate_results` inspects the solution afterwards.  Both return a
list of :class:`Issue` objects, ordered so that errors come before warnings.
"""

from . import constants as C
from .units import Units

ERROR = "error"
WARNING = "warning"
INFO = "info"

# Below this pressure head (internal feet, about 3 m) a result is flagged as
# low pressure.  It is informational only.
LOW_PRESSURE_HEAD = 10.0

_LEVEL_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}


class Issue(object):
    """One finding, optionally attached to a network element."""

    __slots__ = ("level", "code", "message", "element")

    def __init__(self, level, code, message, element=None):
        self.level = level
        self.code = code
        self.message = message
        self.element = element

    def __str__(self):
        tag = " [%s]" % self.element if self.element else ""
        return "%s: %s%s" % (self.level.upper(), self.message, tag)

    def __repr__(self):
        return "<Issue %s %s>" % (self.level, self.code)


def _sorted(issues):
    return sorted(issues, key=lambda i: (_LEVEL_ORDER.get(i.level, 9),
                                        i.element or "", i.code))


def _count(issues, level):
    return len([i for i in issues if i.level == level])


def summary(issues):
    """Short human readable tally, e.g. ``"2 errors, 1 warning"``."""
    errors = _count(issues, ERROR)
    warnings = _count(issues, WARNING)
    parts = []
    if errors:
        parts.append("%d error%s" % (errors, "" if errors == 1 else "s"))
    if warnings:
        parts.append("%d warning%s" % (warnings, "" if warnings == 1 else "s"))
    return ", ".join(parts) if parts else "no problems found"


# ----------------------------------------------------------------------
# model checks
# ----------------------------------------------------------------------
def validate_network(net):
    """Check the network definition; returns a list of :class:`Issue`."""
    issues = []

    if not net.nodes:
        issues.append(Issue(ERROR, "no-nodes", "The network has no nodes."))
        return issues
    if not net.links:
        issues.append(Issue(ERROR, "no-links", "The network has no links."))

    fixed = [n for n in net.nodes if not n.is_junction]
    junctions = [n for n in net.nodes if n.is_junction]
    if not fixed:
        issues.append(Issue(
            ERROR, "no-fixed-head",
            "There is no reservoir or tank to fix the hydraulic grade."))
    if not junctions:
        issues.append(Issue(
            WARNING, "no-junctions",
            "There are no junctions, so there is nothing to solve for."))

    # --- links -------------------------------------------------------
    for link in net.links:
        if not (0 <= link.n1 < len(net.nodes)) or \
                not (0 <= link.n2 < len(net.nodes)):
            issues.append(Issue(
                ERROR, "bad-endpoint",
                "Link has an endpoint that is not in the network.",
                link.id))
            continue
        if link.n1 == link.n2:
            issues.append(Issue(
                ERROR, "self-loop", "Link joins a node to itself.", link.id))
        if link.is_pipe:
            if link.length <= 0.0:
                issues.append(Issue(
                    WARNING, "no-length",
                    "Pipe has zero length; headloss comes from minor loss "
                    "only.", link.id))
            if link.diameter <= 0.0:
                issues.append(Issue(
                    ERROR, "no-diameter", "Pipe has no diameter.", link.id))
            if link.roughness <= 0.0:
                issues.append(Issue(
                    WARNING, "no-roughness",
                    "Pipe roughness must be positive.", link.id))
        if link.is_pump and link.curve is None:
            issues.append(Issue(
                WARNING, "pump-no-curve",
                "Pump has no head curve; it cannot add head.", link.id))
        if link.is_valve and link.setting < 0.0:
            issues.append(Issue(
                WARNING, "valve-setting",
                "Valve has a negative setting.", link.id))

    # --- tanks -------------------------------------------------------
    for node in net.nodes:
        if not node.is_tank:
            continue
        if node.tank_minlevel > node.tank_maxlevel:
            issues.append(Issue(
                ERROR, "tank-levels",
                "Tank minimum level is above its maximum level.", node.id))
        elif not (node.tank_minlevel <= node.tank_level
                  <= node.tank_maxlevel):
            issues.append(Issue(
                WARNING, "tank-init-level",
                "Tank initial level %.2f is outside [%.2f, %.2f]."
                % (node.tank_level, node.tank_minlevel,
                   node.tank_maxlevel), node.id))
        has_curve = node.tank_volcurve is not None and \
            node.tank_volcurve.points
        if node.tank_area <= 0.0 and not has_curve:
            issues.append(Issue(
                ERROR, "tank-area", "Tank has no area and no volume curve.",
                node.id))

    # --- demands -----------------------------------------------------
    for node in junctions:
        if node.base_demand < 0.0:
            issues.append(Issue(
                WARNING, "negative-demand",
                "Junction has a negative demand (%.3f)." % node.base_demand,
                node.id))

    # --- rules -------------------------------------------------------
    if getattr(net, "rules", None):
        from .rules import check_rules
        for rule_id, message in check_rules(net):
            issues.append(Issue(ERROR, "rule", message, rule_id))

    # --- controls ----------------------------------------------------
    for ctrl in net.controls:
        if net.get_link(ctrl.link) is None:
            issues.append(Issue(
                ERROR, "control-link",
                "Control refers to a link that does not exist.",
                ctrl.link))
        if ctrl.ctype in (C.EN_LOWLEVEL, C.EN_HILEVEL) and \
                net.get_node(ctrl.node) is None:
            issues.append(Issue(
                ERROR, "control-node",
                "Control refers to a node that does not exist.", ctrl.node))

    # --- connectivity ------------------------------------------------
    issues.extend(_connectivity(net))

    return _sorted(issues)


def _connectivity(net):
    """Every node must be reachable from a reservoir or tank."""
    issues = []
    count = len(net.nodes)
    adjacency = [[] for _ in range(count)]
    for link in net.links:
        a, b = link.n1, link.n2
        if 0 <= a < count and 0 <= b < count:
            adjacency[a].append(b)
            adjacency[b].append(a)

    seen = [False] * count
    stack = []
    for node in net.nodes:
        if not node.is_junction and not seen[node.index]:
            stack.append(node.index)
            seen[node.index] = True
    while stack:
        i = stack.pop()
        for j in adjacency[i]:
            if not seen[j]:
                seen[j] = True
                stack.append(j)

    for node in net.nodes:
        if not seen[node.index]:
            issues.append(Issue(
                ERROR, "unconnected",
                "Node is not connected to any reservoir or tank.", node.id))
        elif not adjacency[node.index]:
            issues.append(Issue(
                WARNING, "isolated",
                "Node has no links attached.", node.id))
    return issues


# ----------------------------------------------------------------------
# result checks
# ----------------------------------------------------------------------
def validate_results(net):
    """Check a solved network; returns a list of :class:`Issue`."""
    issues = []
    if not net.has_results:
        issues.append(Issue(
            ERROR, "no-results", "The network has not been solved yet."))
        return issues

    units = Units(net.options.flow_units)
    pname = units.pressure_unit_name
    for node in net.nodes:
        if not node.is_junction:
            continue
        pressure = node.pressure_head
        shown = pressure * units.pressure
        if pressure < 0.0:
            issues.append(Issue(
                WARNING, "negative-pressure",
                "Junction has negative pressure (%.2f %s)."
                % (shown, pname), node.id))
        elif pressure < LOW_PRESSURE_HEAD:
            issues.append(Issue(
                INFO, "low-pressure",
                "Junction has a low pressure (%.2f %s)."
                % (shown, pname), node.id))

    for link in net.links:
        if link.status == C.EN_CLOSED and link.flow != 0.0:
            issues.append(Issue(
                WARNING, "closed-with-flow",
                "Closed link carries a non-zero flow.", link.id))

    for node in net.nodes:
        if node.is_tank and node.tank_level >= node.tank_maxlevel - 1e-9:
            issues.append(Issue(
                INFO, "tank-full", "Tank is full at the end of the run.",
                node.id))
        elif node.is_tank and node.tank_level <= node.tank_minlevel + 1e-9:
            issues.append(Issue(
                INFO, "tank-empty", "Tank is empty at the end of the run.",
                node.id))

    return _sorted(issues)
