# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
Build api_index.json (the known FreeCAD API) and api_deprecated.json from a directory of FreeCAD
.pyi stubs and a FreeCAD source tree:

    uv run python -m freecad.addons.static_analyzer.api_index STUBS_DIR FREECAD_SOURCE_DIR

Each index entry is `dotted.path: [kind, type, bases]`. `type` is the class of the value (or of the
returned value), with a `[]` suffix for sequences. Each deprecation is
`dotted.path: [deprecated_in, removed_in, replacement]`.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

INDEX_FILE = Path(__file__).parent / "api_index.json"
DEPRECATED_FILE = Path(__file__).parent / "api_deprecated.json"

_WRAPPERS = {"Optional", "Final", "ClassVar", "Union"}
_SEQUENCES = {"list", "List", "tuple", "Tuple", "Sequence"}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

# What the stubs leave untyped, or cannot know because it is a dynamic property
_OVERRIDES = {
    "FreeCADGui.activeView": ["function", "FreeCADGui.View3DInventor"],
    "FreeCADGui.Document.activeView": ["method", "FreeCADGui.View3DInventor"],
    "FreeCADGui.Document.ActiveView": ["property", "FreeCADGui.View3DInventor"],
    "FreeCAD.DocumentObject.ViewObject": ["property", "FreeCADGui.ViewProviderDocumentObject"],
    "FreeCADGui.ViewProviderDocumentObject.Object": ["property", "FreeCAD.DocumentObject"],
    "Part.Feature.Shape": ["property", "Part.Shape"],
    # Real, but missing in the stubs
    "FreeCADGui.ExpressionBinding": ["class", None, []],
    "FreeCADGui.Snapper": ["attribute", None],
    "FreeCADGui.draftToolBar": ["attribute", None],
    "FreeCAD.DraftWorkingPlane": ["attribute", None],
    "FreeCAD.activeDraftCommand": ["attribute", None],
    "FreeCAD.Base.Vector2d": ["class", None, []],
    "FreeCAD.Base.FreeCADError": ["class", None, []],
    "FreeCAD.Base.FreeCADAbort": ["class", None, []],
    "FreeCAD.Base.CADKernelError": ["class", None, []],
    "Part.Precision": ["class", None, ["FreeCAD.Base.Precision"]],
    "Part.OCC_VERSION": ["attribute", None],
    "Part.__sortEdges__": ["function", "Part.Edge[]"],
    "Part.__toPythonOCC__": ["function", None],
    **{
        f"Part.Shape.{name}": ["property", f"Part.{cls}[]"]
        for name, cls in {
            "Vertexes": "Vertex",
            "Edges": "Edge",
            "Wires": "Wire",
            "Faces": "Face",
            "Shells": "Shell",
            "Solids": "Solid",
            "Compounds": "Compound",
            "CompSolids": "CompSolid",
        }.items()
    },
}


def _public(path: str) -> str:
    """`FreeCAD._ParameterGrp` is only the stub's name for `FreeCAD.ParameterGrp`."""
    module, _, name = path.rpartition(".")
    return f"{module}.{name.lstrip('_')}" if module else path


