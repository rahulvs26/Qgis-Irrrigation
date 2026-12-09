# -*- coding: utf-8 -*-
"""Bridge between QGIS vector layers and the pure-Python EPANET engine.

Two directions are supported:

* ``ModelIO.from_layers(...)`` builds a :class:`core.Network` from a nodes
  point layer and a links line layer.
* ``ModelIO.write_results(...)`` copies computed results back onto those
  layers as real attribute fields, so they can be styled and labelled.

Field names are matched case-insensitively and tolerate common aliases, so
layers digitised by hand work as well as layers produced by ``to_layers``.
"""

import math

from qgis.core import (QgsField, QgsFeature, QgsGeometry, QgsPoint,
                       QgsPointXY, QgsProject, QgsVectorLayer,
                       QgsFeatureSink)
from qgis.PyQt.QtCore import QVariant

from .model import Network, Node, Link, Pattern, Curve, EpanetError
from .units import Units, link_setting_from_display
from . import constants as C

# Alias tables: canonical field -> accepted spellings.
NODE_ALIASES = {
    "id": ("id", "node_id", "nodeid", "name", "node", "label"),
    "elevation": ("elevation", "elev", "elev_ft", "elevation_ft", "z"),
    "demand": ("demand", "base_demand", "demand_gpm", "flow", "q"),
    "pattern": ("pattern", "pattern_id", "pat"),
    "type": ("type", "node_type", "kind"),
    "emitter": ("emitter", "emitter_coeff", "emitter_coefficient"),
    "init_level": ("init_level", "tank_level", "initial_level", "level"),
    "min_level": ("min_level", "tank_minlevel", "minlevel"),
    "max_level": ("max_level", "tank_maxlevel", "maxlevel"),
    "tank_diameter": ("tank_diameter", "diameter", "dia"),
    "min_volume": ("min_volume", "minvol", "tank_minvol"),
    "vol_curve": ("vol_curve", "volume_curve", "tank_volcurve", "volcurve"),
}

LINK_ALIASES = {
    "id": ("id", "link_id", "linkid", "name", "link", "label"),
    "from": ("from", "from_node", "start", "start_node", "us_node",
             "node1", "n1", "source"),
    "to": ("to", "to_node", "end", "end_node", "ds_node",
           "node2", "n2", "target"),
    "length": ("length", "len", "length_ft", "l"),
    "diameter": ("diameter", "diam", "dia", "diameter_in", "d"),
    "roughness": ("roughness", "c", "hw", "hazen", "coeff"),
    "minorloss": ("minorloss", "minor_loss", "k", "loss_coeff"),
    "type": ("type", "link_type", "kind"),
    "status": ("status", "init_status", "initial_status"),
    "setting": ("setting", "speed", "valve_setting"),
    "curve": ("curve", "curve_id", "head_curve"),
    "power": ("power", "pump_power", "kw", "horsepower"),
}

# Link fields worth storing in a scenario.
LINK_PROPERTIES = ("roughness", "diameter", "status", "setting")

NODE_TYPE_WORDS = {
    "junction": C.EN_JUNCTION,
    "j": C.EN_JUNCTION,
    "reservoir": C.EN_RESERVOIR,
    "res": C.EN_RESERVOIR,
    "tank": C.EN_TANK,
    "t": C.EN_TANK,
}

LINK_TYPE_WORDS = {
    "pipe": C.EN_PIPE,
    "p": C.EN_PIPE,
    "pump": C.EN_PUMP,
    "pu": C.EN_PUMP,
    "prv": C.EN_PRV,
    "psv": C.EN_PSV,
    "pbv": C.EN_PBV,
    "fcv": C.EN_FCV,
    "tcv": C.EN_TCV,
    "gpv": C.EN_GPV,
    "valve": C.EN_TCV,
}


def _norm(name):
    return str(name).strip().lower().replace(" ", "_")


def _field_map(layer, aliases):
    """Map canonical field names to actual layer field names."""
    available = {_norm(f.name()): f.name() for f in layer.fields()}
    mapping = {}
    for canon, names in aliases.items():
        for alias in names:
            key = _norm(alias)
            if key in available:
                mapping[canon] = available[key]
                break
    return mapping


