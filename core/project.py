# -*- coding: utf-8 -*-
"""Create and persist a hydraulic modelling project on disk.

A project is a directory holding the network layers (as GeoPackage,
Shapefile or GeoJSON), a small ``project.json`` with the analysis settings,
and a QGIS project file.  This module needs a QGIS Python environment.
"""

import json
import os
import shutil
import zipfile

from qgis.core import (QgsFeature, QgsField, QgsGeometry, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QVariant

from . import constants as C
from .model import Control, Curve, Pattern
from .rules import Rule
from .theming import apply_element_style
from .units import link_setting_to_display

NODE_FIELDS = (
    ("id", QVariant.String),
    ("type", QVariant.String),
    ("elevation", QVariant.Double),
    ("demand", QVariant.Double),
    ("pattern", QVariant.String),
    ("emitter", QVariant.Double),
    # tank attributes (NULL for junctions and reservoirs)
    ("init_level", QVariant.Double),
    ("min_level", QVariant.Double),
    ("max_level", QVariant.Double),
    ("diameter", QVariant.Double),
    ("min_volume", QVariant.Double),
    ("vol_curve", QVariant.String),
)

LINK_FIELDS = (
    ("id", QVariant.String),
    ("from_node", QVariant.String),
    ("to_node", QVariant.String),
    ("length", QVariant.Double),
    ("diameter", QVariant.Double),
    ("roughness", QVariant.Double),
    ("minorloss", QVariant.Double),
    ("type", QVariant.String),
    ("status", QVariant.String),
    ("setting", QVariant.Double),
    ("power", QVariant.Double),
)

FORMATS = {
    "gpkg": {"label": "GeoPackage (.gpkg)", "driver": "GPKG",
             "ext": ".gpkg"},
    "shp": {"label": "ESRI Shapefile (.shp)", "driver": "ESRI Shapefile",
            "ext": ".shp"},
    "geojson": {"label": "GeoJSON (.geojson)", "driver": "GeoJSON",
                "ext": ".geojson"},
}

# One layer per EPANET element type: the layout QGISRed uses, so that each
# element kind can be drawn, styled and edited on its own.
JUNCTION_FIELDS = (
    ("id", QVariant.String), ("elevation", QVariant.Double),
    ("demand", QVariant.Double), ("pattern", QVariant.String),
    ("emitter", QVariant.Double),
)
RESERVOIR_FIELDS = (
    ("id", QVariant.String), ("elevation", QVariant.Double),
    ("pattern", QVariant.String),
)
TANK_FIELDS = (
    ("id", QVariant.String), ("elevation", QVariant.Double),
    ("init_level", QVariant.Double), ("min_level", QVariant.Double),
    ("max_level", QVariant.Double), ("diameter", QVariant.Double),
    ("min_volume", QVariant.Double), ("vol_curve", QVariant.String),
    ("pattern", QVariant.String),
)
PIPE_FIELDS = (
    ("id", QVariant.String), ("from_node", QVariant.String),
    ("to_node", QVariant.String), ("length", QVariant.Double),
    ("diameter", QVariant.Double), ("roughness", QVariant.Double),
    ("minorloss", QVariant.Double), ("status", QVariant.String),
)
PUMP_FIELDS = (
    ("id", QVariant.String), ("from_node", QVariant.String),
    ("to_node", QVariant.String), ("curve", QVariant.String),
    ("power", QVariant.Double), ("speed", QVariant.Double),
    ("status", QVariant.String),
)
VALVE_FIELDS = (
    ("id", QVariant.String), ("from_node", QVariant.String),
    ("to_node", QVariant.String), ("type", QVariant.String),
    ("diameter", QVariant.Double), ("setting", QVariant.Double),
    ("minorloss", QVariant.Double), ("status", QVariant.String),
)

LAYER_SET = (
    ("junctions", "Point", JUNCTION_FIELDS),
    ("reservoirs", "Point", RESERVOIR_FIELDS),
    ("tanks", "Point", TANK_FIELDS),
    ("pipes", "LineString", PIPE_FIELDS),
    ("pumps", "LineString", PUMP_FIELDS),
    ("valves", "LineString", VALVE_FIELDS),
)

NODE_ROLES = ("junctions", "reservoirs", "tanks")
LINK_ROLES = ("pipes", "pumps", "valves")

LAYER_MODE_SET = "set"          # one layer per element type
LAYER_MODE_COMPACT = "compact"  # one nodes layer plus one links layer

DEFAULT_FORMAT = "gpkg"
SETTINGS_FILE = "project.json"

# Analysis options that are stored with a project.
COMPONENT_OPTIONS = (
    "trials", "accuracy", "tolerance", "emitter_expon", "demand_multiplier",
    "demand_model", "viscosity", "specific_gravity", "min_pressure",
    "req_pressure", "quality_type", "default_pattern",
)

# Recently opened projects live in the user's settings, not in a project.
RECENT_KEY = "recent_projects"
MAX_RECENT = 12
# Environment variable that redirects the settings file (used by the tests).
SETTINGS_ENV = "HYDRAULIC_MODELER_SETTINGS"


def settings_path():
    """Where the user's plugin state is stored."""
    override = os.environ.get(SETTINGS_ENV)
    if override:
        return override
    try:
        from qgis.core import QgsApplication
        base = QgsApplication.qgisSettingsDirPath()
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".qgis")
    return os.path.join(base, "hydraulic_modeler", "state.json")


