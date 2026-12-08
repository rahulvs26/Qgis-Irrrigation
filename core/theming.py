# -*- coding: utf-8 -*-
"""Symbology helpers: colour a layer by one of its result fields.

These functions need a QGIS Python environment; they are only imported by
the dock widget, never by the engine itself.
"""

from qgis.core import (QgsGradientColorRamp, QgsGraduatedSymbolRenderer,
                       QgsLineSymbol, QgsMarkerSymbol,
                       QgsSingleSymbolRenderer, QgsStyle, QgsTextFormat,
                       QgsVectorLayerSimpleLabeling, QgsWkbTypes,
                       QgsPalLayerSettings)
from qgis.PyQt.QtGui import QColor

# Default look of each layer of a project layer set.
ELEMENT_STYLES = {
    "junctions": {"marker": "circle", "color": "#1f78b4", "size": "2.6"},
    "reservoirs": {"marker": "triangle", "color": "#33a02c", "size": "3.6"},
    "tanks": {"marker": "square", "color": "#ff7f00", "size": "3.6"},
    "pipes": {"color": "#555555", "width": "0.5"},
    "pumps": {"color": "#6a3d9a", "width": "0.9"},
    "valves": {"color": "#e31a1c", "width": "0.9"},
}

# Result field written by ModelIO.write_results, with a sensible default
# colour ramp for each.
NODE_RESULT_FIELDS = ("pressure", "head", "demand_res")
LINK_RESULT_FIELDS = ("velocity", "flow", "headloss_r")


def _default_ramp():
    return QgsGradientColorRamp(QColor("#2c7bb6"), QColor("#d7191c"))


def _ramp(name):
    try:
        ramp = QgsStyle.defaultStyle().colorRamp(name)
    except Exception:
        ramp = None
    return ramp if ramp is not None else _default_ramp()


def _symbol_for(layer):
    geometry = layer.geometryType()
    if geometry == QgsWkbTypes.LineGeometry:
        return QgsLineSymbol.createSimple({"width": "0.7"})
    if geometry == QgsWkbTypes.PolygonGeometry:
        return QgsMarkerSymbol.createSimple({})
    return QgsMarkerSymbol.createSimple({"size": "3"})


def _renderer(layer, field, classes, symbol, ramp):
    """Build a graduated renderer across QGIS API versions."""
    # Older, still supported API: a Mode enum.
    try:
        method = QgsGraduatedSymbolRenderer.Jenks
        renderer = QgsGraduatedSymbolRenderer.createRenderer(
            layer, field, classes, method, symbol, ramp)
        if renderer is not None:
            return renderer
    except Exception:
        pass
    # Newer API: a classification method object.
    try:
        from qgis.core import QgsClassificationJenks
        renderer = QgsGraduatedSymbolRenderer.createRenderer(
            layer, field, classes, QgsClassificationJenks(), symbol, ramp)
        if renderer is not None:
            return renderer
    except Exception:
        pass
    # Last resort: assemble the renderer by hand.
    renderer = QgsGraduatedSymbolRenderer(field, [])
    renderer.setSourceSymbol(symbol)
    renderer.setSourceColorRamp(ramp)
    try:
        renderer.updateClasses(layer, classes)
    except Exception:
        return None
    return renderer


def apply_graduated(layer, field, classes=5, ramp_name="Spectral"):
    """Colour ``layer`` by ``field``; returns ``(ok, message)``."""
    if layer is None:
        return False, "No layer selected."
    if not field:
        return False, "No field selected."
    if layer.fields().indexFromName(field) < 0:
        return False, ("Field '%s' not found in layer '%s'; run the "
                       "analysis and write the results first."
                       % (field, layer.name()))
    symbol = _symbol_for(layer)
    ramp = _ramp(ramp_name)
    renderer = _renderer(layer, field, int(classes), symbol, ramp)
    if renderer is None:
        return False, "Could not build a graduated renderer for '%s'." % field
    layer.setRenderer(renderer)
    layer.triggerRepaint()
    return True, ("Coloured '%s' by %s (%d classes, %s ramp)."
                  % (layer.name(), field, classes, ramp_name))


def theme_results(node_layer, link_layer=None, classes=5):
    """Colour node and link layers by their main result fields."""
    messages = []
    node_field = _first_existing(node_layer, NODE_RESULT_FIELDS)
    ok, message = apply_graduated(node_layer, node_field, classes,
                                  "Spectral")
    messages.append(message)
    if link_layer is not None:
        link_field = _first_existing(link_layer, LINK_RESULT_FIELDS)
        ok, message = apply_graduated(link_layer, link_field, classes,
                                      "Viridis")
        messages.append(message)
    return messages


def _first_existing(layer, candidates):
    if layer is None:
        return None
    for name in candidates:
        if layer.fields().indexFromName(name) >= 0:
            return name
    return None


def apply_element_style(layer, role, label_field="id"):
    """Give a project layer the style of its element type."""
    style = ELEMENT_STYLES.get(role)
    if layer is None or style is None:
        return False
    if "marker" in style:
        symbol = QgsMarkerSymbol.createSimple({
            "name": style["marker"],
            "color": style["color"],
            "size": style["size"],
            "outline_color": "#222222",
        })
    else:
        symbol = QgsLineSymbol.createSimple({
            "color": style["color"],
            "width": style["width"],
        })
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    if label_field and layer.fields().indexFromName(label_field) >= 0:
        try:
            settings = QgsPalLayerSettings()
            settings.fieldName = label_field
            text_format = QgsTextFormat()
            text_format.setSize(8)
            settings.setFormat(text_format)
            layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
            layer.setLabelsEnabled(True)
        except Exception:
            pass
    layer.triggerRepaint()
    return True