def _raw(feature, field_name):
    if not field_name:
        return None
    value = feature[field_name]
    if hasattr(value, "value"):          # PyQt may hand back a QVariant
        if hasattr(value, "isNull") and value.isNull():
            return None
        unwrapped = value.value()
        if unwrapped is value:          # a NULL variant unwraps to itself
            return None
        value = unwrapped
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _as_float(value, default=None):
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _geometry(feature):
    """The feature geometry, or None when it is null or empty."""
    geom = feature.geometry()
    if geom is None or geom.isNull() or geom.isEmpty():
        return None
    return geom


def _units(net):
    return Units(net.options.flow_units)


def _to_internal(value, factor):
    """Convert a display-unit value into the engine's internal units."""
    if not factor:
        return value
    return value / factor


class ModelIO(object):
    """Reads and writes hydraulic models through QGIS layers."""

    def __init__(self, iface=None):
        self.iface = iface
        #: Snap distance (layer CRS units) used to attach link endpoints to
        #: nodes when the link layer has no FROM/TO values.  ``None`` picks
        #: a small fraction of the layer extent.
        self.snap_tolerance = None
        self._node_points = []

    # ------------------------------------------------------------------
    # layers -> network
    # ------------------------------------------------------------------
    def from_layers(self, node_layer, link_layer=None,
                    flow_units=C.EN_GPM, headloss=C.EN_HW,
                    duration=0, hyd_step=3600, snap_tolerance=None):
        """Build a Network from a point layer and an optional line layer.

        Attribute values are read in the same units EPANET uses for INP
        files, i.e. they follow the flow-unit system: with US flow units
        elevation and length are feet and diameter inches; with SI flow
        units they are metres and millimetres. Demands and flows are always
        in the selected flow unit.

        The link layer only needs an ID: when its FROM/TO values are missing
        (or point at unknown nodes) the endpoints are snapped to the nearest
        node, within ``snap_tolerance`` layer units.
        """
        self.snap_tolerance = snap_tolerance
        net = Network()
        net.options.flow_units = flow_units
        net.options.headloss = headloss
        net.times.duration = int(duration)
        net.times.hyd_step = max(int(hyd_step), 1)
        net.times.pattern_step = net.times.hyd_step
        net.times.report_step = net.times.hyd_step
        net.title = "Model built from QGIS layers"

        self._read_nodes(net, node_layer)
        if link_layer is not None:
            self._read_links(net, link_layer)
        if net.node_count == 0:
            raise EpanetError(200, "The node layer contains no usable features.")
        if net.link_count == 0:
            raise EpanetError(200, "The link layer contains no usable features.")
        return net

    def from_layer_set(self, layers, flow_units=C.EN_GPM, headloss=C.EN_HW,
                       duration=0, hyd_step=3600, snap_tolerance=None):
        """Build a Network from one layer per EPANET element type.

        ``layers`` maps a role (``junctions``, ``reservoirs``, ``tanks``,
        ``pipes``, ``pumps``, ``valves``) to a layer; missing roles are
        skipped.  Values follow the same unit convention as
        :meth:`from_layers`.
        """
        self.snap_tolerance = snap_tolerance
        net = Network()
        net.options.flow_units = flow_units
        net.options.headloss = headloss
        net.times.duration = int(duration)
        net.times.hyd_step = max(int(hyd_step), 1)
        net.times.pattern_step = net.times.hyd_step
        net.times.report_step = net.times.hyd_step
        net.title = "Model built from a project layer set"
        self._node_points = []

        for role, node_type in (("junctions", C.EN_JUNCTION),
                                ("reservoirs", C.EN_RESERVOIR),
                                ("tanks", C.EN_TANK)):
            layer = layers.get(role)
            if layer is not None and layer.isValid():
                self._read_nodes(net, layer, node_type=node_type)
        for role, link_type in (("pipes", C.EN_PIPE),
                                ("pumps", C.EN_PUMP),
                                ("valves", None)):
            layer = layers.get(role)
            if layer is not None and layer.isValid():
                self._read_links(net, layer, link_type=link_type)

        if net.node_count == 0:
            raise EpanetError(200, "The node layers contain no usable "
                                  "features.")
        if net.link_count == 0:
            raise EpanetError(200, "The link layers contain no usable "
                                  "features.")
        return net

    def _read_nodes(self, net, layer, node_type=None):
        fields = _field_map(layer, NODE_ALIASES)
        if "id" not in fields:
            raise EpanetError(200, "The node layer needs an ID field.")
        u = _units(net)
        seen = {}
        iterable = layer.getFeatures()
        for feat in iterable:
            nid = _raw(feat, fields.get("id"))
            if nid is None:
                continue
            nid = str(nid).strip()
            if nid in seen:
                raise EpanetError(200, "Duplicate node ID '%s'." % nid)
            word = _raw(feat, fields.get("type"))
            ntype = C.EN_JUNCTION if node_type is None else node_type
            if node_type is None and word is not None:
                ntype = NODE_TYPE_WORDS.get(str(word).strip().lower(),
                                            C.EN_JUNCTION)
            node = Node(nid, ntype)
            elev = _as_float(_raw(feat, fields.get("elevation")), 0.0)
            demand = _as_float(_raw(feat, fields.get("demand")), 0.0)
            pt = None
            geom = _geometry(feat)
            if geom is not None:
                pt = geom.asPoint()
            if pt is not None and elev is None:
                elev = pt.y()
            node.elev = _to_internal(elev if elev is not None else 0.0,
                                    u.elev)
            node.base_demand = (_to_internal(demand, u.flow)
                                if ntype == C.EN_JUNCTION else 0.0)
            pat = _raw(feat, fields.get("pattern"))
            node.pattern = str(pat).strip() if pat else None
            emitter = _as_float(_raw(feat, fields.get("emitter")), 0.0)
            node.emitter = emitter if ntype == C.EN_JUNCTION else 0.0
            if pt is not None:
                node.x, node.y = pt.x(), pt.y()
                self._node_points.append((node.id, node.x, node.y))
            if ntype == C.EN_TANK:
                node.tank_level = _to_internal(
                    _as_float(_raw(feat, fields.get("init_level")), 10.0),
                    u.elev)
                node.tank_minlevel = _to_internal(
                    _as_float(_raw(feat, fields.get("min_level")), 0.0),
                    u.elev)
                node.tank_maxlevel = _to_internal(
                    _as_float(_raw(feat, fields.get("max_level")), 20.0),
                    u.elev)
                diameter = _to_internal(
                    _as_float(_raw(feat, fields.get("tank_diameter")),
                              30.0), u.diam)
                node.tank_diam = diameter
                node.tank_area = math.pi * diameter * diameter / 4.0
                node.tank_minvol = _to_internal(
                    _as_float(_raw(feat, fields.get("min_volume")), 0.0),
                    u.volume)
                vol_curve = _raw(feat, fields.get("vol_curve"))
                node.tank_volcurve = str(vol_curve).strip() if vol_curve \
                    else None
            net.add_node(node)
            seen[nid] = node

    def _read_links(self, net, layer, link_type=None):
        fields = _field_map(layer, LINK_ALIASES)
        if "id" not in fields:
            raise EpanetError(200, "The link layer needs an ID field.")
        u = _units(net)
        tolerance = self._snap_tolerance(layer)
        seen = set()
        for feat in layer.getFeatures():
            lid = _raw(feat, fields.get("id"))
            if lid is None:
                continue
            lid = str(lid).strip()
            if lid in seen:
                raise EpanetError(200, "Duplicate link ID '%s'." % lid)
            a = _raw(feat, fields.get("from"))
            b = _raw(feat, fields.get("to"))
            a = str(a).strip() if a is not None else None
            b = str(b).strip() if b is not None else None
            geom = _geometry(feat)
            # Complete missing endpoints from the link geometry.
            if (a is None or b is None) and geom is not None:
                vertices = (geom.asMultiPolyline()[0] if geom.isMultipart()
                            else geom.asPolyline())
                if len(vertices) >= 2:
                    if a is None or net.get_node(a) is None:
                        a = self._nearest_node(vertices[0], tolerance)
                    if b is None or net.get_node(b) is None:
                        b = self._nearest_node(vertices[-1], tolerance)
            if a is None or b is None:
                raise EpanetError(
                    200, "Link '%s' cannot be attached to nodes; check its "
                         "geometry or the snap tolerance." % lid)
            n1, n2 = net.get_node(a), net.get_node(b)
            if n1 is None or n2 is None:
                raise EpanetError(
                    200, "Link '%s' references unknown node '%s'."
                    % (lid, a if n1 is None else b))
            word = _raw(feat, fields.get("type"))
            ltype = C.EN_PIPE if link_type is None else link_type
            if link_type is None and word is not None:
                ltype = LINK_TYPE_WORDS.get(str(word).strip().lower(),
                                            C.EN_PIPE)
            link = Link(lid, ltype, n1.index, n2.index)
            link.curve = _raw(feat, fields.get("curve"))
            geom = _geometry(feat)
            length = _as_float(_raw(feat, fields.get("length")), 0.0)
            if geom is not None and not length:
                length = geom.length()
            link.length = max(_to_internal(length or 0.0, u.length), 1.0)
            link.diameter = _to_internal(
                _as_float(_raw(feat, fields.get("diameter")), 12.0), u.diam)
            link.roughness = _as_float(_raw(feat, fields.get("roughness")), 130.0)
            link.minor_loss = _as_float(_raw(feat, fields.get("minorloss")), 0.0)
            status = _raw(feat, fields.get("status"))
            if status is not None:
                closed = str(status).strip().lower() in ("closed", "0", "c", "off")
                link.init_status = C.EN_CLOSED if closed else C.EN_OPEN
            setting = _as_float(_raw(feat, fields.get("setting")), 1.0)
            # PRV/PSV/PBV settings are pressure (psi or m), FCV settings a
            # flow; the engine stores feet of head and cfs.
            link.setting = link_setting_from_display(link, setting, u)
            link.power = _as_float(_raw(feat, fields.get("power")), 0.0)
            if ltype in (C.EN_PRV, C.EN_PSV, C.EN_TCV):
                link.diameter = link.diameter or 12.0
            if geom is not None:
                parts = geom.asMultiPolyline() if geom.isMultipart() \
                    else [geom.asPolyline()]
                if parts:
                    link.vertices = [QgsPointXY(p.x(), p.y())
                                     for p in parts[0]]
            net.add_link(link)
            seen.add(lid)

    def _snap_tolerance(self, layer):
        if self.snap_tolerance is not None:
            return float(self.snap_tolerance)
        extent = layer.extent()
        diagonal = math.hypot(extent.width(), extent.height())
        return max(diagonal * 1.0e-4, 1.0e-9)

    def _nearest_node(self, point, tolerance):
        """ID of the node nearest to ``point``, if within ``tolerance``."""
        best_id = None
        best_dist = None
        for node_id, x, y in self._node_points:
            dist = math.hypot(point.x() - x, point.y() - y)
            if best_dist is None or dist < best_dist:
                best_id, best_dist = node_id, dist
        if best_dist is not None and best_dist <= tolerance:
            return best_id
        return None

    # ------------------------------------------------------------------
    # network -> layers
    # ------------------------------------------------------------------
    def node_demands(self, node_layer, net=None):
        """``[(node id, demand, pattern)]`` in display units from a layer."""
        fields = _field_map(node_layer, NODE_ALIASES)
        id_field = fields.get("id")
        if not id_field:
            return []
        net = net or Network()
        u = _units(net)
        rows = []
        for feat in node_layer.getFeatures():
            nid = _raw(feat, id_field)
            if nid is None:
                continue
            demand = _as_float(_raw(feat, fields.get("demand")), 0.0)
            pattern = _raw(feat, fields.get("pattern"))
            rows.append((str(nid).strip(), demand,
                         str(pattern).strip() if pattern else ""))
        return rows

    def write_demands(self, node_layer, values):
        """Write ``{node id: (demand, pattern)}`` into a node layer."""
        fields = _field_map(node_layer, NODE_ALIASES)
        id_field = fields.get("id")
        demand_field = fields.get("demand")
        pattern_field = fields.get("pattern")
        if not id_field or not demand_field:
            return False
        ids = {}
        for feat in node_layer.getFeatures():
            key = _raw(feat, id_field)
            if key is not None:
                ids[str(key).strip()] = feat.id()
        updates = {}
        for node_id, (demand, pattern) in values.items():
            fid = ids.get(str(node_id))
            if fid is None:
                continue
            change = {node_layer.fields().indexFromName(demand_field): demand}
            if pattern_field:
                change[node_layer.fields().indexFromName(pattern_field)] = \
                    pattern
            updates[fid] = change
        if not updates:
            return False
        ok = node_layer.dataProvider().changeAttributeValues(updates)
        if ok:
            node_layer.triggerRepaint()
        return bool(ok)

    def link_properties(self, link_layer):
        """``{link id: {property: value}}`` for the storable link fields."""
        fields = _field_map(link_layer, LINK_ALIASES)
        id_field = fields.get("id")
        if not id_field:
            return {}
        wanted = [(name, fields[name]) for name in LINK_PROPERTIES
                  if name in fields]
        result = {}
        for feat in link_layer.getFeatures():
            lid = _raw(feat, id_field)
            if lid is None:
                continue
            result[str(lid).strip()] = {
                name: _raw(feat, field_name) for name, field_name in wanted}
        return result

    def write_link_properties(self, link_layer, data):
        """Write back values produced by :meth:`link_properties`."""
        fields = _field_map(link_layer, LINK_ALIASES)
        id_field = fields.get("id")
        if not id_field:
            return False
        ids = {}
        for feat in link_layer.getFeatures():
            key = _raw(feat, id_field)
            if key is not None:
                ids[str(key).strip()] = feat.id()
        updates = {}
        for lid, values in data.items():
            fid = ids.get(str(lid))
            if fid is None:
                continue
            change = {}
            for name, value in values.items():
                field_name = fields.get(name)
                if field_name is None or value is None:
                    continue
                change[link_layer.fields().indexFromName(field_name)] = value
            if change:
                updates[fid] = change
        if not updates:
            return False
        ok = link_layer.dataProvider().changeAttributeValues(updates)
        if ok:
            link_layer.triggerRepaint()
        return bool(ok)

    def write_results(self, net, node_layer, link_layer=None):
        """Add result fields to the layers and fill them in."""
        ok = True
        if node_layer is not None:
            ok = self.write_node_results(net, node_layer) and ok
        if link_layer is not None:
            ok = self.write_link_results(net, link_layer) and ok
        return ok

    def write_results_set(self, net, layers, node_roles, link_roles):
        """Write results into every layer of a project layer set."""
        ok = True
        for role in node_roles:
            layer = layers.get(role)
            if layer is not None:
                ok = self.write_node_results(net, layer) and ok
        for role in link_roles:
            layer = layers.get(role)
            if layer is not None:
                ok = self.write_link_results(net, layer) and ok
        return ok

    def write_node_results(self, net, layer):
        """Add the node result fields to one layer and fill them in."""
        u = _units(net)
        self._ensure_fields(
            layer,
            [("head", QVariant.Double, "Head"),
             ("pressure", QVariant.Double, "Pressure"),
             ("demand_res", QVariant.Double, "Demand"),
             ("hgl", QVariant.Double, "HGL")])
        id_field = _field_map(layer, NODE_ALIASES).get("id")
        values = {}
        for n in net.nodes:
            values[n.id] = {
                "head": n.head * u.head,
                "pressure": n.pressure_head * u.pressure,
                "demand_res": n.demand * u.flow,
                "hgl": n.head * u.head,
            }
        self._apply(layer, id_field, values)
        layer.updateFields()
        return True

    def write_link_results(self, net, layer):
        """Add the link result fields to one layer and fill them in."""
        u = _units(net)
        self._ensure_fields(
            layer,
            [("flow", QVariant.Double, "Flow"),
             ("velocity", QVariant.Double, "Velocity"),
             ("headloss_r", QVariant.Double, "Headloss"),
             ("gradient", QVariant.Double, "Gradient"),
             ("status_r", QVariant.Int, "Status")])
        id_field = _field_map(layer, LINK_ALIASES).get("id")
        values = {}
        for l in net.links:
            length = max(l.length, 1e-9)
            hl = abs(l.headloss)
            values[l.id] = {
                "flow": l.flow * u.flow,
                "velocity": self._velocity(l) * u.velocity,
                "headloss_r": hl * u.headloss,
                "gradient": (hl / length) if l.is_pipe else 0.0,
                "status_r": 1 if l.status == C.EN_OPEN else 0,
            }
        self._apply(layer, id_field, values)
        layer.updateFields()
        return True

    @staticmethod
    def _velocity(link):
        if link.diameter <= 0.0:
            return 0.0
        area = math.pi * link.diameter * link.diameter / 4.0
        return abs(link.flow) / area

    @staticmethod
    def _ensure_fields(layer, specs):
        existing = {_norm(f.name()) for f in layer.fields()}
        needed = [s for s in specs if _norm(s[0]) not in existing]
        if not needed:
            return
        layer.dataProvider().addAttributes(
            [QgsField(name, vtype) for name, vtype, _alias in needed])
        layer.updateFields()

    @staticmethod
    def _apply(layer, id_field, values):
        if not id_field:
            return
        layer.startEditing()
        idx = {_norm(f.name()): i for i, f in enumerate(layer.fields())}
        for feat in layer.getFeatures():
            key = feat[id_field]
            if key is None:
                continue
            row = values.get(str(key).strip())
            if not row:
                continue
            for name, value in row.items():
                pos = idx.get(_norm(name))
                if pos is None:
                    continue
                layer.changeAttributeValue(feat.id(), pos, value)
        layer.commitChanges()
