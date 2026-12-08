# -*- coding: utf-8 -*-
"""Dialog for editing the rule-based controls stored with a project."""

from qgis.PyQt import QtWidgets

from .core.model import EpanetError
from .core.rules import Rule, CompiledRule

_TEMPLATE = """RULE {id}
IF TANK T1 LEVEL BELOW 4
THEN PUMP PU1 STATUS IS OPEN
ELSE PUMP PU1 STATUS IS CLOSED
PRIORITY 1"""


class RulesDialog(QtWidgets.QDialog):
    """Edit rules as text.  Works on copies; the result is :attr:`rules`."""

    def __init__(self, rules=(), net=None, parent=None):
        super(RulesDialog, self).__init__(parent)
        self.setWindowTitle("Rules")
        self.resize(720, 460)
        self.net = net
        self.rules = [Rule(r.id, r.lines) for r in rules]
        self._current = -1
        self._build_ui()
        self._refresh_list()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        body = QtWidgets.QHBoxLayout()

        left = QtWidgets.QVBoxLayout()
        self.ruleList = QtWidgets.QListWidget()
        self.ruleList.currentRowChanged.connect(self._changed)
        left.addWidget(self.ruleList)
        row = QtWidgets.QHBoxLayout()
        for label, slot in (("New", self._add), ("Delete", self._delete)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        left.addLayout(row)
        body.addLayout(left, 2)

        right = QtWidgets.QVBoxLayout()
        self.textEdit = QtWidgets.QPlainTextEdit()
        font = self.textEdit.font()
        font.setFamily("Consolas")
        self.textEdit.setFont(font)
        right.addWidget(self.textEdit, 1)
        self.statusLabel = QtWidgets.QLabel("")
        self.statusLabel.setWordWrap(True)
        right.addWidget(self.statusLabel)
        apply_button = QtWidgets.QPushButton("Apply to selected rule")
        apply_button.clicked.connect(self._apply)
        right.addWidget(apply_button)
        body.addLayout(right, 5)
        layout.addLayout(body)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------
    def _refresh_list(self, select=0):
        self.ruleList.blockSignals(True)
        self.ruleList.clear()
        for rule in self.rules:
            self.ruleList.addItem("RULE %s" % rule.id)
        self.ruleList.blockSignals(False)
        if self.rules:
            self.ruleList.setCurrentRow(
                max(0, min(select, len(self.rules) - 1)))
        else:
            self._current = -1
            self.textEdit.clear()

    def _changed(self, row):
        self._current = row
        if 0 <= row < len(self.rules):
            self.textEdit.setPlainText(self.rules[row].text)
            self.statusLabel.setText(self._problem(self.rules[row]) or "OK")

    def _problem(self, rule):
        """Return an error text for a rule, or '' when it is fine."""
        try:
            cr = CompiledRule(rule)
        except EpanetError as exc:
            return str(exc)
        if self.net is not None:
            for p in cr.premises:
                if p.kind == "node" and self.net.get_node(p.obj) is None:
                    return "Unknown node '%s'." % p.obj
                if p.kind == "link" and self.net.get_link(p.obj) is None:
                    return "Unknown link '%s'." % p.obj
            for a in cr.then_actions + cr.else_actions:
                if self.net.get_link(a.link) is None:
                    return "Unknown link '%s'." % a.link
        return ""

    def _collect(self):
        return Rule.from_text(self.textEdit.toPlainText())

    def _apply(self):
        if self._current < 0:
            return False
        rule = self._collect()
        if not rule.id:
            self.statusLabel.setText("The first line must be: RULE <id>")
            return False
        self.rules[self._current] = rule
        self._refresh_list(self._current)
        return True

    def _add(self):
        taken = {r.id for r in self.rules}
        n = len(self.rules) + 1
        while str(n) in taken:
            n += 1
        self.rules.append(Rule.from_text(_TEMPLATE.format(id=n)))
        self._refresh_list(len(self.rules) - 1)

    def _delete(self):
        if self._current < 0:
            return
        del self.rules[self._current]
        self._refresh_list(min(self._current, len(self.rules) - 1))

    def accept(self):
        if self._current >= 0 and not self._apply():
            return
        bad = [(r.id, self._problem(r)) for r in self.rules
               if self._problem(r)]
        if bad:
            answer = QtWidgets.QMessageBox.question(
                self, "Rules",
                "Some rules have problems:\n\n%s\n\nSave anyway?"
                % "\n".join("Rule %s: %s" % b for b in bad),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                return
        super(RulesDialog, self).accept()
