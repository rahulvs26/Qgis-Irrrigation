# -*- coding: utf-8 -*-
"""Create and persist a hydraulic modelling project on disk.

A project is a directory holding the network layers (as GeoPackage,
Shapefile or GeoJSON), a small ``project.json`` with the analysis settings,
and a QGIS project file.  This module needs a QGIS Python environment.
"""

import json
import os

from qgis.core import (QgsField, QgsProject, QgsVectorFileWriter,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QVariant

NODE_FIELDS = (
    ("id", QVariant.String),
    ("type", QVariant.String),
    ("elevation", QVariant.Double),
    ("demand", QVariant.Double),
    ("pattern", QVariant.String),
    ("emitter", QVariant.Double),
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
)

FORMATS = {
    "gpkg": {"label": "GeoPackage (.gpkg)", "driver": "GPKG",
             "ext": ".gpkg"},
    "shp": {"label": "ESRI Shapefile (.shp)", "driver": "ESRI Shapefile",
            "ext": ".shp"},
    "geojson": {"label": "GeoJSON (.geojson)", "driver": "GeoJSON",
                "ext": ".geojson"},
}

DEFAULT_FORMAT = "gpkg"
SETTINGS_FILE = "project.json"


class ProjectError(Exception):
    """Raised when a project cannot be created."""


class HydraulicProject(object):
    """A hydraulic model stored in a directory."""

    def __init__(self, directory, name, data_format=DEFAULT_FORMAT,
                 crs="EPSG:32644", flow_units=None, headloss=None):
        self.directory = os.path.abspath(directory)
        self.name = name.strip()
        self.data_format = (data_format or DEFAULT_FORMAT).lower()
        self.crs = crs or "EPSG:32644"
        self.flow_units = flow_units
        self.headloss = headloss
        self.node_layer = None
        self.link_layer = None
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
    def create(self, add_to_qgis=True):
        """Create the directory, layers and settings; returns the layers."""
        try:
            os.makedirs(self.directory, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                "Cannot create the directory '%s': %s"
                % (self.directory, exc))

        node_memory = _empty_layer("nodes", "Point", NODE_FIELDS, self.crs)
        link_memory = _empty_layer("links", "LineString", LINK_FIELDS,
                                   self.crs)

        if self.data_format == "gpkg":
            path = self.data_path()
            _write_layer(node_memory, path, "GPKG", "nodes",
                         overwrite=True)
            _write_layer(link_memory, path, "GPKG", "links",
                         overwrite=False)
            node_layer = _load_layer(
                "%s|layername=nodes" % path, "nodes")
            link_layer = _load_layer(
                "%s|layername=links" % path, "links")
        else:
            node_path = self.data_path("nodes")
            link_path = self.data_path("links")
            driver = self.format_info["driver"]
            _write_layer(node_memory, node_path, driver, "nodes",
                         overwrite=True)
            _write_layer(link_memory, link_path, driver, "links",
                         overwrite=True)
            node_layer = _load_layer(node_path, "nodes")
            link_layer = _load_layer(link_path, "links")

        # An empty GeoJSON file carries no schema, so re-add the attributes
        # to the loaded layer; harmless when they are already there.
        _ensure_fields(node_layer, NODE_FIELDS)
        _ensure_fields(link_layer, LINK_FIELDS)

        if not node_layer.isValid() or not link_layer.isValid():
            raise ProjectError("The network layers could not be loaded.")
        self.node_layer = node_layer
        self.link_layer = link_layer
        if add_to_qgis:
            QgsProject.instance().addMapLayer(node_layer)
            QgsProject.instance().addMapLayer(link_layer)
        self.save_settings()
        return node_layer, link_layer

    # ------------------------------------------------------------------
    def settings(self):
        return {
            "name": self.name,
            "format": self.data_format,
            "crs": self.crs,
            "flow_units": self.flow_units,
            "headloss": self.headloss,
        }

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
                      data.get("flow_units"), data.get("headloss"))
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
