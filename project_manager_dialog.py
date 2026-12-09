# -*- coding: utf-8 -*-
"""Project manager: open, back up or delete the known project directories."""

import os

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt

from .core.project import SETTINGS_FILE


class ProjectManagerDialog(QtWidgets.QDialog):
    """List project directories and act on the selected one.

    The work is delegated to callbacks supplied by the panel, which owns
    the project state: ``on_open(directory)``, ``on_backup(directory)`` and
    ``on_delete(directory)`` each return a short status message.
    """

    def __init__(self, directories=(), on_open=None, on_backup=None,
                 on_delete=None, parent=None):
        super(ProjectManagerDialog, self).__init__(parent)
        self.setWindowTitle("Projects")
        self.resize(640, 380)
        self._on_open = on_open
        self._on_backup = on_backup
        self._on_delete = on_delete
        self._directories = list(directories)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(
            "Projects are directories holding the network layers, "
            "project.json and the QGIS project."))

        self.projectList = QtWidgets.QListWidget()
        self.projectList.itemDoubleClicked.connect(
            lambda _item: self.open_selected())
        layout.addWidget(self.projectList, 1)

        row = QtWidgets.QHBoxLayout()
        for label, slot in (("Open", self.open_selected),
                            ("Backup...", self.backup_selected),
                            ("Delete...", self.delete_selected),
                            ("Add directory...", self.add_directory)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)

        self.statusLabel = QtWidgets.QLabel("")
        layout.addWidget(self.statusLabel)

        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        box.button(QtWidgets.QDialogButtonBox.Close).clicked.connect(
            self.accept)
        layout.addWidget(box)

        self._refresh()

    # ------------------------------------------------------------------
    def _refresh(self, select=None):
        self.projectList.clear()
        for directory in self._directories:
            project_file = os.path.join(directory, SETTINGS_FILE)
            valid = os.path.exists(project_file)
            name = os.path.basename(os.path.normpath(directory)) or directory
            item = QtWidgets.QListWidgetItem(
                "%s  (%s)%s" % (name, directory,
                                "" if valid else "  [no project.json]"))
            item.setData(Qt.UserRole, directory)
            self.projectList.addItem(item)
            if select is not None and directory == select:
                self.projectList.setCurrentItem(item)

    def _selected(self):
        item = self.projectList.currentItem()
        if item is None:
            self._set_status("Select a project first.")
            return None
        return item.data(Qt.UserRole)

    def _set_status(self, message):
        self.statusLabel.setText(message or "")

    # ------------------------------------------------------------------
    def open_selected(self):
        directory = self._selected()
        if directory is None or self._on_open is None:
            return False
        self._set_status(self._on_open(directory) or "")
        return True

    def backup_selected(self):
        directory = self._selected()
        if directory is None or self._on_backup is None:
            return False
        self._set_status(self._on_backup(directory) or "")
        return True

    def delete_selected(self):
        directory = self._selected()
        if directory is None or self._on_delete is None:
            return False
        message = self._on_delete(directory) or ""
        self._set_status(message)
        if directory in self._directories and \
                not os.path.isdir(directory):
            self._directories.remove(directory)
            self._refresh()
        return True

    def add_directory(self):
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Add project directory", "")
        if not directory:
            return False
        directory = os.path.abspath(directory)
        if directory not in self._directories:
            self._directories.append(directory)
        self._refresh(select=directory)
        return True