def _read_state():
    try:
        with open(settings_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(state):
    path = settings_path()
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
    except OSError:
        return False
    return True


def recent_projects():
    """Directories of recently opened projects, most recent first."""
    entries = _read_state().get(RECENT_KEY, [])
    if isinstance(entries, str):
        entries = [entries]
    seen = []
    for directory in (entries or []):
        directory = str(directory)
        if not os.path.isdir(directory):
            continue
        if any(os.path.normcase(d) == os.path.normcase(directory)
               for d in seen):
            continue
        seen.append(directory)
    return seen


def remember_project(directory):
    """Put ``directory`` at the top of the recent projects list."""
    directory = os.path.abspath(directory)
    entries = [d for d in recent_projects()
               if os.path.normcase(d) != os.path.normcase(directory)]
    entries.insert(0, directory)
    entries = entries[:MAX_RECENT]
    state = _read_state()
    state[RECENT_KEY] = entries
    _write_state(state)
    return entries


def forget_project(directory):
    """Remove a directory from the recent projects list."""
    directory = os.path.abspath(directory)
    entries = [d for d in recent_projects()
               if os.path.normcase(d) != os.path.normcase(directory)]
    state = _read_state()
    state[RECENT_KEY] = entries
    _write_state(state)
    return entries


class ProjectError(Exception):
    """Raised when a project cannot be created."""


class HydraulicProject(object):
    """A hydraulic model stored in a directory."""

    def __init__(self, directory, name, data_format=DEFAULT_FORMAT,
                 crs="EPSG:32644", flow_units=None, headloss=None,
                 layer_mode=LAYER_MODE_COMPACT):
        self.directory = os.path.abspath(directory)
        self.name = name.strip()
        self.data_format = (data_format or DEFAULT_FORMAT).lower()
        self.crs = crs or "EPSG:32644"
        self.flow_units = flow_units
        self.headloss = headloss
        self.layer_mode = layer_mode or LAYER_MODE_COMPACT
        self.node_layer = None
        self.link_layer = None
        self.layers = {}
        # non-spatial model data, persisted in project.json
        self.patterns = []
        self.curves = []
        self.controls = []
        self.rules = []
        self.options = {}
        # named snapshots of the model parameters
        self.scenarios = {}
        if self.data_format not in FORMATS:
            raise ProjectError("Unknown data format '%s'." % data_format)
        if not self.name:
            raise ProjectError("The project needs a name.")
        for ch in '<>:"/\\|?*':
            if ch in self.name:
                raise ProjectError(
                    "The project name cannot contain '%s'." % ch)

    # ------------------------------------------------------------------
    @property
    def format_info(self):
        return FORMATS[self.data_format]

    def data_path(self, role=None):
        """Path of the data file for ``role`` ('nodes'/'links').

        GeoPackage keeps both layers in one file, so ``role`` only matters
        for Shapefile and GeoJSON.
        """
        ext = self.format_info["ext"]
        if self.data_format == "gpkg":
            return os.path.join(self.directory, self.name + ext)
        return os.path.join(self.directory,
                            "%s_%s%s" % (self.name, role, ext))

    def settings_path(self):
        return os.path.join(self.directory, SETTINGS_FILE)

    def qgis_project_path(self):
        return os.path.join(self.directory, self.name + ".qgz")

    # ------------------------------------------------------------------
    def layer_uri(self, role):
        """URI a QgsVectorLayer can be built from for ``role``."""
        path = self.data_path(role)
        if self.data_format == "gpkg":
            return "%s|layername=%s" % (path, role)
        return path

    def create(self, add_to_qgis=True):
        """Create the directory, layers and settings; returns the layers."""
        if self.layer_mode == LAYER_MODE_SET:
            return self.create_layer_set(add_to_qgis)
        try:
            os.makedirs(self.directory, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                "Cannot create the directory '%s': %s"
                % (self.directory, exc))

        node_memory = _empty_layer("nodes", "Point", NODE_FIELDS, self.crs)
        link_memory = _empty_layer("links", "LineString", LINK_FIELDS,
                                   self.crs)
        driver = self.format_info["driver"]
        if self.data_format == "gpkg":
            path = self.data_path()
            _write_layer(node_memory, path, driver, "nodes", overwrite=True)
            _write_layer(link_memory, path, driver, "links", overwrite=False)
        else:
            _write_layer(node_memory, self.data_path("nodes"), driver,
                         "nodes", overwrite=True)
            _write_layer(link_memory, self.data_path("links"), driver,
                         "links", overwrite=True)
        self.save_settings()
        return self.open(add_to_qgis)

    def open(self, add_to_qgis=True):
        """Load the layers of an existing project into QGIS."""
        if not os.path.isdir(self.directory):
            raise ProjectError(
                "The project directory does not exist: %s" % self.directory)
        if self.layer_mode == LAYER_MODE_SET:
            return self.open_layer_set(add_to_qgis)
        node_layer = _load_layer(self.layer_uri("nodes"), "nodes")
        link_layer = _load_layer(self.layer_uri("links"), "links")
        if not node_layer.isValid() or not link_layer.isValid():
            raise ProjectError(
                "The network layers could not be loaded from %s."
                % self.directory)
        # An empty GeoJSON file carries no schema, so re-add the attributes
        # to the loaded layer; harmless when they are already there.
        _ensure_fields(node_layer, NODE_FIELDS)
        _ensure_fields(link_layer, LINK_FIELDS)
        self.node_layer = node_layer
        self.link_layer = link_layer
        if add_to_qgis:
            QgsProject.instance().addMapLayer(node_layer)
            QgsProject.instance().addMapLayer(link_layer)
        return node_layer, link_layer

    # ------------------------------------------------------------------
    def model(self, duration=0, hyd_step=3600):
        """Build a Network from the layers plus the stored components."""
        from .qgis_io import ModelIO

        io = ModelIO()
        flow_units = (self.flow_units if self.flow_units is not None
                      else C.EN_GPM)
        headloss = (self.headloss if self.headloss is not None
                    else C.EN_HW)
        if self.layer_mode == LAYER_MODE_SET:
            if not self.layers:
                raise ProjectError("The project layers are not loaded.")
            net = io.from_layer_set(
                self.layers, flow_units=flow_units, headloss=headloss,
                duration=duration, hyd_step=hyd_step)
        else:
            if self.node_layer is None or self.link_layer is None:
                raise ProjectError("The project layers are not loaded.")
            net = io.from_layers(
                self.node_layer, self.link_layer,
                flow_units=flow_units, headloss=headloss,
                duration=duration, hyd_step=hyd_step)
        self.apply_components(net)
        return net

    def apply_components(self, net):
        """Copy the stored patterns, curves, controls and options into net."""
        for node in net.nodes:
            if node.pattern and net.get_pattern(node.pattern) is None:
                net.add_pattern(Pattern(node.pattern))
        for stored in self.patterns:
            pattern = net.get_pattern(stored.id)
            if pattern is None:
                pattern = net.add_pattern(Pattern(stored.id))
            pattern.factors = list(stored.factors)
        for stored in self.curves:
            curve = net.get_curve(stored.id)
            if curve is None:
                curve = net.add_curve(Curve(stored.id, ctype=stored.type))
            curve.type = stored.type
            curve.points = list(stored.points)
        # layer readers keep a pump's curve as its name; the solver needs
        # the Curve object
        for link in net.links:
            if isinstance(link.curve, str):
                curve = net.get_curve(link.curve)
                if curve is None:
                    raise ProjectError(
                        "Pump '%s' uses curve '%s', which is not defined."
                        % (link.id, link.curve))
                link.curve = curve
        # the same for a tank's volume curve
        for node in net.nodes:
            if node.is_tank and isinstance(node.tank_volcurve, str):
                curve = net.get_curve(node.tank_volcurve)
                if curve is None:
                    raise ProjectError(
                        "Tank '%s' uses volume curve '%s', which is not "
                        "defined." % (node.id, node.tank_volcurve))
                node.tank_volcurve = curve
        for control in self.controls:
            net.controls.append(control)
        net.rules = [Rule(r.id, r.lines) for r in self.rules]
        for key, value in self.options.items():
            if hasattr(net.options, key):
                setattr(net.options, key, value)
        return net

    def store_components(self, net):
        """Remember net's patterns, curves, controls and options."""
        self.patterns = list(net.patterns)
        self.curves = list(net.curves)
        self.controls = list(net.controls)
        self.rules = list(getattr(net, 'rules', []))
        self.options = {}
        for key in COMPONENT_OPTIONS:
            if hasattr(net.options, key):
                self.options[key] = getattr(net.options, key)
        return self

    # ------------------------------------------------------------------
    def import_inp(self, inp_path, add_to_qgis=True):
        """Replace the project layers with the contents of an INP file.

        Attribute values are written in the INP file's own units, and the
        project's flow units and headloss formula follow the file.
        Returns ``(node_count, link_count)``.
        """
        from .inp import read_inp
        from .units import Units

        net = read_inp(inp_path)
        units = Units(net.options.flow_units)
        self.flow_units = net.options.flow_units
        self.headloss = net.options.headloss
        self.store_components(net)
        if self.layer_mode == LAYER_MODE_SET:
            return self._import_into_layer_set(net, units, add_to_qgis)

        if self.node_layer is None or self.link_layer is None:
            self.open(add_to_qgis=False)
        node_layer, link_layer = self.node_layer, self.link_layer

        node_features = []
        for node in net.nodes:
            values = {
                "id": node.id,
                "type": _node_type_name(node),
                "elevation": node.elev * units.elev,
                "demand": node.base_demand * units.flow,
                "pattern": node.pattern or "",
                "emitter": node.emitter,
            }
            if node.is_tank:
                values.update(_tank_values(node, units))
            geometry = None
            if node.x or node.y:
                geometry = QgsGeometry.fromWkt(
                    "POINT(%r %r)" % (node.x, node.y))
            node_features.append(_make_feature(node_layer, values, geometry))

        link_features = []
        for link in net.links:
            start = net.nodes[link.n1]
            end = net.nodes[link.n2]
            values = {
                "id": link.id,
                "from_node": start.id,
                "to_node": end.id,
                "length": link.length * units.length,
                "diameter": link.diameter * units.diam,
                "roughness": link.roughness,
                "minorloss": link.minor_loss,
                "type": C.LINK_TYPE_NAMES.get(link.type, "Pipe"),
                "status": "Open" if link.init_status != C.EN_CLOSED
                else "Closed",
                "setting": _link_setting_value(link, units),
                "power": link.power,
            }
            geometry = None
            if (start.x or start.y) and (end.x or end.y):
                geometry = QgsGeometry.fromWkt(
                    "LINESTRING(%r %r, %r %r)"
                    % (start.x, start.y, end.x, end.y))
            link_features.append(_make_feature(link_layer, values, geometry))

        _replace_features(node_layer, node_features)
        _replace_features(link_layer, link_features)
        self.save_settings()
        if add_to_qgis:
            for layer in (node_layer, link_layer):
                if QgsProject.instance().mapLayer(layer.id()) is None:
                    QgsProject.instance().addMapLayer(layer)
        return len(node_features), len(link_features)

    def _import_into_layer_set(self, net, units, add_to_qgis=True):
        """Write a parsed network into the one-layer-per-type layers."""
        if not self.layers:
            self.open_layer_set(add_to_qgis=False)
        rows = {role: [] for role, _geometry, _fields in LAYER_SET}

        for node in net.nodes:
            geometry = None
            if node.x or node.y:
                geometry = QgsGeometry.fromWkt(
                    "POINT(%r %r)" % (node.x, node.y))
            if node.is_reservoir:
                role = "reservoirs"
                values = {
                    "id": node.id,
                    "elevation": node.elev * units.elev,
                    "pattern": node.pattern or "",
                }
            elif node.is_tank:
                role = "tanks"
                values = {
                    "id": node.id,
                    "elevation": node.elev * units.elev,
                    "pattern": node.pattern or "",
                }
                values.update(_tank_values(node, units))
            else:
                role = "junctions"
                values = {
                    "id": node.id,
                    "elevation": node.elev * units.elev,
                    "demand": node.base_demand * units.flow,
                    "pattern": node.pattern or "",
                    "emitter": node.emitter,
                }
            rows[role].append(
                _make_feature(self.layers[role], values, geometry))

        for link in net.links:
            start = net.nodes[link.n1]
            end = net.nodes[link.n2]
            geometry = None
            if (start.x or start.y) and (end.x or end.y):
                geometry = QgsGeometry.fromWkt(
                    "LINESTRING(%r %r, %r %r)"
                    % (start.x, start.y, end.x, end.y))
            common = {
                "id": link.id,
                "from_node": start.id,
                "to_node": end.id,
                "status": "Closed" if link.init_status == C.EN_CLOSED
                else "Open",
            }
            if link.is_pump:
                role = "pumps"
                curve_id = getattr(link.curve, "id", link.curve)
                values = dict(common, curve=curve_id or "",
                              power=link.power, speed=link.setting)
            elif link.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV, C.EN_FCV,
                               C.EN_TCV, C.EN_GPV):
                role = "valves"
                values = dict(common,
                              type=C.LINK_TYPE_NAMES[link.type],
                              diameter=link.diameter * units.diam,
                              setting=link_setting_to_display(link, units),
                              minorloss=link.minor_loss)
            else:
                role = "pipes"
                values = dict(common,
                              length=link.length * units.length,
                              diameter=link.diameter * units.diam,
                              roughness=link.roughness,
                              minorloss=link.minor_loss)
            rows[role].append(
                _make_feature(self.layers[role], values, geometry))

        counts = {}
        for role, features in rows.items():
            _replace_features(self.layers[role], features)
            counts[role] = len(features)
        self.save_settings()
        if add_to_qgis:
            for layer in self.layers.values():
                if QgsProject.instance().mapLayer(layer.id()) is None:
                    QgsProject.instance().addMapLayer(layer)
        nodes = sum(counts[r] for r in NODE_ROLES)
        links = sum(counts[r] for r in LINK_ROLES)
        return nodes, links

    def export_inp(self, path=None, duration=0, hyd_step=3600):
        """Write the project layers to an EPANET INP file."""
        from .inp import write_inp

        path = path or os.path.join(self.directory, self.name + ".inp")
        net = self.model(duration=duration, hyd_step=hyd_step)
        write_inp(net, path)
        return path

    def create_layer_set(self, add_to_qgis=True):
        """Create the project directory and one layer per element type."""
        try:
            os.makedirs(self.directory, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                "Cannot create the directory '%s': %s"
                % (self.directory, exc))
        driver = self.format_info["driver"]
        for index, (role, geometry, fields) in enumerate(LAYER_SET):
            memory = _empty_layer(role, geometry, fields, self.crs)
            if self.data_format == "gpkg":
                _write_layer(memory, self.data_path(), driver, role,
                             overwrite=(index == 0))
            else:
                _write_layer(memory, self.data_path(role), driver, role,
                             overwrite=True)
        self.save_settings()
        layers = self.open_layer_set(add_to_qgis)
        for role, layer in self.layers.items():
            apply_element_style(layer, role)
        return layers

    def open_layer_set(self, add_to_qgis=True):
        """Load one layer per element type; returns them in LAYER_SET order."""
        self.layers = {}
        loaded = []
        for role, _geometry, fields in LAYER_SET:
            layer = _load_layer(self.layer_uri(role), role)
            if not layer.isValid():
                raise ProjectError(
                    "The '%s' layer could not be loaded from %s."
                    % (role, self.directory))
            _ensure_fields(layer, fields)
            self.layers[role] = layer
            loaded.append(layer)
            if add_to_qgis:
                QgsProject.instance().addMapLayer(layer)
        return loaded

    def write_results(self, net):
        """Write the analysis results into the project layers."""
        from .qgis_io import ModelIO
        io = ModelIO()
        if self.layer_mode == LAYER_MODE_SET:
            return io.write_results_set(net, self.layers, NODE_ROLES,
                                        LINK_ROLES)
        return io.write_results(net, self.node_layer, self.link_layer)

    def backup(self, zip_path=None):
        """Write every project file into a ZIP; returns its path."""
        if zip_path is None:
            zip_path = os.path.join(
                os.path.dirname(self.directory),
                "%s_backup.zip" % self.name)
        folder = os.path.dirname(os.path.abspath(zip_path))
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for base, _dirs, files in os.walk(self.directory):
                for filename in files:
                    full = os.path.join(base, filename)
                    if os.path.normcase(full) == os.path.normcase(zip_path):
                        continue
                    zf.write(full, os.path.relpath(full, self.directory))
        return zip_path

    def clone(self, new_directory, new_name=None):
        """Copy the project data into another directory; returns it."""
        name = (new_name or self.name).strip()
        target = HydraulicProject(
            new_directory, name, self.data_format, self.crs,
            self.flow_units, self.headloss)
        same_dir = (os.path.normcase(target.directory)
                    == os.path.normcase(self.directory))
        if same_dir and target.name == self.name:
            raise ProjectError(
                "A clone needs a different directory or a different name.")
        try:
            os.makedirs(target.directory, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                "Cannot create the directory '%s': %s"
                % (target.directory, exc))
        done = set()
        for role in ("nodes", "links"):
            source = self.data_path(role)
            if source in done or not os.path.exists(source):
                continue
            done.add(source)
            _copy_dataset(source, target.data_path(role))
        target.save_settings()
        return target

    # ------------------------------------------------------------------
    def settings(self):
        data = {
            "name": self.name,
            "format": self.data_format,
            "crs": self.crs,
            "flow_units": self.flow_units,
            "headloss": self.headloss,
            "layer_mode": self.layer_mode,
        }
        data.update(self.component_data())
        if self.scenarios:
            data["scenarios"] = self.scenarios
        return data

    def component_data(self):
        """The non-spatial model data as plain JSON-ready values."""
        data = {}
        if self.patterns:
            data["patterns"] = [
                {"id": p.id, "factors": [float(v) for v in p.factors]}
                for p in self.patterns]
        if self.curves:
            data["curves"] = [
                {"id": cv.id, "type": int(cv.type),
                 "points": [[float(x), float(y)] for x, y in cv.points]}
                for cv in self.curves]
        if self.controls:
            data["controls"] = [_control_to_dict(c) for c in self.controls]
        if self.rules:
            data["rules"] = [{"id": r.id, "lines": list(r.lines)}
                              for r in self.rules]
        if self.options:
            data["options"] = dict(self.options)
        return data

    def load_component_data(self, data):
        """Replace the components with :meth:`component_data` output."""
        self.patterns = []
        for entry in data.get("patterns", []):
            pattern = Pattern(entry["id"])
            pattern.factors = [float(v) for v in entry.get("factors", [])]
            self.patterns.append(pattern)
        self.curves = []
        for entry in data.get("curves", []):
            curve = Curve(entry["id"],
                          ctype=entry.get("type", C.EN_POWER_FUNC))
            curve.points = [(float(x), float(y))
                            for x, y in entry.get("points", [])]
            self.curves.append(curve)
        self.controls = [_control_from_dict(entry)
                         for entry in data.get("controls", [])]
        self.rules = [Rule(e["id"], e.get("lines", []))
                      for e in data.get("rules", [])]
        self.options = dict(data.get("options", {}))
        return self

    # ------------------------------------------------------------------
    def capture_scenario(self, node_layer=None, link_layer=None):
        """Snapshot the current parameters as plain data."""
        from .qgis_io import ModelIO
        io = ModelIO()
        data = self.component_data()
        data["flow_headloss"] = [self.flow_units, self.headloss]
        if node_layer is not None:
            data["node_demands"] = {
                node_id: [demand, pattern]
                for node_id, demand, pattern
                in io.node_demands(node_layer)}
        if link_layer is not None:
            data["link_properties"] = io.link_properties(link_layer)
        return data

    def apply_scenario(self, data, node_layer=None, link_layer=None):
        """Restore a snapshot made by :meth:`capture_scenario`."""
        from .qgis_io import ModelIO
        io = ModelIO()
        self.load_component_data(data)
        units = data.get("flow_headloss")
        if units:
            self.flow_units, self.headloss = units[0], units[1]
        if node_layer is not None and data.get("node_demands"):
            io.write_demands(
                node_layer,
                {key: tuple(value)
                 for key, value in data["node_demands"].items()})
        if link_layer is not None and data.get("link_properties"):
            io.write_link_properties(link_layer, data["link_properties"])
        return self

    def save_settings(self):
        with open(self.settings_path(), "w", encoding="utf-8") as fh:
            json.dump(self.settings(), fh, indent=2)
        return self.settings_path()

    @classmethod
    def load(cls, directory):
        """Reopen the project stored in ``directory``."""
        path = os.path.join(directory, SETTINGS_FILE)
        if not os.path.exists(path):
            raise ProjectError(
                "No %s in '%s'; is this a project directory?"
                % (SETTINGS_FILE, directory))
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        project = cls(directory, data.get("name", "project"),
                      data.get("format", DEFAULT_FORMAT),
                      data.get("crs", "EPSG:32644"),
                      data.get("flow_units"), data.get("headloss"),
                      data.get("layer_mode", LAYER_MODE_COMPACT))
        project.load_component_data(data)
        project.scenarios = dict(data.get("scenarios", {}))
        return project

    def __repr__(self):
        return "<HydraulicProject %s (%s)>" % (self.name, self.data_format)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _empty_layer(name, geometry, fields, crs):
    layer = QgsVectorLayer("%s?crs=%s" % (geometry, crs), name, "memory")
    if not layer.isValid():
        raise ProjectError("Cannot create the '%s' layer." % name)
    provider = layer.dataProvider()
    provider.addAttributes([QgsField(fname, ftype)
                            for fname, ftype in fields])
    layer.updateFields()
    return layer


