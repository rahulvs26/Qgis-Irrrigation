# -*- coding: utf-8 -*-
"""Scenario manager: named snapshots of the model parameters."""

from qgis.PyQt import QtWidgets


class ScenarioDialog(QtWidgets.QDialog):
    """List, save, apply and delete scenarios.

    The work is delegated to callbacks supplied by the panel, so the dialog
    stays independent of the project and can be tested on its own:

    ``on_save(name)``, ``on_apply(name)`` and ``on_delete(name)`` each
    return a short status message.
    """

    def __init__(self, names=(), on_save=None, on_apply=None, on_delete=None,
                 parent=None):
        super(ScenarioDialog, self).__init__(parent)
        self.setWindowTitle("Scenarios")
        self.resize(520, 380)
        self._on_save = on_save
        self._on_apply = on_apply
        self._on_delete = on_delete
        self._names = sorted(names)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(
            "A scenario stores the demands, link properties, patterns, "
            "curves, controls and options of the project."))

        self.nameList = QtWidgets.QListWidget()
        layout.addWidget(self.nameList, 1)

        row = QtWidgets.QHBoxLayout()
        for label, slot in (("Save current as...", self.save_current),
                            ("Apply", self.apply_selected),
                            ("Delete", self.delete_selected)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)

        self.statusLabel = QtWidgets.QLabel("")
        layout.addWidget(self.statusLabel)

        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        box.button(QtWidgets.QDialogButtonBox.Close).clicked.connect(
            self.accept)
        layout.addWidget(box)

        self._refresh()

    # ------------------------------------------------------------------
    def _refresh(self, select=None):
        self.nameList.clear()
        self.nameList.addItems(self._names)
        if select is not None and select in self._names:
            self.nameList.setCurrentRow(self._names.index(select))

    def _selected(self):
        item = self.nameList.currentItem()
        return item.text() if item is not None else None

    def _set_status(self, message):
        self.statusLabel.setText(message or "")

    # ------------------------------------------------------------------
    def save_current(self):
        if self._on_save is None:
            return False
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Save scenario", "Scenario name:")
        name = name.strip()
        if not ok or not name:
            return False
        message = self._on_save(name)
        if name not in self._names:
            self._names.append(name)
            self._names.sort()
        self._refresh(name)
        self._set_status(message)
        return True

    def apply_selected(self):
        name = self._selected()
        if name is None or self._on_apply is None:
            self._set_status("Select a scenario first.")
            return False
        self._set_status(self._on_apply(name) or "")
        return True

    def delete_selected(self):
        name = self._selected()
        if name is None or self._on_delete is None:
            self._set_status("Select a scenario first.")
            return False
        message = self._on_delete(name)
        if name in self._names:
            self._names.remove(name)
        self._refresh()
        self._set_status(message)
        return True
