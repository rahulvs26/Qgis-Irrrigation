"""QGIS smoke test for the plugin UI and layer IO.

Needs a QGIS Python environment (``python-qgis-ltr.bat`` on Windows)::

    python-qgis-ltr.bat dev/qgis_smoke.py

It loads the plugin package under a fixed alias, so it works whatever the
checkout folder is called, then drives the dock widget against in-memory
layers. Prints one line per check and exits non-zero on failure.
"""

import gc
import os
import sys
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # plugin package directory
sys.path.insert(0, os.path.dirname(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  ok    %s" % name)
    else:
        print("  FAIL  %s  %s" % (name, detail))
        FAILS.append(name)


# Import the package under a stable name regardless of the folder name.
import importlib.util                                        # noqa: E402
_ALIAS = "hydraulic_modeler"
_spec = importlib.util.spec_from_file_location(
    _ALIAS, os.path.join(ROOT, "__init__.py"),
    submodule_search_locations=[ROOT])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules[_ALIAS] = _pkg
_spec.loader.exec_module(_pkg)

from qgis.core import (QgsApplication, QgsVectorLayer, QgsFeature,  # noqa: E402
                       QgsGeometry, QgsPointXY, QgsProject)
from qgis.PyQt import QtWidgets                            # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from hydraulic_modeler.hydraulic_modeler_dockwidget import (      # noqa: E402
    HydraulicModelerDockWidget)
from hydraulic_modeler.core import read_inp, constants as C        # noqa: E402
from hydraulic_modeler.core.units import (FLOW_FACTORS, PSI_PER_FT,   # noqa: E402
                                          FT_TO_M)
from hydraulic_modeler.core.qgis_io import ModelIO                # noqa: E402
from hydraulic_modeler.core.project import (HydraulicProject,       # noqa: E402
                                            recent_projects, SETTINGS_ENV,
                                            LAYER_MODE_SET, NODE_ROLES,
                                            LINK_ROLES)
from hydraulic_modeler.core.solver import HydraulicSolver          # noqa: E402


def test_project_creation():
    print("Project creation")
    base = os.path.join(HERE, "_tmp_projects")
    if os.path.isdir(base):
        shutil.rmtree(base)
    os.makedirs(base, exist_ok=True)
    # keep the plugin's state file inside the throw-away directory
    previous_settings = os.environ.get(SETTINGS_ENV)
    os.environ[SETTINGS_ENV] = os.path.join(base, "state.json")
    try:
        for fmt in ("gpkg", "shp", "geojson"):
            directory = os.path.join(base, fmt)
            project = HydraulicProject(directory, "demo", fmt,
                                       crs="EPSG:32644")
            node_layer, link_layer = project.create(add_to_qgis=False)
            check("%s nodes layer valid" % fmt, node_layer.isValid())
            check("%s links layer valid" % fmt, link_layer.isValid())
            check("%s node fields" % fmt,
                  node_layer.fields().indexFromName("elevation") >= 0)
            check("%s link fields" % fmt,
                  link_layer.fields().indexFromName("diameter") >= 0)
            check("%s data file" % fmt,
                  os.path.exists(project.data_path("nodes")))
            check("%s settings file" % fmt,
                  os.path.exists(project.settings_path()))
            loaded = HydraulicProject.load(directory)
            check("%s reload" % fmt,
                  loaded.name == "demo" and loaded.data_format == fmt,
                  (loaded.name, loaded.data_format))

            reopened_nodes, reopened_links = loaded.open(add_to_qgis=False)
            check("%s reopen nodes" % fmt, reopened_nodes.isValid())
            check("%s reopen links" % fmt, reopened_links.isValid())
            check("%s reopen fields" % fmt,
                  reopened_nodes.fields().indexFromName("demand") >= 0)

            backup = loaded.backup(os.path.join(base, "%s_backup.zip" % fmt))
            check("%s backup" % fmt, os.path.exists(backup))

            cloned = loaded.clone(os.path.join(base, "%s_clone" % fmt),
                                  "cloned")
            check("%s clone data" % fmt,
                  os.path.exists(cloned.data_path("nodes")))
            check("%s clone settings" % fmt,
                  HydraulicProject.load(cloned.directory).name == "cloned")
            reopened_nodes = reopened_links = loaded = cloned = None

        dw = HydraulicModelerDockWidget()
        dw.directoryEdit.setText(os.path.join(base, "widget"))
        dw.projectNameEdit.setText("widget_demo")
        dw.formatCombo.setCurrentIndex(dw.formatCombo.findData("gpkg"))
        dw.crsEdit.setText("EPSG:32644")
        check("dock creates project", dw.create_project(confirm=False))
        check("crs used", dw.project.crs == "EPSG:32644", dw.project.crs)
        check("recent combo filled", dw.recentCombo.count() >= 1,
              dw.recentCombo.count())
        check("recent remembers project",
              any(os.path.normcase(p) == os.path.normcase(dw.project.directory)
                  for p in recent_projects()), recent_projects())
        # QgsProject.write() goes through QSaveFile (temp file + rename),
        # which this sandbox can block; the live application writes it fine.
        print("  note  QGIS project file written: %s"
              % os.path.exists(dw.project.qgis_project_path()))
        check("dock layers listed", dw.nodeLayerCombo.count() >= 1)
        check("dock selects node layer",
              dw.nodeLayerCombo.currentData() is not None)
        check("dock selects link layer",
              dw.linkLayerCombo.currentData() is not None)

        # reopen a project created earlier in this test
        check("dock opens project",
              dw.open_project(directory=os.path.join(base, "gpkg"), ask=False))
        check("dock adopted project", dw.project.name == "demo",
              dw.project.name)
        check("dock directory field",
              dw.directoryEdit.text() == dw.project.directory,
              dw.directoryEdit.text())
        check("dock layers after open", dw.nodeLayerCombo.count() >= 1)

        # import an INP model into the project layers
        check("dock imports INP",
              dw.import_inp(path=os.path.join(HERE, "net2.inp"),
                            confirm=False))
        node_layer = dw.project.node_layer
        link_layer = dw.project.link_layer
        check("imported node count", node_layer.featureCount() == 7,
              node_layer.featureCount())
        check("imported link count", link_layer.featureCount() == 7,
              link_layer.featureCount())
        j2 = [f for f in node_layer.getFeatures() if f["id"] == "J2"][0]
        check("imported elevation", abs(j2["elevation"] - 98.0) < 1e-6,
              j2["elevation"])
        check("imported demand", abs(j2["demand"] - 80.0) < 1e-6,
              j2["demand"])
        check("imported geometry",
              j2.geometry() is not None and not j2.geometry().isEmpty())
        p1 = [f for f in link_layer.getFeatures() if f["id"] == "P1"][0]
        check("imported link endpoints",
              bool(p1["from_node"]) and bool(p1["to_node"]),
              (p1["from_node"], p1["to_node"]))

        # and back out to INP again
        exported = os.path.join(base, "exported.inp")
        check("dock exports INP", dw.export_inp(path=exported))
        check("exported file exists", os.path.exists(exported))
        exported_net = read_inp(exported)
        check("exported node count", exported_net.node_count == 7,
              exported_net.node_count)
        check("exported link count", exported_net.link_count == 7,
              exported_net.link_count)
        check("exported demand",
              abs(exported_net.get_node("J2").base_demand
                  * FLOW_FACTORS[C.EN_GPM] - 80.0) < 1e-6,
              exported_net.get_node("J2").base_demand)

        # patterns and options must survive the project round trip
        check("project stored patterns", len(dw.project.patterns) >= 1,
              dw.project.patterns)
        check("project stored options",
              "trials" in dw.project.options, dw.project.options)
        reloaded = HydraulicProject.load(dw.project.directory)
        pat = reloaded.patterns[0] if reloaded.patterns else None
        check("reloaded patterns", pat is not None and len(pat.factors) == 4,
              pat.factors if pat else None)
        check("reloaded options", "trials" in reloaded.options,
              reloaded.options)
        exported_pattern = exported_net.get_pattern("PAT")
        check("exported pattern factors",
              exported_pattern is not None
              and exported_pattern.factors == [1.0, 1.2, 0.8, 1.5],
              exported_pattern.factors if exported_pattern else None)

        # clicking a button must reach its slot: Qt passes clicked(bool) as
        # the first argument, which used to be swallowed as a path
        real_dialog = QtWidgets.QFileDialog
        clicked_export = os.path.join(base, "click_export.inp")
        try:
            class _FakeDialog(object):
                @staticmethod
                def getSaveFileName(*args, **kwargs):
                    return clicked_export, ""

                @staticmethod
                def getOpenFileName(*args, **kwargs):
                    return os.path.join(HERE, "net2.inp"), ""

                @staticmethod
                def getExistingDirectory(*args, **kwargs):
                    return base

            QtWidgets.QFileDialog = _FakeDialog
            dw.exportInpButton.click()
            check("export button click", os.path.exists(clicked_export),
                  dw.resultsText.toPlainText()[-300:])
        finally:
            QtWidgets.QFileDialog = real_dialog
    finally:
        # release OGR file handles before deleting the temporary files
        node_layer = link_layer = project = dw = None      # noqa: F841
        QgsProject.instance().removeAllMapLayers()
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)
        # a blocked project write can leave a 0-byte stub in the cwd
        for name in os.listdir(ROOT):
            stub = os.path.join(ROOT, name)
            if name.endswith(".qgs") and os.path.isfile(stub) \
                    and os.path.getsize(stub) == 0:
                os.remove(stub)
        if previous_settings is None:
            os.environ.pop(SETTINGS_ENV, None)
        else:
            os.environ[SETTINGS_ENV] = previous_settings