def _write_layer(layer, path, driver, layer_name, overwrite=True):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = driver
    options.fileEncoding = "UTF-8"
    options.layerName = layer_name
    if overwrite:
        options.actionOnExistingFile = \
            QgsVectorFileWriter.CreateOrOverwriteFile
    else:
        options.actionOnExistingFile = \
            QgsVectorFileWriter.CreateOrOverwriteLayer
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, path, QgsProject.instance().transformContext(), options)
    error, message = result[0], result[1]
    if error != QgsVectorFileWriter.NoError:
        raise ProjectError(
            "Cannot write '%s' (%s): %s" % (path, layer_name, message))
    return result[2] if len(result) > 2 else path


def _load_layer(path, name):
    layer = QgsVectorLayer(path, name, "ogr")
    return layer


def _node_type_name(node):
    if node.is_reservoir:
        return "reservoir"
    if node.is_tank:
        return "tank"
    return "junction"


def _tank_values(node, units):
    """Tank attributes in display units, shared by both import paths."""
    return {
        "init_level": node.tank_level * units.head,
        "min_level": node.tank_minlevel * units.head,
        "max_level": node.tank_maxlevel * units.head,
        "diameter": node.tank_diam * units.diam,
        "min_volume": node.tank_minvol * units.volume,
        "vol_curve": getattr(node.tank_volcurve, "id",
                             node.tank_volcurve) or "",
    }