def build(stubs: Path) -> dict[str, list]:
    trees: dict[str, ast.Module] = {}
    for file in sorted(stubs.rglob("*.pyi")):
        parts = file.relative_to(stubs).with_suffix("").parts
        name = ".".join(p for p in parts if p != "__init__")
        if not name.startswith("PySide"):
            trees[name] = ast.parse(file.read_text(encoding="utf-8"))

    # Per module: visible name -> dotted path
    symbols: dict[str, dict[str, str]] = {}
    classes: set[str] = set()
    exported = {f"FreeCAD.Base.{n}": f"FreeCAD.Units.{n}" for n in ("Quantity", "Unit")}
    for mod, tree in trees.items():
        table = symbols[mod] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    table[a.asname or a.name.split(".")[0]] = a.name
            elif isinstance(node, ast.ImportFrom):
                base = f"{mod}.{node.module or ''}".strip(".") if node.level else node.module
                for a in node.names:
                    table[a.asname or a.name] = f"{base}.{a.name}"
                    if node.level and a.asname and f"{base}.{a.name}" not in trees:
                        exported[f"{base}.{a.name}"] = f"{mod}.{a.name}"
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                table[node.name] = f"{mod}.{node.name}"
                classes.add(f"{mod}.{node.name}")

    def canonical(path: str) -> str:
        return _public(exported.get(path, path))

    def type_of(mod: str, node: ast.expr | None) -> str | None:
        match node:
            case ast.Constant(value=str() as text):
                try:
                    return type_of(mod, ast.parse(text, mode="eval").body)
                except SyntaxError:
                    return None
            case ast.Name() | ast.Attribute():
                head, _, rest = ast.unparse(node).partition(".")
                path = symbols[mod].get(head, head) + (f".{rest}" if rest else "")
                return canonical(path) if path in classes else None
            case ast.BinOp(left=left, right=right):
                return type_of(mod, left) or type_of(mod, right)
            case ast.Subscript(value=value, slice=inner):
                name = ast.unparse(value).rpartition(".")[2]
                items = inner.elts if isinstance(inner, ast.Tuple) else [inner]
                found = next((t for i in items if (t := type_of(mod, i))), None)
                if name in _WRAPPERS:
                    return found
                if name in _SEQUENCES and found and not found.endswith("[]"):
                    return f"{found}[]"
        return None

    index: dict[str, list] = {mod: ["module"] for mod in trees}

    def add_members(mod: str, owner: str, body: list[ast.stmt], in_class: bool) -> None:
        for node in body:
            match node:
                case ast.FunctionDef() | ast.AsyncFunctionDef():
                    if node.name.startswith("__"):
                        continue
                    kind = "method" if in_class else "function"
                    if any("property" in ast.unparse(d) for d in node.decorator_list):
                        kind = "property"
                    key = f"{owner}.{node.name}"
                    # overloads: keep the first known return type
                    if not index.get(key, [None, None])[1]:
                        index[key] = [kind, type_of(mod, node.returns)]
                case ast.AnnAssign(target=ast.Name(id=name)) if not name.startswith("_"):
                    if ast.unparse(node.annotation) != "TypeAlias":
                        kind = "property" if in_class else "attribute"
                        index[f"{owner}.{name}"] = [kind, type_of(mod, node.annotation)]
                case ast.Assign(targets=[ast.Name(id=name)]) if not name.startswith("_"):
                    index[f"{owner}.{name}"] = ["property" if in_class else "attribute", None]
                case ast.ClassDef():
                    key = canonical(f"{owner}.{node.name}")
                    bases = [t for b in node.bases if (t := type_of(mod, b))]
                    index[key] = ["class", None, bases]
                    add_members(mod, key, node.body, True)

    for mod, tree in trees.items():
        add_members(mod, mod, tree.body, False)
    return index | _OVERRIDES


def init_names(source: Path) -> dict[str, list]:
    """Names that FreeCADInit.py adds to FreeCAD and FreeCAD.Units."""
    text = (source / "src/App/FreeCADInit.py").read_text(encoding="utf-8")
    app = {f"FreeCAD.{n}": ["attribute", None] for n in re.findall(r"^App\.(\w+) = ", text, re.M)}
    units = re.findall(r'^ +\("(\w+)", (Unit|Quantity)Constant\(', text, re.M)
    return app | {f"FreeCAD.Units.{n}": ["attribute", f"FreeCAD.Units.{t}"] for n, t in units}


def deprecations(source: Path) -> dict[str, list]:
    """Structured deprecations, listed by the scanner that ships with the FreeCAD source."""
    records = json.loads(
        subprocess.run(
            [sys.executable, "-m", "python_api", "--root", str(source), "list", "--format=json"],
            cwd=source / "src/Tools",
            env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"},
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
    )
    result = {}
    for r in records:
        symbol = r["symbol"]
        info = [r["deprecated_in"], r["removed_in"], r["replacement"]]
        if symbol.startswith("Material."):
            symbol = symbol.replace("Material.", "Materials.", 1)
        result[symbol.replace("._", ".")] = info
        if symbol.startswith("draftmake."):  # used through the Draft module
            result[f"Draft.{symbol.rpartition('.')[2]}"] = info
    return result


def _save(file: Path, data: dict[str, list]) -> None:
    lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(data.items()))
    file.write_text(f"{{\n{lines}\n}}\n", encoding="utf-8")
    print(f"{len(data)} entries written to {file}")


if __name__ == "__main__":
    stubs_dir, source_dir = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
    _save(INDEX_FILE, init_names(source_dir) | build(stubs_dir))
    _save(DEPRECATED_FILE, deprecations(source_dir))