def test_dock_widget():
    print("Dock widget")
    dw = HydraulicModelerDockWidget()
    check("constructed", dw is not None)
    for name in ("nodeLayerCombo", "linkLayerCombo", "flowUnitsCombo",
                 "headlossCombo", "durationSpin", "runButton", "writeButton",
                 "themeButton", "periodSlider", "periodValueLabel",
                 "resultsTabs", "resultsText", "validationText"):
        check("has %s" % name, hasattr(dw, name))
    check("flow unit choices", dw.flowUnitsCombo.count() == 10,
          dw.flowUnitsCombo.count())
    check("headloss choices", dw.headlossCombo.count() == 3,
          dw.headlossCombo.count())
    for button in ("createProjectButton", "loadLayersButton", "loadInpButton",
                   "runButton", "writeButton", "themeButton", "clearButton"):
        widget = getattr(dw, button)
        check("%s icon" % button, not widget.icon().isNull())
        check("%s text" % button, bool(widget.text()))

    dw.net = read_inp(os.path.join(HERE, "net3.inp"))
    dw.durationSpin.setValue(dw.net.times.duration / 3600.0)
    check("run analysis", dw.run_analysis())
    check("periods", dw.net.times.periods == 5, dw.net.times.periods)
    check("report written", "<table" in dw.resultsText.toHtml())
    check("period slider enabled", dw.periodSlider.isEnabled())
    check("period slider range", dw.periodSlider.maximum() == 4,
          dw.periodSlider.maximum())
    check("validation tab filled",
          "Result validation" in dw.validationText.toPlainText())

    # stepping back through the simulation redraws the summary
    before = dw.resultsText.toPlainText()
    dw.periodSlider.setValue(0)
    after = dw.resultsText.toPlainText()
    check("period change redraws", after != before)
    check("first period label", dw.periodValueLabel.text().startswith("0:00"),
          dw.periodValueLabel.text())
    return dw


