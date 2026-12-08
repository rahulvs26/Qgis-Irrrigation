# -*- coding: utf-8 -*-
"""Hydraulic sector classification.

A sector is a connected sub-network, i.e. a group of nodes reachable from
each other through links that are not closed.  Each sector is classified by
whether it contains a supply source (reservoir, tank or injection point) and
whether any of its nodes has a demand:

====  ==================================================================
Type  Meaning
====  ==================================================================
A     has a source and at least one node with a demand: fully supplied
B     has a source but no demand: consistent, but no flow
C     has demand but no source: isolated, it cannot be supplied
D     has neither: isolated, but nothing needs supplying
====  ==================================================================
"""

from . import constants as C

SECTOR_DESCRIPTIONS = {
    "A": "supplied: source and demand",
    "B": "source without demand",
    "C": "isolated: demand but no source, it cannot be supplied",
    "D": "isolated: no source and no demand",
}


class Sector(object):
    """One connected sub-network and its classification."""

    __slots__ = ("kind", "node_ids", "link_ids", "has_source", "has_demand")

    def __init__(self, kind, node_ids, link_ids, has_source, has_demand):
        self.kind = kind
        self.node_ids = node_ids
        self.link_ids = link_ids
        self.has_source = has_source
        self.has_demand = has_demand

    def __len__(self):
        return len(self.node_ids)

    def __repr__(self):
        return "<Sector %s %d nodes>" % (self.kind, len(self.node_ids))


def is_open(link, net):
    """Whether ``link`` is open, using the results when available."""
    if net.has_results:
        return link.status != C.EN_CLOSED
    return link.init_status != C.EN_CLOSED


def classify_sectors(net):
    """Split ``net`` into sectors and classify them (A/B/C/D).

    Returns the sectors ordered with the problematic ones first (C, then
    A, B, D) and larger sectors before smaller ones.
    """
    count = len(net.nodes)
    parent = list(range(count))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    open_links = []
    for link in net.links:
        if not is_open(link, net):
            continue
        if not (0 <= link.n1 < count and 0 <= link.n2 < count):
            continue
        open_links.append(link)
        union(link.n1, link.n2)

    nodes_by_root = {}
    for node in net.nodes:
        nodes_by_root.setdefault(find(node.index), []).append(node)
    links_by_root = {}
    for link in open_links:
        links_by_root.setdefault(find(link.n1), []).append(link)

    sectors = []
    for root, nodes in nodes_by_root.items():
        has_source = any(not node.is_junction for node in nodes)
        has_demand = any(node.is_junction and node.base_demand > 0.0
                         for node in nodes)
        if has_source and has_demand:
            kind = "A"
        elif has_source:
            kind = "B"
        elif has_demand:
            kind = "C"
        else:
            kind = "D"
        links = links_by_root.get(root, [])
        sectors.append(Sector(
            kind, [n.id for n in nodes], [l.id for l in links],
            has_source, has_demand))

    order = {"C": 0, "A": 1, "B": 2, "D": 3}
    sectors.sort(key=lambda s: (order.get(s.kind, 9), -len(s)))
    return sectors


def sector_summary(sectors):
    """Short tally such as ``"1 x A, 2 x C"``."""
    counts = {}
    for sector in sectors:
        counts[sector.kind] = counts.get(sector.kind, 0) + 1
    return ", ".join("%d x %s" % (counts[kind], kind)
                     for kind in sorted(counts))
