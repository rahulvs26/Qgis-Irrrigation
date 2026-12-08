# -*- coding: utf-8 -*-
"""Dialog for editing the patterns and curves stored with a project."""

from qgis.PyQt import QtWidgets

from .core.model import Curve, Pattern


class PatternCurveDialog(QtWidgets.QDialog):
    """Edit pattern factors and curve points.

    The dialog works on copies, so a rejected dialog changes nothing;
    :attr:`patterns` and :attr:`curves` hold the edited result.
    """

    def __init__(self, patterns=(), curves=(), parent=None):
        super(PatternCurveDialog, self).__init__(parent)
        self.setWindowTitle("Patterns and curves")
        self.resize(720, 460)

        self.patterns = [_copy_pattern(p) for p in patterns]
        self.curves = [_copy_curve(c) for c in curves]
        self._current_pattern = -1
        self._current_curve = -1

        self._build_ui()
        self._refresh_patterns()
        self._refresh_curves()

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_pattern_tab(), "Patterns")
        self.tabs.addTab(self._build_curve_tab(), "Curves")
        layout.addWidget(self.tabs)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_pattern_tab(self):
        page = QtWidgets.QWidget()
        hbox = QtWidgets.QHBoxLayout(page)

        left = QtWidgets.QVBoxLayout()
        self.patternList = QtWidgets.QListWidget()
        self.patternList.currentRowChanged.connect(self._pattern_changed)
        left.addWidget(self.patternList)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("New", self._new_pattern),
                            ("Rename", self._rename_pattern),
                            ("Delete", self._delete_pattern)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        left.addLayout(buttons)
        hbox.addLayout(left, 1)

        right = QtWidgets.QVBoxLayout()
        self.patternTable = QtWidgets.QTableWidget(0, 2)
        self.patternTable.setHorizontalHeaderLabels(["Period", "Factor"])
        self.patternTable.horizontalHeader().setStretchLastSection(True)
        right.addWidget(self.patternTable)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("Add period", self._add_factor),
                            ("Remove period", self._remove_factor)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        right.addLayout(buttons)
        hbox.addLayout(right, 2)
        return page

    def _build_curve_tab(self):
        page = QtWidgets.QWidget()
        hbox = QtWidgets.QHBoxLayout(page)

        left = QtWidgets.QVBoxLayout()
        self.curveList = QtWidgets.QListWidget()
        self.curveList.currentRowChanged.connect(self._curve_changed)
        left.addWidget(self.curveList)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("New", self._new_curve),
                            ("Rename", self._rename_curve),
                            ("Delete", self._delete_curve)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        left.addLayout(buttons)
        hbox.addLayout(left, 1)

        right = QtWidgets.QVBoxLayout()
        self.curveTable = QtWidgets.QTableWidget(0, 2)
        self.curveTable.setHorizontalHeaderLabels(["X", "Y"])
        self.curveTable.horizontalHeader().setStretchLastSection(True)
        right.addWidget(self.curveTable)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("Add point", self._add_point),
                            ("Remove point", self._remove_point)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        right.addLayout(buttons)
        hbox.addLayout(right, 2)
        return page

    # ------------------------------------------------------------------
    # pattern handling
    # ------------------------------------------------------------------
    def _refresh_patterns(self, select=0):
        self.patternList.blockSignals(True)
        self.patternList.clear()
        for pattern in self.patterns:
            self.patternList.addItem(pattern.id)
        self.patternList.blockSignals(False)
        if self.patterns:
            self.patternList.setCurrentRow(
                max(0, min(select, len(self.patterns) - 1)))
        else:
            self._current_pattern = -1
            self.patternTable.setRowCount(0)

    def _pattern_changed(self, row):
        self._store_pattern_table(self._current_pattern)
        self._current_pattern = row
        self._load_pattern_table(row)

    def _load_pattern_table(self, row):
        self.patternTable.setRowCount(0)
        if row < 0 or row >= len(self.patterns):
            return
        factors = self.patterns[row].factors
        self.patternTable.setRowCount(len(factors))
        for i, value in enumerate(factors):
            self.patternTable.setItem(
                i, 0, QtWidgets.QTableWidgetItem(str(i + 1)))
            self.patternTable.setItem(
                i, 1, QtWidgets.QTableWidgetItem("%g" % value))

    def _store_pattern_table(self, row):
        if row < 0 or row >= len(self.patterns):
            return
        factors = []
        for i in range(self.patternTable.rowCount()):
            item = self.patternTable.item(i, 1)
            try:
                factors.append(float(item.text()) if item else 1.0)
            except ValueError:
                factors.append(1.0)
        self.patterns[row].factors = factors

    def _new_pattern(self):
        self._store_pattern_table(self._current_pattern)
        name = _unique_id("PAT", [p.id for p in self.patterns])
        pattern = Pattern(name)
        pattern.factors = [1.0]
        self.patterns.append(pattern)
        self._refresh_patterns(len(self.patterns) - 1)

    def _rename_pattern(self):
        row = self._current_pattern
        if row < 0:
            return
        current = self.patterns[row].id
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Rename pattern", "Pattern ID:", text=current)
        if not ok or not name.strip():
            return
        self.patterns[row].id = name.strip()
        self._refresh_patterns(row)

    def _delete_pattern(self):
        row = self._current_pattern
        if row < 0:
            return
        del self.patterns[row]
        self._current_pattern = -1
        self._refresh_patterns(min(row, len(self.patterns) - 1))

    def _add_factor(self):
        row = self._current_pattern
        if row < 0:
            return
        self._store_pattern_table(row)
        self.patterns[row].factors.append(1.0)
        self._load_pattern_table(row)

    def _remove_factor(self):
        row = self._current_pattern
        if row < 0:
            return
        selected = self.patternTable.currentRow()
        self._store_pattern_table(row)
        factors = self.patterns[row].factors
        if 0 <= selected < len(factors):
            del factors[selected]
        elif factors:
            factors.pop()
        self._load_pattern_table(row)

    # ------------------------------------------------------------------
    # curve handling
    # ------------------------------------------------------------------
    def _refresh_curves(self, select=0):
        self.curveList.blockSignals(True)
        self.curveList.clear()
        for curve in self.curves:
            self.curveList.addItem(curve.id)
        self.curveList.blockSignals(False)
        if self.curves:
            self.curveList.setCurrentRow(
                max(0, min(select, len(self.curves) - 1)))
        else:
            self._current_curve = -1
            self.curveTable.setRowCount(0)

    def _curve_changed(self, row):
        self._store_curve_table(self._current_curve)
        self._current_curve = row
        self._load_curve_table(row)

    def _load_curve_table(self, row):
        self.curveTable.setRowCount(0)
        if row < 0 or row >= len(self.curves):
            return
        points = self.curves[row].points
        self.curveTable.setRowCount(len(points))
        for i, (x, y) in enumerate(points):
            self.curveTable.setItem(
                i, 0, QtWidgets.QTableWidgetItem("%g" % x))
            self.curveTable.setItem(
                i, 1, QtWidgets.QTableWidgetItem("%g" % y))

    def _store_curve_table(self, row):
        if row < 0 or row >= len(self.curves):
            return
        points = []
        for i in range(self.curveTable.rowCount()):
            xi, yi = self.curveTable.item(i, 0), self.curveTable.item(i, 1)
            try:
                points.append((float(xi.text()) if xi else 0.0,
                               float(yi.text()) if yi else 0.0))
            except ValueError:
                continue
        self.curves[row].points = points

    def _new_curve(self):
        self._store_curve_table(self._current_curve)
        name = _unique_id("CUR", [c.id for c in self.curves])
        curve = Curve(name)
        curve.points = [(0.0, 0.0)]
        self.curves.append(curve)
        self._refresh_curves(len(self.curves) - 1)

    def _rename_curve(self):
        row = self._current_curve
        if row < 0:
            return
        current = self.curves[row].id
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Rename curve", "Curve ID:", text=current)
        if not ok or not name.strip():
            return
        self.curves[row].id = name.strip()
        self._refresh_curves(row)

    def _delete_curve(self):
        row = self._current_curve
        if row < 0:
            return
        del self.curves[row]
        self._current_curve = -1
        self._refresh_curves(min(row, len(self.curves) - 1))

    def _add_point(self):
        row = self._current_curve
        if row < 0:
            return
        self._store_curve_table(row)
        self.curves[row].points.append((0.0, 0.0))
        self._load_curve_table(row)

    def _remove_point(self):
        row = self._current_curve
        if row < 0:
            return
        selected = self.curveTable.currentRow()
        self._store_curve_table(row)
        points = self.curves[row].points
        if 0 <= selected < len(points):
            del points[selected]
        elif points:
            points.pop()
        self._load_curve_table(row)

    # ------------------------------------------------------------------
    def accept(self):
        self._store_pattern_table(self._current_pattern)
        self._store_curve_table(self._current_curve)
        super(PatternCurveDialog, self).accept()


# ----------------------------------------------------------------------
def _copy_pattern(pattern):
    copy = Pattern(pattern.id)
    copy.factors = [float(v) for v in pattern.factors]
    return copy


def _copy_curve(curve):
    copy = Curve(curve.id, ctype=curve.type)
    copy.points = [(float(x), float(y)) for x, y in curve.points]
    return copy


def _unique_id(prefix, existing):
    used = set(existing)
    number = 1
    while "%s%d" % (prefix, number) in used:
        number += 1
    return "%s%d" % (prefix, number)