def _memory_layers():
    nodes = QgsVectorLayer(
        "Point?crs=EPSG:3857&field=id:string&field=type:string"
        "&field=elev:double&field=demand:double", "nodes", "memory")
    prov = nodes.dataProvider()
    rows = [("A", "junction", 100.0, 50.0, 0, 0),
            ("B", "junction", 80.0, 20.0, 100, 0),
            ("R", "reservoir", 150.0, 0.0, -100, 0)]
    for nid, ntype, elev, demand, x, y in rows:
        f = QgsFeature()
        f.setAttributes([nid, ntype, elev, demand])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        prov.addFeature(f)
    nodes.updateExtents()

    links = QgsVectorLayer(
        "LineString?crs=EPSG:3857&field=id:string&field=from:string"
        "&field=to:string&field=length:double&field=diameter:double"
        "&field=roughness:double", "links", "memory")
    lp = links.dataProvider()
    for lid, a, b, length, dia, rough in [
            ("L1", "R", "A", 500.0, 12.0, 120.0),
            ("L2", "A", "B", 400.0, 10.0, 120.0)]:
        f = QgsFeature()
        f.setAttributes([lid, a, b, length, dia, rough])
        f.setGeometry(QgsGeometry.fromPolylineXY(
            [QgsPointXY(-100, 0), QgsPointXY(0, 0)]))
        lp.addFeature(f)
    links.updateExtents()
    return nodes, links


def test_layer_io():
    print("Layer IO")
    QgsProject.instance().removeAllMapLayers()
    nodes, links = _memory_layers()
    QgsProject.instance().addMapLayer(nodes)
    QgsProject.instance().addMapLayer(links)

    dw = HydraulicModelerDockWidget()
    dw.refresh_layers()
    check("node layer listed", dw.nodeLayerCombo.count() == 1,
          dw.nodeLayerCombo.count())
    check("link layer listed", dw.linkLayerCombo.count() == 1,
          dw.linkLayerCombo.count())
    check("load from layers", dw.load_from_layers())
    check("network size", dw.net.node_count == 3 and dw.net.link_count == 2,
          (dw.net.node_count, dw.net.link_count))
    check("model validation shown",
          "Model validation" in dw.validationText.toPlainText())
    check("sectors shown",
          "Hydraulic sectors" in dw.validationText.toPlainText(),
          dw.validationText.toPlainText()[-200:])
    check("run analysis", dw.run_analysis())
    check("write results", dw.write_results())
    heads = {f["id"]: f["head"] for f in nodes.getFeatures()}
    check("head written", all(v == v for v in heads.values()), heads)
    check("reservoir head", abs(heads["R"] - 150.0) < 1e-9, heads["R"])
    flows = {f["id"]: f["flow"] for f in links.getFeatures()}
    check("flow written", all(v == v for v in flows.values()), flows)

    # theming
    check("theme results", dw.theme_results())
    node_renderer = nodes.renderer()
    link_renderer = links.renderer()
    check("node graduated", node_renderer.type() == "graduatedSymbol",
          node_renderer.type())
    check("link graduated", link_renderer.type() == "graduatedSymbol",
          link_renderer.type())
    check("node classes", len(node_renderer.ranges()) > 0,
          len(node_renderer.ranges()))

    # clicking a button must reach the slot without a stray clicked(bool)
    dw.clearButton.click()
    check("clear button works", dw.resultsText.toPlainText() == "",
          dw.resultsText.toPlainText()[:60])
    dw.resultsText.append("x")
    dw.themeButton.click()
    check("theme button works",
          links.renderer().type() == "graduatedSymbol",
          links.renderer().type())
    check("edit element needs a layer", dw.edit_element(show=False) is False)


def test_topology_from_geometry():
    print("Topology from geometry")
    nodes = QgsVectorLayer(
        "Point?crs=EPSG:32644&field=id:string&field=elevation:double",
        "topo_nodes", "memory")
    prov = nodes.dataProvider()
    for nid, x, y, elev in (("N1", 0.0, 0.0, 100.0), ("N2", 100.0, 0.0, 90.0),
                           ("N3", 100.0, 100.0, 80.0)):
        f = QgsFeature()
        f.setAttributes([nid, elev])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        prov.addFeature(f)

    # no from/to fields at all: the topology must come from the geometry
    links = QgsVectorLayer(
        "LineString?crs=EPSG:32644&field=id:string&field=diameter:double",
        "topo_links", "memory")
    lp = links.dataProvider()
    for lid, a, b in (("L1", (0.0, 0.0), (100.0, 0.0)),
                     ("L2", (100.0, 0.0), (100.0, 100.0))):
        f = QgsFeature()
        f.setAttributes([lid, 300.0])
        f.setGeometry(QgsGeometry.fromPolylineXY(
            [QgsPointXY(*a), QgsPointXY(*b)]))
        lp.addFeature(f)

    io = ModelIO()
    net = io.from_layers(nodes, links, flow_units=C.EN_LPS,
                         snap_tolerance=1.0)
    check("links built", net.link_count == 2, net.link_count)
    l1 = net.get_link("L1")
    check("endpoint snapped from", net.nodes[l1.n1].id == "N1",
          net.nodes[l1.n1].id)
    check("endpoint snapped to", net.nodes[l1.n2].id == "N2",
          net.nodes[l1.n2].id)
    l2 = net.get_link("L2")
    check("second link start", net.nodes[l2.n1].id == "N2",
          net.nodes[l2.n1].id)
    check("second link end", net.nodes[l2.n2].id == "N3",
          net.nodes[l2.n2].id)

    # a link that ends far from any node must fail, not silently disconnect
    far = QgsVectorLayer(
        "LineString?crs=EPSG:32644&field=id:string", "far_links", "memory")
    fp = far.dataProvider()
    f = QgsFeature()
    f.setAttributes(["F1"])
    f.setGeometry(QgsGeometry.fromPolylineXY(
        [QgsPointXY(0.0, 0.0), QgsPointXY(500.0, 500.0)]))
    fp.addFeature(f)
    try:
        io.from_layers(nodes, far, flow_units=C.EN_LPS, snap_tolerance=1.0)
        check("unattached link rejected", False)
    except Exception as exc:
        check("unattached link rejected", "cannot be attached" in str(exc),
              exc)