def _link_setting_value(link, units):
    """The value for a layer's shared 'setting' field.

    Pumps store their speed there; valves store their pressure (psi or m)
    or flow setting, converted from the engine's internal units.
    """
    if link.is_pump:
        return (link.init_setting if link.init_setting is not None
                else link.setting)
    return link_setting_to_display(link, units)


def _control_to_dict(control):
    """Plain data for a Control, so it can be stored as JSON."""
    return {
        "link": getattr(control.link, "id", control.link),
        "node": getattr(control.node, "id", control.node),
        "setting": float(control.setting),
        "grade": float(control.grade),
        "type": int(control.ctype),
        "time": int(control.time),
    }


def _control_from_dict(data):
    control = Control()
    control.link = data.get("link")
    control.node = data.get("node")
    control.setting = float(data.get("setting", 0.0))
    control.grade = float(data.get("grade", 0.0))
    control.ctype = int(data.get("type", C.EN_LOWLEVEL))
    control.time = int(data.get("time", 0))
    return control


def _make_feature(layer, values, geometry=None):
    """Build a feature, matching ``values`` to fields by name."""
    feature = QgsFeature(layer.fields())
    fields = layer.fields()
    for name, value in values.items():
        index = fields.indexFromName(name)
        if index >= 0 and value is not None:
            feature.setAttribute(index, value)
    if geometry is not None:
        feature.setGeometry(geometry)
    return feature


