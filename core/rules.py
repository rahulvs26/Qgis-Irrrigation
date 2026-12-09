# -*- coding: utf-8 -*-
"""Rule-based controls (the EPANET ``[RULES]`` section).

A rule is stored as plain text so it round-trips through INP files
unchanged::

    RULE 1
    IF TANK 1 LEVEL BELOW 4
    AND SYSTEM CLOCKTIME >= 8:00
    THEN PUMP 9 STATUS IS OPEN
    ELSE PUMP 9 STATUS IS CLOSED
    PRIORITY 2

Values in rule text use display units (the same convention as the INP
file), so they are converted to internal units when evaluated.
"""

import re

from . import constants as C
from .model import EpanetError
from .units import Units

NODE_WORDS = {"NODE", "JUNCTION", "RESERVOIR", "TANK"}
LINK_WORDS = {"LINK", "PIPE", "PUMP", "VALVE"}
NODE_ATTRS = {"DEMAND", "HEAD", "PRESSURE", "LEVEL"}
LINK_ATTRS = {"FLOW", "STATUS", "SETTING"}
SYSTEM_ATTRS = {"TIME", "CLOCKTIME", "DAY"}

# Premises that EPANET 2.2 accepts but this engine cannot evaluate: they
# need tank fill/drain rates or pump power from the solver.
UNSUPPORTED_ATTRS = {
    "FILLTIME": "FILLTIME premises are not supported by this engine; "
                "use TANK <id> LEVEL instead",
    "DRAINTIME": "DRAINTIME premises are not supported by this engine; "
                 "use TANK <id> LEVEL instead",
    "POWER": "POWER premises are not supported by this engine; "
             "use PUMP <id> FLOW or SETTING instead",
}

RELATIONS = {
    "=": "=", "IS": "=", "<>": "<>", "NOT": "<>", "<": "<", "BELOW": "<",
    ">": ">", "ABOVE": ">", "<=": "<=", ">=": ">=",
}
STATUS_WORDS = {"OPEN": C.EN_OPEN, "CLOSED": C.EN_CLOSED, "ACTIVE": C.EN_ACTIVE}


class Rule(object):
    """One rule: an id and its text lines (without the RULE header)."""

    def __init__(self, rid="", lines=None):
        self.id = rid
        self.lines = list(lines or [])

    @property
    def text(self):
        return "\n".join(["RULE %s" % self.id] + self.lines)

    @classmethod
    def from_text(cls, text):
        rows = [l.strip() for l in text.splitlines() if l.strip()]
        if rows and rows[0].upper().startswith("RULE"):
            parts = rows[0].split(None, 1)
            rid = parts[1] if len(parts) > 1 else ""
            rows = rows[1:]
        else:
            rid = ""
        return cls(rid, rows)

    def __repr__(self):
        return "<Rule %s>" % self.id


def parse_rules_section(rows):
    """Turn ``[RULES]`` lines (``(lineno, text)`` pairs) into Rule objects."""
    rules = []
    cur = None
    for _ln, line in rows:
        s = line.split(";", 1)[0].strip()
        if not s:
            continue
        if s.upper().startswith("RULE"):
            parts = s.split(None, 1)
            cur = Rule(parts[1].strip() if len(parts) > 1 else "")
            rules.append(cur)
        elif cur is not None:
            cur.lines.append(s)
        else:
            raise EpanetError(221, "Misplaced rule clause: %s" % s)
    return rules


def _clock(value):
    """'8:30', '8 AM', '1:30 PM' or '3.5' (hours) -> seconds."""
    s = value.strip().upper()
    pm = s.endswith("PM")
    am = s.endswith("AM")
    if pm or am:
        s = s[:-2].strip()
    if ":" in s:
        bits = [float(b) for b in s.split(":")]
        while len(bits) < 3:
            bits.append(0.0)
        secs = bits[0] * 3600 + bits[1] * 60 + bits[2]
    else:
        secs = float(s) * 3600
    if pm and secs < 12 * 3600:
        secs += 12 * 3600
    if am and secs >= 12 * 3600:
        secs -= 12 * 3600
    return secs


class _Premise(object):
    def __init__(self, join, kind, obj, attr, rel, value):
        self.join = join          # "IF", "AND" or "OR"
        self.kind = kind          # "node", "link" or "system"
        self.obj = obj
        self.attr = attr
        self.rel = rel
        self.value = value        # raw text


class _Action(object):
    def __init__(self, link, attr, value):
        self.link = link
        self.attr = attr          # "STATUS" or "SETTING"
        self.value = value        # raw text