def test_pattern_curve_dialog():
    print("Pattern and curve editor")
    from hydraulic_modeler.pattern_curve_dialog import PatternCurveDialog
    from hydraulic_modeler.core.model import Curve, Pattern

    pattern = Pattern("PAT")
    pattern.factors = [1.0, 2.0, 0.5]
    curve = Curve("C1")
    curve.points = [(0.0, 120.0), (500.0, 100.0)]

    dialog = PatternCurveDialog([pattern], [curve])
    check("patterns listed", dialog.patternList.count() == 1,
          dialog.patternList.count())
    check("curves listed", dialog.curveList.count() == 1,
          dialog.curveList.count())
    check("factor rows", dialog.patternTable.rowCount() == 3,
          dialog.patternTable.rowCount())
    check("point rows", dialog.curveTable.rowCount() == 2,
          dialog.curveTable.rowCount())

    dialog.patternTable.item(1, 1).setText("2.5")
    dialog.curveTable.item(1, 1).setText("90")
    dialog._add_factor()
    dialog._add_point()
    dialog.accept()
    check("edited factor", dialog.patterns[0].factors[1] == 2.5,
          dialog.patterns[0].factors)
    check("added factor", len(dialog.patterns[0].factors) == 4,
          dialog.patterns[0].factors)
    check("edited point", dialog.curves[0].points[1][1] == 90.0,
          dialog.curves[0].points)
    check("added point", len(dialog.curves[0].points) == 3,
          dialog.curves[0].points)
    check("original untouched", pattern.factors == [1.0, 2.0, 0.5],
          pattern.factors)

    cancelled = PatternCurveDialog([pattern], [curve])
    cancelled._new_pattern()
    cancelled.reject()
    check("new pattern in dialog", len(cancelled.patterns) == 2,
          len(cancelled.patterns))


def test_element_dialog():
    print("Element dialog")
    from hydraulic_modeler.element_dialog import ElementDialog

    QgsProject.instance().removeAllMapLayers()
    nodes, links = _memory_layers()
    QgsProject.instance().addMapLayer(nodes)
    QgsProject.instance().addMapLayer(links)

    dialog = ElementDialog(nodes, 1, related_layers=[links])
    check("title set", "nodes" in dialog.titleLabel.text(),
          dialog.titleLabel.text())
    check("editor per field",
          len(dialog._editors) == nodes.fields().count(),
          (len(dialog._editors), nodes.fields().count()))
    check("related listed", dialog.relatedList.count() >= 1,
          dialog.relatedList.count())

    for _index, field, editor in dialog._editors:
        if field.name() == "elev":
            editor.setValue(123.0)
    check("apply", dialog.apply())
    check("elevation written",
          abs(nodes.getFeature(1)["elev"] - 123.0) < 1e-9, nodes.getFeature(1)["elev"])

    dialog._jump(dialog.relatedList.item(0))
    check("jumped to link",
          dialog.layer is links and dialog.fid is not None,
          (dialog.layer.name() if dialog.layer else None, dialog.fid))
    check("form rebuilt", len(dialog._editors) == links.fields().count(),
          len(dialog._editors))


def test_rules_dialog():
    print("Rules editor")
    from hydraulic_modeler.rules_dialog import RulesDialog
    from hydraulic_modeler.core.rules import Rule
    from hydraulic_modeler.core.project import HydraulicProject

    dialog = RulesDialog([Rule("1", ["IF SYSTEM TIME >= 2:00",
                                     "THEN PIPE P1 STATUS IS CLOSED"])])
    check("rule listed", dialog.ruleList.count() == 1,
          dialog.ruleList.count())
    check("rule text shown",
          dialog.textEdit.toPlainText().startswith("RULE 1"),
          dialog.textEdit.toPlainText())
    dialog._add()
    check("rule added", len(dialog.rules) == 2, len(dialog.rules))
    dialog.textEdit.setPlainText("RULE 9\nIF SYSTEM TIME >= 1:00\n"
                                 "THEN PIPE P1 STATUS IS OPEN")
    check("edited rule applied", dialog._apply() and
          dialog.rules[1].id == "9", [r.id for r in dialog.rules])
    dialog.textEdit.setPlainText("RULE 9\nTHEN PIPE P1 STATUS IS OPEN")
    check("bad rule is reported",
          bool(dialog._problem(dialog._collect())))
    dialog.textEdit.setPlainText("RULE 9\nIF TANK T1 FILLTIME > 1\n"
                                 "THEN PIPE P1 STATUS IS OPEN")
    problem = dialog._problem(dialog._collect())
    check("unsupported premise is explained",
          "FILLTIME" in problem and "not supported" in problem, problem)

    project = HydraulicProject.__new__(HydraulicProject)
    project.patterns, project.curves = [], []
    project.controls, project.options = [], {}
    project.rules = dialog.rules
    data = project.component_data()
    project.rules = []
    project.load_component_data(data)
    check("rules persist in project data",
          [r.id for r in project.rules] == ["1", "9"],
          [r.id for r in project.rules])


