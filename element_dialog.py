# -*- coding: utf-8 -*-
"""Attribute editor for a single network element, with a browser.

The browser lists the elements of the related layers that touch the current
one (a node's pipes, a pipe's nodes), and jumping to one loads it into the
same dialog, so a network can be checked without closing it.
"""

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt, QVariant

_ID_FIELDS = ("id", "node_id", "link_id", "name")


def _label_for(layer, feature):
    """A readable name for a feature: its id field when it has one."""
    fields = layer.fields()
    for name in _ID_FIELDS:
        index = fields.indexFromName(name)
        if index >= 0:
            value = feature.attribute(index)
            if value not in (None, ""):
                return str(value)
    return "#%s" % feature.id()


class ElementDialog(QtWidgets.QDialog):
    """Edit the attributes of one feature, browsing related elements."""

    def __init__(self, layer, feature_id, related_layers=(), parent=None,
                 tolerance=1.0e-6):
        super(ElementDialog, self).__init__(parent)
        self.setWindowTitle("Element properties")
        self.resize(680, 480)
        self.tolerance = tolerance
        self.related_layers = [l for l in related_layers
                               if l is not None and l.isValid()]
        self.layer = None
        self.fid = None
        self._editors = []

        self._build_ui()
        self.load(layer, feature_id)

    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.titleLabel = QtWidgets.QLabel("")
        font = self.titleLabel.font()
        font.setBold(True)
        self.titleLabel.setFont(font)
        layout.addWidget(self.titleLabel)

        body = QtWidgets.QHBoxLayout()

        self.formContainer = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.formContainer)
        self.form.setFieldGrowthPolicy(
            QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.formContainer)
        body.addWidget(scroll, 3)

        right = QtWidgets.QVBoxLayout()
        right.addWidget(QtWidgets.QLabel("Related elements"))
        self.relatedList = QtWidgets.QListWidget()
        self.relatedList.itemDoubleClicked.connect(self._jump)
        right.addWidget(self.relatedList, 1)
        right.addWidget(QtWidgets.QLabel("Geometry"))
        self.geometryLabel = QtWidgets.QLabel("")
        self.geometryLabel.setWordWrap(True)
        right.addWidget(self.geometryLabel)
        body.addLayout(right, 2)

        layout.addLayout(body)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(
            QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------
    def load(self, layer, feature_id):
        """Show ``layer``'s feature ``feature_id`` in the dialog."""
        if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
            return False
        feature = layer.getFeature(feature_id)
        if not feature.isValid():
            return False
        self.layer = layer
        self.fid = feature_id
        self.titleLabel.setText("%s  -  %s  (fid %s)"
                                % (layer.name(), _label_for(layer, feature),
                                   feature_id))

        while self.form.rowCount():
            self.form.removeRow(0)
        self._editors = []
        fields = layer.fields()
        for index, field in enumerate(fields):
            value = feature.attribute(index)
            editor = _editor_for(field, value)
            self.form.addRow(field.name(), editor)
            self._editors.append((index, field, editor))

        geom = feature.geometry()
        if geom is None or geom.isNull():
            self.geometryLabel.setText("(none)")
        else:
            text = geom.asWkt(precision=4)
            self.geometryLabel.setText(
                text if len(text) <= 300 else text[:297] + "...")
        self._refresh_related()
        return True

    # ------------------------------------------------------------------
    def _refresh_related(self):
        self.relatedList.clear()
        if self.layer is None or self.fid is None:
            return
        feature = self.layer.getFeature(self.fid)
        geom = feature.geometry()
        if geom is None or geom.isNull() or geom.isEmpty():
            return
        for layer in self.related_layers:
            if layer is self.layer:
                continue
            for other in layer.getFeatures():
                other_geom = other.geometry()
                if other_geom is None or other_geom.isNull() \
                        or other_geom.isEmpty():
                    continue
                if other_geom.intersects(geom) or \
                        other_geom.distance(geom) <= self.tolerance:
                    item = QtWidgets.QListWidgetItem(
                        "%s : %s" % (layer.name(),
                                     _label_for(layer, other)))
                    item.setData(Qt.UserRole,
                                 (layer.id(), other.id()))
                    self.relatedList.addItem(item)

    def _jump(self, item):
        data = item.data(Qt.UserRole)
        if not data:
            return
        layer_id, fid = data
        layer = QgsProject.instance().mapLayer(layer_id)
        if layer is not None:
            self.load(layer, fid)

    # ------------------------------------------------------------------
    def values(self):
        """Current editor values as ``{field index: value}``."""
        values = {}
        for index, field, editor in self._editors:
            values[index] = _editor_value(editor, field)
        return values

    def apply(self):
        """Write the editor values to the layer; returns True on success."""
        if self.layer is None or self.fid is None:
            return False
        changes = self.values()
        provider = self.layer.dataProvider()
        ok = provider.changeAttributeValues({self.fid: changes})
        if ok:
            self.layer.triggerRepaint()
        return bool(ok)

    def accept(self):
        self.apply()
        super(ElementDialog, self).accept()


# ----------------------------------------------------------------------
def _editor_for(field, value):
    if field.type() == QVariant.Int or field.type() == QVariant.LongLong:
        editor = QtWidgets.QSpinBox()
        editor.setRange(-2147483647, 2147483647)
        editor.setValue(int(value) if value is not None else 0)
    elif field.type() == QVariant.Double:
        editor = QtWidgets.QDoubleSpinBox()
        editor.setDecimals(6)
        editor.setRange(-1.0e12, 1.0e12)
        editor.setValue(float(value) if value is not None else 0.0)
    else:
        editor = QtWidgets.QLineEdit("" if value is None else str(value))
    return editor


def _editor_value(editor, field):
    if isinstance(editor, QtWidgets.QSpinBox):
        return editor.value()
    if isinstance(editor, QtWidgets.QDoubleSpinBox):
        return editor.value()
    text = editor.text()
    if field.type() in (QVariant.Int, QVariant.LongLong):
        try:
            return int(text)
        except ValueError:
            return 0
    if field.type() == QVariant.Double:
        try:
            return float(text)
        except ValueError:
            return 0.0
    return text
