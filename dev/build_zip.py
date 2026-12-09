"""Package the plugin as an installable ZIP for QGIS.

Usage::

    python dev/build_zip.py [output directory]

The archive contains a single ``hydraulic_modeler/`` folder, which is what
QGIS expects from *Plugins > Install from ZIP*. Development files (``dev/``,
caches, local scratch folders, build artefacts) are left out.
"""

import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PACKAGE = "hydraulic_modeler"

EXCLUDE_DIRS = {"dev", "__pycache__", ".git", "help", "i18n", ".idea",
                ".vscode"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".zip", ".qgs", ".qgz", ".db", ".qm")


def version():
    """The plugin version from metadata.txt."""
    path = os.path.join(ROOT, "metadata.txt")
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("version="):
                return line.split("=", 1)[1].strip()
    return "0.0"


def collect():
    """``[(absolute path, path inside the archive)]`` for every file."""
    entries = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in EXCLUDE_DIRS and not d.startswith("_")]
        for name in names:
            if name.endswith(EXCLUDE_SUFFIXES):
                continue
            full = os.path.join(base, name)
            relative = os.path.relpath(full, ROOT)
            entries.append((full, "%s/%s" % (PACKAGE,
                                            relative.replace(os.sep, "/"))))
    return sorted(entries, key=lambda entry: entry[1])


def build(output_dir=None):
    """Write the ZIP and return ``(path, entries)``."""
    output_dir = output_dir or os.path.dirname(ROOT)
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, "%s-%s.zip" % (PACKAGE, version()))
    entries = collect()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for full, name in entries:
            archive.write(full, name)
    return path, entries


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else None
    created, items = build(out)
    print("created %s (%d files)" % (created, len(items)))