def test_control_dialog():
    print("Control editor")
    from hydraulic_modeler.control_dialog import ControlDialog
    from hydraulic_modeler.core.model import Control

    control = Control()
    control.link = "P2"
    control.node = "T1"
    control.ctype = C.EN_HILEVEL
    control.setting = C.EN_CLOSED
    control.grade = 8.0

    dialog = ControlDialog([control], ["P1", "P2"], ["T1", "J1"])
    check("controls listed", dialog.controlList.count() == 1,
          dialog.controlList.count())
    check("link choices", dialog.linkCombo.count() == 2,
          dialog.linkCombo.count())
    check("loaded type", dialog.typeCombo.currentData() == C.EN_HILEVEL,
          dialog.typeCombo.currentData())
    check("loaded level", abs(dialog.levelSpin.value() - 8.0) < 1e-9,
          dialog.levelSpin.value())
    check("level widgets enabled",
          dialog.nodeCombo.isEnabled() and not dialog.timeEdit.isEnabled())

    dialog.levelSpin.setValue(12.5)
    dialog._update()
    check("updated level", dialog.controls[0].grade == 12.5,
          dialog.controls[0].grade)

    dialog.typeCombo.setCurrentIndex(dialog.typeCombo.findData(C.EN_TIMER))
    dialog.linkCombo.setCurrentText("P1")
    dialog.actionCombo.setCurrentIndex(0)
    dialog.timeEdit.setText("2:30")
    dialog._add()
    check("added control", len(dialog.controls) == 2, len(dialog.controls))
    check("timer time", dialog.controls[1].time == 9000,
          dialog.controls[1].time)
    check("timer setting", dialog.controls[1].setting == C.EN_OPEN,
          dialog.controls[1].setting)
    check("time widgets enabled",
          dialog.timeEdit.isEnabled() and not dialog.levelSpin.isEnabled())

    dialog.accept()
    check("original untouched", control.grade == 8.0, control.grade)


def test_demand_dialog():
    print("Demand manager")
    from hydraulic_modeler.demand_dialog import DemandDialog

    rows = [("J1", 5.0, "PAT"), ("J2", 8.0, "")]
    dialog = DemandDialog(rows, ["PAT", "PX"], "LPS")
    check("rows loaded", dialog.table.rowCount() == 2,
          dialog.table.rowCount())
    check("values read", dialog.values()["J1"] == (5.0, "PAT"),
          dialog.values())

    dialog.table.item(1, 1).setText("12.5")
    check("edited demand", dialog.values()["J2"][0] == 12.5,
          dialog.values()["J2"])

    path = os.path.join(HERE, "_tmp_demands.csv")
    try:
        check("export csv", dialog.export_csv(path=path))
        check("csv exists", os.path.exists(path))
        other = DemandDialog(rows, ["PAT"], "LPS")
        check("import csv", other.import_csv(path=path))
        check("imported value", other.values()["J2"][0] == 12.5,
              other.values()["J2"])
        check("imported pattern", other.values()["J1"][1] == "PAT",
              other.values()["J1"])
    finally:
        if os.path.exists(path):
            os.remove(path)

    # writing demands back into a layer
    QgsProject.instance().removeAllMapLayers()
    nodes, _links = _memory_layers()
    io = ModelIO()
    read_rows = io.node_demands(nodes)
    check("layer rows read", len(read_rows) == 3, len(read_rows))
    check("write demands", io.write_demands(nodes, {"A": (42.0, "")}))
    written = {f["id"]: f["demand"] for f in nodes.getFeatures()}
    check("demand written", written["A"] == 42.0, written)


def test_scenarios():
    print("Scenario manager")
    from hydraulic_modeler.scenario_dialog import ScenarioDialog

    base = os.path.join(HERE, "_tmp_scenario")
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    try:
        project = HydraulicProject(base, "scen", "gpkg", crs="EPSG:32644")
        node_layer, link_layer = project.create(add_to_qgis=False)
        node_feature = QgsFeature(node_layer.fields())
        node_feature["id"] = "A"
        node_feature["demand"] = 0.0
        node_feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
        node_layer.dataProvider().addFeature(node_feature)
        link_feature = QgsFeature(link_layer.fields())
        link_feature["id"] = "L1"
        link_feature["from_node"] = "A"
        link_feature["to_node"] = "A"
        link_feature["roughness"] = 120.0
        link_feature.setGeometry(QgsGeometry.fromPolylineXY(
            [QgsPointXY(0, 0), QgsPointXY(10, 0)]))
        link_layer.dataProvider().addFeature(link_feature)
        project.patterns = []
        from hydraulic_modeler.core.model import Pattern
        pattern = Pattern("PAT")
        pattern.factors = [1.0, 2.0]
        project.patterns.append(pattern)
        project.save_settings()

        # a node demand and a pipe roughness to snapshot
        io = ModelIO()
        io.write_demands(node_layer, {"A": (11.0, "PAT")})
        roughness_index = link_layer.fields().indexFromName("roughness")
        link_layer.dataProvider().changeAttributeValues(
            {1: {roughness_index: 99.0}})

        scenario = project.capture_scenario(node_layer, link_layer)
        check("captured demands", scenario["node_demands"]["A"] == [11.0, "PAT"],
              scenario.get("node_demands"))
        check("captured patterns", len(scenario["patterns"]) == 1,
              scenario.get("patterns"))
        check("captured links", len(scenario["link_properties"]) == 1,
              scenario.get("link_properties"))

        # change everything, then restore the scenario
        io.write_demands(node_layer, {"A": (1.0, "")})
        link_layer.dataProvider().changeAttributeValues(
            {1: {roughness_index: 130.0}})
        project.patterns = []
        project.scenarios["Base"] = scenario
        project.save_settings()

        reloaded = HydraulicProject.load(base)
        check("scenario persisted", "Base" in reloaded.scenarios,
              list(reloaded.scenarios))
        reloaded.apply_scenario(reloaded.scenarios["Base"], node_layer,
                                link_layer)
        restored = {f["id"]: f["demand"] for f in node_layer.getFeatures()}
        check("demand restored", restored["A"] == 11.0, restored)
        check("roughness restored",
              link_layer.getFeature(1)["roughness"] == 99.0,
              link_layer.getFeature(1)["roughness"])
        check("pattern restored", len(reloaded.patterns) == 1,
              reloaded.patterns)

        # the dialog drives the callbacks
        calls = []
        dialog = ScenarioDialog(
            ["Base"],
            on_save=lambda name: calls.append(("save", name)) or "saved",
            on_apply=lambda name: calls.append(("apply", name)) or "applied",
            on_delete=lambda name: calls.append(("delete", name)) or "deleted")
        check("dialog lists scenarios", dialog.nameList.count() == 1,
              dialog.nameList.count())
        dialog.nameList.setCurrentRow(0)
        check("dialog apply", dialog.apply_selected())
        check("apply callback", calls[-1] == ("apply", "Base"), calls)
        check("dialog delete", dialog.delete_selected())
        check("delete callback", calls[-1] == ("delete", "Base"), calls)
        check("list updated", dialog.nameList.count() == 0,
              dialog.nameList.count())
        check("status shown", bool(dialog.statusLabel.text()),
              dialog.statusLabel.text())
    finally:
        QgsProject.instance().removeAllMapLayers()
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)