class CompiledRule(object):
    def __init__(self, rule):
        self.rule = rule
        self.priority = 0.0
        self.premises = []
        self.then_actions = []
        self.else_actions = []
        self._compile()

    def _err(self, msg):
        raise EpanetError(
            221, "Rule %s: %s" % (self.rule.id, msg))

    def _compile(self):
        part = None
        for line in self.rule.lines:
            tok = line.split()
            if not tok:
                continue
            word = tok[0].upper()
            if word in ("IF", "AND", "OR"):
                if part == "then" or part == "else":
                    if word == "AND" or word == "OR":
                        # an AND after THEN/ELSE adds another action
                        self._add_action(part, tok[1:])
                        continue
                    self._err("misplaced clause '%s'" % line)
                if word in ("AND", "OR") and part != "if":
                    self._err("'%s' before IF" % word)
                part = "if"
                self._add_premise(word, tok[1:])
            elif word == "THEN":
                if part != "if":
                    self._err("THEN without IF")
                part = "then"
                self._add_action("then", tok[1:])
            elif word == "ELSE":
                if part != "then":
                    self._err("ELSE without THEN")
                part = "else"
                self._add_action("else", tok[1:])
            elif word == "PRIORITY":
                try:
                    self.priority = float(tok[1])
                except (IndexError, ValueError):
                    self._err("bad PRIORITY")
            else:
                self._err("unknown clause '%s'" % line)
        if not self.premises:
            raise EpanetError(223, "Rule %s has no premises." % self.rule.id)
        if not self.then_actions:
            self._err("no THEN action")

    def _add_premise(self, join, tok):
        if len(tok) < 4:
            self._err("incomplete premise '%s'" % " ".join(tok))
        first = tok[0].upper()
        if first in UNSUPPORTED_ATTRS:
            self._err(UNSUPPORTED_ATTRS[first])
        if first == "SYSTEM":
            attr = tok[1].upper()
            if attr in UNSUPPORTED_ATTRS:
                self._err(UNSUPPORTED_ATTRS[attr])
            if attr not in SYSTEM_ATTRS:
                self._err("unknown system attribute '%s'" % tok[1])
            rel_i = 2
            obj = None
            kind = "system"
        elif first in NODE_WORDS or first in LINK_WORDS:
            if len(tok) < 5:
                self._err("incomplete premise '%s'" % " ".join(tok))
            obj = tok[1]
            attr = tok[2].upper()
            kind = "node" if first in NODE_WORDS else "link"
            if attr in UNSUPPORTED_ATTRS:
                self._err(UNSUPPORTED_ATTRS[attr])
            allowed = NODE_ATTRS if kind == "node" else LINK_ATTRS
            if attr not in allowed:
                self._err("unknown attribute '%s'" % tok[2])
            rel_i = 3
        else:
            self._err("unknown object '%s'" % tok[0])
        rel_word = tok[rel_i].upper()
        # "IS NOT", "IS BELOW", "IS ABOVE": drop the leading IS
        if rel_word == "IS" and len(tok) > rel_i + 2 and \
                tok[rel_i + 1].upper() in ("NOT", "BELOW", "ABOVE"):
            rel_i += 1
            rel_word = tok[rel_i].upper()
        rel = RELATIONS.get(rel_word)
        if rel is None:
            self._err("unknown relation '%s'" % tok[rel_i])
        value = " ".join(tok[rel_i + 1:])
        if not value:
            self._err("missing value")
        self.premises.append(_Premise(join, kind, obj, attr, rel, value))

    def _add_action(self, which, tok):
        if len(tok) < 4 or tok[0].upper() not in LINK_WORDS:
            self._err("bad action '%s'" % " ".join(tok))
        attr = tok[2].upper()
        if attr not in ("STATUS", "SETTING"):
            self._err("unknown action attribute '%s'" % tok[2])
        action = _Action(tok[1], attr, tok[-1])
        (self.then_actions if which == "then"
         else self.else_actions).append(action)


def compile_rules(rules):
    """Compile every rule; raises EpanetError on the first bad one."""
    return [CompiledRule(r) for r in rules]


