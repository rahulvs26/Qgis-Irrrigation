# -*- coding: utf-8 -*-
"""Dialog for editing the simple controls stored with a project."""

from qgis.PyQt import QtWidgets

from .core import constants as C
from .core.inp import clock_to_seconds, seconds_to_clock
from .core.model import Control

_LEVEL_TYPES = (C.EN_LOWLEVEL, C.EN_HILEVEL)

_TYPE_ITEMS = (
    ("Level: node below", C.EN_LOWLEVEL),
    ("Level: node above", C.EN_HILEVEL),
    ("Time", C.EN_TIMER),
    ("Clock time", C.EN_TIMEOFDAY),
)


def _describe(control):
    """One-line summary of a control, as in an INP file."""
    if control.setting == C.EN_OPEN:
        action = "OPEN"
    elif control.setting == C.EN_CLOSED:
        action = "CLOSED"
    else:
        action = "%g" % control.setting
    link = control.link or "?"
    if control.ctype == C.EN_LOWLEVEL:
        return "%s %s if %s below %.2f" % (link, action, control.node,
                                          control.grade)
    if control.ctype == C.EN_HILEVEL:
        return "%s %s if %s above %.2f" % (link, action, control.node,
                                          control.grade)
    when = seconds_to_clock(control.time)
    if control.ctype == C.EN_TIMER:
        return "%s %s at %s" % (link, action, when)
    return "%s %s at clock %s" % (link, action, when)


class ControlDialog(QtWidgets.QDialog):
    """Edit simple controls.

    Works on copies: a rejected dialog changes nothing.  The result is in
    :attr:`controls`.
    """

    def __init__(self, controls=(), link_ids=(), node_ids=(), parent=None):
        super(ControlDialog, self).__init__(parent)
        self.setWindowTitle("Controls")
        self.resize(720, 420)
        self.controls = [_copy_control(c) for c in controls]
        self.link_ids = list(link_ids)
        self.node_ids = list(node_ids)
        self._current = -1

        self._build_ui()
        self._refresh_list()

    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        body = QtWidgets.QHBoxLayout()

        left = QtWidgets.QVBoxLayout()
        self.controlList = QtWidgets.QListWidget()
        self.controlList.currentRowChanged.connect(self._changed)
        left.addWidget(self.controlList)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot in (("New", self._add), ("Delete", self._delete)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        left.addLayout(buttons)
        body.addLayout(left, 3)

        right = QtWidgets.QVBoxLayout()
        form = QtWidgets.QFormLayout()
        self.typeCombo = QtWidgets.QComboBox()
        for label, code in _TYPE_ITEMS:
            self.typeCombo.addItem(label, code)
        self.typeCombo.currentIndexChanged.connect(self._type_changed)
        form.addRow("Type", self.typeCombo)

        self.linkCombo = QtWidgets.QComboBox()
        self.linkCombo.setEditable(True)
        self.linkCombo.addItems(self.link_ids)
        form.addRow("Link", self.linkCombo)

        self.actionCombo = QtWidgets.QComboBox()
        self.actionCombo.addItem("Open", "open")
        self.actionCombo.addItem("Closed", "closed")
        self.actionCombo.addItem("Setting", "setting")
        self.actionCombo.currentIndexChanged.connect(self._action_changed)
        form.addRow("Action", self.actionCombo)

        self.settingSpin = QtWidgets.QDoubleSpinBox()
        self.settingSpin.setDecimals(4)
        self.settingSpin.setRange(-1.0e9, 1.0e9)
        self.settingSpin.setEnabled(False)
        form.addRow("Setting value", self.settingSpin)

        self.nodeCombo = QtWidgets.QComboBox()
        self.nodeCombo.setEditable(True)
        self.nodeCombo.addItems(self.node_ids)
        form.addRow("Node", self.nodeCombo)

        self.levelSpin = QtWidgets.QDoubleSpinBox()
        self.levelSpin.setDecimals(3)
        self.levelSpin.setRange(-1.0e9, 1.0e9)
        form.addRow("Level / head", self.levelSpin)

        self.timeEdit = QtWidgets.QLineEdit("0:00")
        self.timeEdit.setPlaceholderText("h:mm")
        form.addRow("Time", self.timeEdit)

        right.addLayout(form)
        update = QtWidgets.QPushButton("Apply to selected control")
        update.clicked.connect(self._update)
        right.addWidget(update)
        right.addStretch(1)
        body.addLayout(right, 4)
        layout.addLayout(body)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._type_changed()

    # ------------------------------------------------------------------
    def _refresh_list(self, select=0):
        self.controlList.blockSignals(True)
        self.controlList.clear()
        for control in self.controls:
            self.controlList.addItem(_describe(control))
        self.controlList.blockSignals(False)
        if self.controls:
            self.controlList.setCurrentRow(
                max(0, min(select, len(self.controls) - 1)))
        else:
            self._current = -1

    def _changed(self, row):
        self._current = row
        self._load(row)

    def _load(self, row):
        if row < 0 or row >= len(self.controls):
            return
        control = self.controls[row]
        index = self.typeCombo.findData(control.ctype)
        self.typeCombo.setCurrentIndex(max(index, 0))
        self.linkCombo.setCurrentText(control.link or "")
        if control.setting == C.EN_OPEN:
            self.actionCombo.setCurrentIndex(0)
        elif control.setting == C.EN_CLOSED:
            self.actionCombo.setCurrentIndex(1)
        else:
            self.actionCombo.setCurrentIndex(2)
            self.settingSpin.setValue(control.setting)
        if control.node:
            self.nodeCombo.setCurrentText(control.node)
        self.levelSpin.setValue(control.grade)
        self.timeEdit.setText(seconds_to_clock(control.time))
        self._type_changed()

    def _collect(self):
        control = Control()
        control.link = self.linkCombo.currentText().strip() or None
        control.ctype = self.typeCombo.currentData()
        if control.ctype in _LEVEL_TYPES:
            control.node = self.nodeCombo.currentText().strip() or None
            control.grade = self.levelSpin.value()
        else:
            control.time = clock_to_seconds(self.timeEdit.text().strip())
        action = self.actionCombo.currentData()
        if action == "open":
            control.setting = C.EN_OPEN
        elif action == "closed":
            control.setting = C.EN_CLOSED
        else:
            control.setting = self.settingSpin.value()
        return control

    def _update(self):
        if self._current < 0:
            return
        self.controls[self._current] = self._collect()
        self._refresh_list(self._current)

    def _add(self):
        self.controls.append(self._collect())
        self._refresh_list(len(self.controls) - 1)

    def _delete(self):
        if self._current < 0:
            return
        del self.controls[self._current]
        self._refresh_list(min(self._current, len(self.controls) - 1))

    def _type_changed(self):
        is_level = self.typeCombo.currentData() in _LEVEL_TYPES
        self.nodeCombo.setEnabled(is_level)
        self.levelSpin.setEnabled(is_level)
        self.timeEdit.setEnabled(not is_level)

    def _action_changed(self):
        self.settingSpin.setEnabled(
            self.actionCombo.currentData() == "setting")

    # ------------------------------------------------------------------
    def accept(self):
        if self._current >= 0:
            self.controls[self._current] = self._collect()
        super(ControlDialog, self).accept()


def _copy_control(control):
    copy = Control()
    copy.link = control.link
    copy.node = control.node
    copy.setting = control.setting
    copy.grade = control.grade
    copy.ctype = control.ctype
    copy.time = control.time
    return copy