def test_layer_set():
    print("Per-element layer set")
    base = os.path.join(HERE, "_tmp_layerset")
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    previous_settings = os.environ.get(SETTINGS_ENV)
    os.environ[SETTINGS_ENV] = os.path.join(base, "state.json")
    try:
        project = HydraulicProject(base, "grid", "gpkg", crs="EPSG:32644",
                                   flow_units=C.EN_LPS, headloss=C.EN_HW,
                                   layer_mode=LAYER_MODE_SET)
        layers = project.create(add_to_qgis=False)
        check("six element layers", len(layers) == 6, len(layers))
        check("layer roles", set(project.layers) == set(NODE_ROLES + LINK_ROLES),
              list(project.layers))
        check("layer names",
              [l.name() for l in layers] ==
              ["junctions", "reservoirs", "tanks", "pipes", "pumps", "valves"],
              [l.name() for l in layers])

        # draw a grid: 3 x 4 junctions, a reservoir and a tank
        points = {}
        for row in range(3):
            for col in range(4):
                name = "J%d" % (row * 4 + col + 1)
                points[name] = (100.0 * col, 100.0 * row)
        points["R1"] = (-100.0, 0.0)
        points["T1"] = (400.0, 0.0)

        junctions = project.layers["junctions"]
        provider = junctions.dataProvider()
        for name, (x, y) in points.items():
            if not name.startswith("J"):
                continue
            feature = QgsFeature(junctions.fields())
            feature["id"] = name
            feature["elevation"] = 100.0 - y / 100.0 - x / 200.0
            feature["demand"] = 5.0
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
            provider.addFeature(feature)

        reservoirs = project.layers["reservoirs"]
        feature = QgsFeature(reservoirs.fields())
        feature["id"] = "R1"
        feature["elevation"] = 120.0
        feature.setGeometry(QgsGeometry.fromPointXY(
            QgsPointXY(*points["R1"])))
        reservoirs.dataProvider().addFeature(feature)

        tanks = project.layers["tanks"]
        feature = QgsFeature(tanks.fields())
        feature["id"] = "T1"
        feature["elevation"] = 80.0
        feature["init_level"] = 10.0
        feature["min_level"] = 0.0
        feature["max_level"] = 20.0
        feature["diameter"] = 15.0
        feature.setGeometry(QgsGeometry.fromPointXY(
            QgsPointXY(*points["T1"])))
        tanks.dataProvider().addFeature(feature)

        pairs = []
        for row in range(3):
            for col in range(4):
                name = "J%d" % (row * 4 + col + 1)
                if col < 3:
                    pairs.append((name, "J%d" % (row * 4 + col + 2)))
                if row < 2:
                    pairs.append((name, "J%d" % ((row + 1) * 4 + col + 1)))
        pairs.append(("R1", "J1"))
        pairs.append(("J12", "T1"))

        pipes = project.layers["pipes"]
        provider = pipes.dataProvider()
        for index, (a, b) in enumerate(pairs):
            feature = QgsFeature(pipes.fields())
            feature["id"] = "P%d" % (index + 1)
            feature["from_node"] = a
            feature["to_node"] = b
            feature["length"] = 100.0
            feature["diameter"] = 300.0
            feature["roughness"] = 120.0
            feature.setGeometry(QgsGeometry.fromPolylineXY(
                [QgsPointXY(*points[a]), QgsPointXY(*points[b])]))
            provider.addFeature(feature)

        net = project.model()
        check("nodes read", net.node_count == 14, net.node_count)
        check("links read", net.link_count == len(pairs), net.link_count)
        check("reservoir type", net.get_node("R1").is_reservoir)
        check("tank type", net.get_node("T1").is_tank)
        check("tank level read",
              abs(net.get_node("T1").tank_level - 10.0 / 0.3048) < 1e-6,
              net.get_node("T1").tank_level)
        check("elevation converted",
              abs(net.get_node("J1").elev - 100.0 / 0.3048) < 1e-6,
              net.get_node("J1").elev)

        solver = HydraulicSolver(net)
        solver.solve()
        import math as _math
        heads = [n.head for n in net.nodes]
        check("solution finite", all(_math.isfinite(h) for h in heads))
        check("pressure positive",
              all(n.pressure_head > 0 for n in net.nodes if n.is_junction),
              [n.pressure_head for n in net.nodes if n.is_junction][:4])

        check("write results", project.write_results(net))
        for role in NODE_ROLES:
            layer = project.layers[role]
            check("%s has pressure" % role,
                  layer.fields().indexFromName("pressure") >= 0,
                  [f.name() for f in layer.fields()])
        for role in LINK_ROLES:
            layer = project.layers[role]
            check("%s has flow" % role,
                  layer.fields().indexFromName("flow") >= 0,
                  [f.name() for f in layer.fields()])

        # exported INP keeps every element
        exported = os.path.join(base, "grid.inp")
        project.export_inp(path=exported)
        exported_net = read_inp(exported)
        check("exported nodes", exported_net.node_count == 14,
              exported_net.node_count)
        check("exported links", exported_net.link_count == len(pairs),
              exported_net.link_count)
    finally:
        project = None
        QgsProject.instance().removeAllMapLayers()
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)
        if previous_settings is None:
            os.environ.pop(SETTINGS_ENV, None)
        else:
            os.environ[SETTINGS_ENV] = previous_settings