def _replace_features(layer, features):
    """Delete every feature of ``layer`` and add ``features``."""
    layer.startEditing()
    try:
        ids = [f.id() for f in layer.getFeatures()]
        if ids:
            layer.deleteFeatures(ids)
        if features:
            layer.addFeatures(features)
    except Exception:
        layer.rollback()
        raise
    if not layer.commitChanges():
        errors = layer.commitErrors()
        raise ProjectError("Could not save the imported features: %s"
                           % "; ".join(errors))
    layer.updateExtents()


# Files that belong to a Shapefile dataset besides the .shp itself.
SHAPEFILE_SIDECARS = (".shp", ".dbf", ".shx", ".prj", ".cpg", ".qix",
                      ".sbn", ".sbx")


def _copy_dataset(source, destination):
    """Copy a data file, including any Shapefile sidecar files."""
    base_source, ext = os.path.splitext(source)
    if ext.lower() == ".shp":
        base_dest = os.path.splitext(destination)[0]
        for side in SHAPEFILE_SIDECARS:
            candidate = base_source + side
            if os.path.exists(candidate):
                shutil.copy2(candidate, base_dest + side)
    else:
        shutil.copy2(source, destination)


def _ensure_fields(layer, fields):
    """Add any missing attribute fields to an already loaded layer."""
    if not layer.isValid():
        return False
    missing = [(fname, ftype) for fname, ftype in fields
               if layer.fields().indexFromName(fname) < 0]
    if not missing:
        return True
    provider = layer.dataProvider()
    if not provider.addAttributes([QgsField(fname, ftype)
                                   for fname, ftype in missing]):
        return False
    layer.updateFields()
    return True