def check_rules(net):
    """Return a list of ``(rule_id, message)`` problems for a network."""
    problems = []
    for rule in getattr(net, "rules", []):
        try:
            cr = CompiledRule(rule)
        except EpanetError as exc:
            problems.append((rule.id, str(exc)))
            continue
        for p in cr.premises:
            if p.kind == "node" and net.get_node(p.obj) is None:
                problems.append((rule.id, "unknown node '%s'" % p.obj))
            if p.kind == "link" and net.get_link(p.obj) is None:
                problems.append((rule.id, "unknown link '%s'" % p.obj))
        for a in cr.then_actions + cr.else_actions:
            if net.get_link(a.link) is None:
                problems.append((rule.id, "unknown link '%s'" % a.link))
    return problems


# ----------------------------------------------------------------------
# evaluation
# ----------------------------------------------------------------------
def _compare(left, rel, right):
    if rel == "=":
        return abs(left - right) < 1.0e-6 * max(1.0, abs(right))
    if rel == "<>":
        return abs(left - right) >= 1.0e-6 * max(1.0, abs(right))
    if rel == "<":
        return left < right
    if rel == ">":
        return left > right
    if rel == "<=":
        return left <= right
    return left >= right


class RuleEngine(object):
    """Evaluates compiled rules against a network at a given time."""

    def __init__(self, net):
        self.net = net
        self.units = Units(net.options.flow_units)
        self.compiled = compile_rules(getattr(net, "rules", []))

    def __bool__(self):
        return bool(self.compiled)

    # -- premise evaluation -------------------------------------------
    def _premise(self, p, t):
        net = self.net
        u = self.units
        if p.kind == "system":
            if p.attr == "TIME":
                left = float(t)
            elif p.attr == "CLOCKTIME":
                # EPANET's clock time is the simulation start clock plus
                # the elapsed time, wrapped at midnight.
                left = float((t + net.times.start_clocktime) % 86400)
            else:
                left = float(int(t // 86400) + 1)
            right = float(p.value) if p.attr == "DAY" else _clock(p.value)
            return _compare(left, p.rel, right)
        if p.kind == "node":
            node = net.get_node(p.obj)
            if node is None:
                return False
            if p.attr == "DEMAND":
                left = u.to_display_flow(node.demand)
            elif p.attr == "HEAD":
                left = u.to_display_head(node.head)
            elif p.attr == "PRESSURE":
                left = u.to_display_pressure(node.head - node.elev)
            else:
                if not node.is_tank:
                    return False
                left = u.to_display_head(node.tank_level)
            return _compare(left, p.rel, float(p.value))
        link = net.get_link(p.obj)
        if link is None:
            return False
        if p.attr == "FLOW":
            return _compare(u.to_display_flow(link.flow), p.rel,
                            float(p.value))
        if p.attr == "STATUS":
            word = p.value.strip().upper()
            if word not in STATUS_WORDS:
                return False
            closed = link.init_status == C.EN_CLOSED
            if word == "CLOSED":
                holds = closed
            elif word == "ACTIVE":
                # EPANET marks a regulating valve ACTIVE.  This engine
                # does not track that state, so an open valve counts as
                # active and a closed one or a non-valve does not.
                holds = link.is_valve and not closed
            else:                           # OPEN
                holds = not closed
            return holds if p.rel == "=" else not holds
        return _compare(link.setting, p.rel, float(p.value))

    def _holds(self, cr, t):
        result = None
        for p in cr.premises:
            value = self._premise(p, t)
            if result is None:
                result = value
            elif p.join == "AND":
                result = result and value
            else:
                result = result or value
        return bool(result)

    # -- actions ------------------------------------------------------
    def _apply(self, action):
        link = self.net.get_link(action.link)
        if link is None:
            return False
        if action.attr == "STATUS":
            word = action.value.upper()
            if word == "OPEN":
                new = C.EN_OPEN
            elif word == "CLOSED":
                new = C.EN_CLOSED
            else:
                return False
            if link.init_status != new:
                link.init_status = new
                return True
            return False
        try:
            value = float(action.value)
        except ValueError:
            return False
        if abs(link.setting - value) > 1.0e-12:
            link.setting = value
            return True
        return False

    def step(self, t):
        """Fire the rules for time ``t``; True when the network changed.

        When several rules act on the same link and property, the one
        with the highest PRIORITY wins (ties go to the earlier rule).
        """
        chosen = {}
        for order, cr in enumerate(self.compiled):
            actions = (cr.then_actions if self._holds(cr, t)
                       else cr.else_actions)
            for a in actions:
                key = (a.link, a.attr)
                best = chosen.get(key)
                if best is None or cr.priority > best[0]:
                    chosen[key] = (cr.priority, a)
        changed = False
        for _prio, a in chosen.values():
            if self._apply(a):
                changed = True
        return changed