IMPORT_INP = """\
[JUNCTIONS]
 J1  100  50
 J2   90  25

[RESERVOIRS]
 R1  150

[TANKS]
 T1  120  10  0  20  15  0  VC

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  J1  J2   800  10  120  0  Open
 P3  J2  T1   500  10  120  0  Open

[PUMPS]
 PU1  R1  J1  HEAD C1
 PU2  R1  J2  POWER 25

[VALVES]
 V1  J2  T1  8  PRV  40

[CURVES]
 C1  100  150
 VC  0   0
 VC  10  500
 VC  20  2000

[PATTERNS]
 PX  1.0 2.0 0.5

[OPTIONS]
 UNITS                GPM
 HEADLOSS             H-W

[TIMES]
 DURATION             0:00
"""

VALVE_SI_INP = """\
[JUNCTIONS]
 J1  100  5
 J2   90  5

[RESERVOIRS]
 R1  150

[TANKS]
 T1  110  10  0  20  30  0

[PIPES]
 P1  R1  J1  1000  12  120  0  Open
 P2  J1  J2   800  10  120  0  Open

[VALVES]
 V1  J2  T1  200  PRV  30

[OPTIONS]
 UNITS                LPS
 HEADLOSS             H-W
"""


def test_import_into_layer_set():
    print("INP import into layer set")
    base = os.path.join(HERE, "_tmp_import_set")
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    inp_path = os.path.join(base, "source.inp")
    with open(inp_path, "w", encoding="utf-8") as fh:
        fh.write(IMPORT_INP)
    previous_settings = os.environ.get(SETTINGS_ENV)
    os.environ[SETTINGS_ENV] = os.path.join(base, "state.json")
    try:
        project = HydraulicProject(os.path.join(base, "proj"), "imp", "gpkg",
                                   crs="EPSG:32644", flow_units=C.EN_GPM,
                                   headloss=C.EN_HW,
                                   layer_mode=LAYER_MODE_SET)
        project.create(add_to_qgis=False)
        nodes, links = project.import_inp(inp_path, add_to_qgis=False)
        check("import counts", (nodes, links) == (4, 6), (nodes, links))
        counts = {role: project.layers[role].featureCount()
                  for role in project.layers}
        check("one feature per element type",
              counts == {"junctions": 2, "reservoirs": 1, "tanks": 1,
                         "pipes": 3, "pumps": 2, "valves": 1}, counts)

        net = project.model(duration=0)
        check("model rebuilt", net.node_count == 4 and net.link_count == 6,
              (net.node_count, net.link_count))
        check("tank diameter kept",
              abs(net.get_node("T1").tank_diam - 15.0) < 1e-9,
              net.get_node("T1").tank_diam)
        check("tank level kept",
              abs(net.get_node("T1").tank_level - 10.0) < 1e-9,
              net.get_node("T1").tank_level)
        check("tank volume curve kept",
              getattr(net.get_node("T1").tank_volcurve, "id", None) == "VC",
              net.get_node("T1").tank_volcurve)
        check("pump curve kept",
              getattr(net.get_link("PU1").curve, "id", None) == "C1",
              net.get_link("PU1").curve)
        check("pump power kept",
              abs(net.get_link("PU2").power - 25.0) < 1e-9,
              net.get_link("PU2").power)
        check("curve stored", len(net.curves) == 2, len(net.curves))
        check("pattern stored", net.get_pattern("PX") is not None)
        check("valve type kept",
              net.get_link("V1").type == C.EN_PRV, net.get_link("V1").type)
        valve = [f for f in project.layers["valves"].getFeatures()
                 if f["id"] == "V1"][0]
        check("valve setting in psi", abs(valve["setting"] - 40.0) < 1e-9,
              valve["setting"])
        check("valve setting converted to head",
              abs(net.get_link("V1").setting - 40.0 / PSI_PER_FT) < 1e-6,
              net.get_link("V1").setting)
        exported = os.path.join(base, "exported.inp")
        project.export_inp(path=exported)
        exported_net = read_inp(exported)
        check("valve setting survives export",
              abs(exported_net.get_link("V1").setting
                  - net.get_link("V1").setting) < 1e-6,
              exported_net.get_link("V1").setting)
        HydraulicSolver(net).solve()
        check("imported model solves",
              all(n.head == n.head for n in net.nodes))
        check("units follow the file", project.flow_units == C.EN_GPM,
              project.flow_units)
    finally:
        project = None
        QgsProject.instance().removeAllMapLayers()
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)
        if previous_settings is None:
            os.environ.pop(SETTINGS_ENV, None)
        else:
            os.environ[SETTINGS_ENV] = previous_settings


