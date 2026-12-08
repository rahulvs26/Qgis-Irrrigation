# -*- coding: utf-8 -*-
"""Dialog for editing nodal demands and their patterns."""

import csv
import os

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt


class PatternDelegate(QtWidgets.QStyledItemDelegate):
    """Cell editor that offers the known pattern ids as a combo box."""

    def __init__(self, choices, parent=None):
        super(PatternDelegate, self).__init__(parent)
        self.choices = list(choices)

    def createEditor(self, parent, option, index):
        editor = QtWidgets.QComboBox(parent)
        editor.addItem("")
        editor.addItems(self.choices)
        return editor

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data() or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText())


class DemandDialog(QtWidgets.QDialog):
    """Edit ``(node id, demand, pattern)`` rows.

    The rows are edited on a copy; :meth:`values` returns the result as
    ``{node id: (demand, pattern)}``.
    """

    def __init__(self, rows=(), pattern_ids=(), unit_name="", parent=None):
        super(DemandDialog, self).__init__(parent)
        self.setWindowTitle("Demand manager")
        self.resize(640, 460)
        self._rows = [(str(nid), float(demand), pattern or "")
                      for nid, demand, pattern in rows]
        self.unit_name = unit_name

        layout = QtWidgets.QVBoxLayout(self)
        header = QtWidgets.QLabel(
            "Base demand%s per junction and the pattern applied to it."
            % (" (%s)" % unit_name if unit_name else ""))
        layout.addWidget(header)

        self.table = QtWidgets.QTableWidget(len(self._rows), 3)
        self.table.setHorizontalHeaderLabels(["Node", "Demand", "Pattern"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        for row, (nid, demand, pattern) in enumerate(self._rows):
            node_item = QtWidgets.QTableWidgetItem(nid)
            node_item.setFlags(node_item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 0, node_item)
            self.table.setItem(row, 1,
                               QtWidgets.QTableWidgetItem("%g" % demand))
            self.table.setItem(row, 2,
                               QtWidgets.QTableWidgetItem(pattern))
        self.table.setItemDelegateForColumn(
            2, PatternDelegate(pattern_ids, self.table))
        layout.addWidget(self.table, 1)

        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("Import CSV...", self.import_csv),
                            ("Export CSV...", self.export_csv),
                            ("Set pattern for all", self.set_pattern_all)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        layout.addLayout(buttons)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    # ------------------------------------------------------------------
    def values(self):
        """``{node id: (demand, pattern)}`` from the table."""
        result = {}
        for row in range(self.table.rowCount()):
            node_item = self.table.item(row, 0)
            demand_item = self.table.item(row, 1)
            pattern_item = self.table.item(row, 2)
            if node_item is None:
                continue
            node_id = node_item.text()
            try:
                demand = float(demand_item.text()) if demand_item else 0.0
            except ValueError:
                demand = 0.0
            pattern = pattern_item.text().strip() if pattern_item else ""
            result[node_id] = (demand, pattern)
        return result

    # ------------------------------------------------------------------
    def import_csv(self, path=None):
        """Read ``IdJunction; BaseDemand; IdPattern`` rows into the table."""
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import demands", "",
                "CSV files (*.csv *.txt);;All files (*)")
        if not path:
            return False
        data = {}
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = _split(line)
                if len(parts) < 2:
                    continue
                try:
                    demand = float(parts[1])
                except ValueError:
                    continue        # header or malformed row
                data[parts[0]] = (demand,
                                 parts[2] if len(parts) > 2 else "")
        if not data:
            return False
        self._apply_values(data)
        return True

    def export_csv(self, path=None):
        """Write the table as ``IdJunction; BaseDemand; IdPattern`` rows."""
        if path is None:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export demands", "demands.csv",
                "CSV files (*.csv);;All files (*)")
        if not path:
            return False
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(["IdJunction", "BaseDemand", "IdPattern"])
            for node_id, (demand, pattern) in self.values().items():
                writer.writerow([node_id, "%g" % demand, pattern])
        return True

    # ------------------------------------------------------------------
    def set_pattern_all(self):
        pattern, ok = QtWidgets.QInputDialog.getText(
            self, "Set pattern", "Pattern for every junction:")
        if not ok:
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 2)
            if item is not None:
                item.setText(pattern.strip())

    def _apply_values(self, data):
        for row in range(self.table.rowCount()):
            node_item = self.table.item(row, 0)
            if node_item is None:
                continue
            node_id = node_item.text()
            if node_id not in data:
                continue
            demand, pattern = data[node_id]
            self.table.item(row, 1).setText("%g" % demand)
            self.table.item(row, 2).setText(pattern)


def _split(line):
    if ";" in line:
        parts = line.split(";")
    elif "\t" in line:
        parts = line.split("\t")
    else:
        parts = line.split(",")
    return [p.strip() for p in parts]