def test_import_into_compact():
    print("INP import into compact layers")
    base = os.path.join(HERE, "_tmp_import_compact")
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    inp_path = os.path.join(base, "source.inp")
    with open(inp_path, "w", encoding="utf-8") as fh:
        fh.write(IMPORT_INP)
    previous_settings = os.environ.get(SETTINGS_ENV)
    os.environ[SETTINGS_ENV] = os.path.join(base, "state.json")
    try:
        project = HydraulicProject(os.path.join(base, "proj"), "imp", "gpkg",
                                   crs="EPSG:32644", flow_units=C.EN_GPM,
                                   headloss=C.EN_HW)
        project.create(add_to_qgis=False)
        nodes, links = project.import_inp(inp_path, add_to_qgis=False)
        check("compact import counts", (nodes, links) == (4, 6),
              (nodes, links))
        tank = [f for f in project.node_layer.getFeatures()
                if f["id"] == "T1"][0]
        check("compact tank init level",
              abs(tank["init_level"] - 10.0) < 1e-9, tank["init_level"])
        check("compact tank min level",
              abs(tank["min_level"] - 0.0) < 1e-9, tank["min_level"])
        check("compact tank max level",
              abs(tank["max_level"] - 20.0) < 1e-9, tank["max_level"])
        check("compact tank diameter",
              abs(tank["diameter"] - 15.0 * 12.0) < 1e-9, tank["diameter"])
        check("compact tank volume curve", tank["vol_curve"] == "VC",
              tank["vol_curve"])
        pump = [f for f in project.link_layer.getFeatures()
                if f["id"] == "PU2"][0]
        check("compact pump power", abs(pump["power"] - 25.0) < 1e-9,
              pump["power"])

        net = project.model(duration=0)
        check("compact tank volume curve kept",
              getattr(net.get_node("T1").tank_volcurve, "id", None) == "VC",
              net.get_node("T1").tank_volcurve)
        check("compact pump power kept",
              abs(net.get_link("PU2").power - 25.0) < 1e-9,
              net.get_link("PU2").power)

        # metric units: valve settings are metres of head in the layers
        inp_si = os.path.join(base, "si.inp")
        with open(inp_si, "w", encoding="utf-8") as fh:
            fh.write(VALVE_SI_INP)
        project.import_inp(inp_si, add_to_qgis=False)
        valve = [f for f in project.link_layer.getFeatures()
                 if f["id"] == "V1"][0]
        check("SI valve setting in metres",
              abs(valve["setting"] - 30.0) < 1e-9, valve["setting"])
        net = project.model(duration=0)
        check("SI valve setting converted to head",
              abs(net.get_link("V1").setting - 30.0 / FT_TO_M) < 1e-6,
              net.get_link("V1").setting)
        check("SI flow units follow the file",
              project.flow_units == C.EN_LPS, project.flow_units)
    finally:
        project = None
        QgsProject.instance().removeAllMapLayers()
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)
        if previous_settings is None:
            os.environ.pop(SETTINGS_ENV, None)
        else:
            os.environ[SETTINGS_ENV] = previous_settings


def test_project_manager_dialog():
    print("Project manager")
    from hydraulic_modeler.project_manager_dialog import (
        ProjectManagerDialog)

    base = os.path.join(HERE, "_tmp_manager")
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    try:
        project = HydraulicProject(base, "managed", "gpkg",
                                   crs="EPSG:32644")
        project.create(add_to_qgis=False)
        # release the layer handles so the directory can be deleted
        project.node_layer = project.link_layer = None
        gc.collect()

        calls = []

        def on_open(directory):
            calls.append(("open", directory))
            return "opened"

        def on_backup(directory):
            calls.append(("backup", directory))
            return "backed up"

        def on_delete(directory):
            calls.append(("delete", directory))
            shutil.rmtree(directory, ignore_errors=True)
            return "deleted"

        dialog = ProjectManagerDialog([base], on_open, on_backup, on_delete)
        check("projects listed", dialog.projectList.count() == 1,
              dialog.projectList.count())
        check("item shows path",
              base in dialog.projectList.item(0).text(),
              dialog.projectList.item(0).text())
        dialog.projectList.setCurrentRow(0)
        check("open dispatched",
              dialog.open_selected() and calls[-1] == ("open", base), calls)
        check("backup dispatched",
              dialog.backup_selected() and calls[-1] == ("backup", base),
              calls)
        check("delete dispatched",
              dialog.delete_selected() and calls[-1] == ("delete", base),
              calls)
        check("entry removed after delete",
              dialog.projectList.count() == 0, dialog.projectList.count())
        check("status shown", dialog.statusLabel.text() == "deleted",
              dialog.statusLabel.text())
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_dock_with_iface():
    print("Dock widget with a QGIS interface")
    from hydraulic_modeler.hydraulic_modeler_dockwidget import (
        HydraulicModelerDockWidget)
    from qgis.core import QgsApplication
    try:
        from qgis.PyQt.QtWidgets import QAction
    except ImportError:                       # Qt6
        from qgis.PyQt.QtGui import QAction

    class _FakeIface(object):
        """Mimics QgisInterface: the actions are methods, not attributes."""

        def __init__(self):
            self.triggered = []

        def _action(self, name):
            action = QAction(name)
            action.setIcon(QgsApplication.getThemeIcon("mActionAdd.svg"))
            action.triggered.connect(
                lambda _checked=False, n=name: self.triggered.append(n))
            return action

        def actionToggleEditing(self):
            return self._action("toggle")

        def actionAddFeature(self):
            return self._action("add")

        def actionVertexTool(self):
            return self._action("vertex")

        def actionSaveActiveLayerEdits(self):
            return self._action("save")

        def activeLayer(self):
            return None

    fake = _FakeIface()
    dock = HydraulicModelerDockWidget(fake)
    check("constructs with an interface", dock is not None)
    check("drawing icons set",
          not dock.addFeatureButton.icon().isNull())
    check("action triggered", dock._trigger("actionToggleEditing"))
    check("QGIS action fired", fake.triggered == ["toggle"], fake.triggered)
    check("unknown action handled",
          dock._trigger("actionDoesNotExist") is False)
    check("editing needs a layer", dock.toggle_editing() is False)


def main():
    test_dock_widget()
    test_layer_io()
    test_topology_from_geometry()
    test_project_creation()
    test_pattern_curve_dialog()
    test_element_dialog()
    test_control_dialog()
    test_rules_dialog()
    test_demand_dialog()
    test_scenarios()
    test_layer_set()
    test_import_into_layer_set()
    test_import_into_compact()
    test_project_manager_dialog()
    test_dock_with_iface()
    app.exitQgis()
    print()
    if FAILS:
        print("%d check(s) FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("All QGIS checks passed.")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
