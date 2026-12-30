# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
# SPDX-FileNotice: Part of FreeCAD.

"""
Static usage statistics of the FreeCAD Python API across addons.
"""

from __future__ import annotations

import ast
import json
import re
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .api_index import DEPRECATED_FILE, INDEX_FILE

INDEX: dict[str, list] = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
DEPRECATED: dict[str, list] = json.loads(DEPRECATED_FILE.read_text(encoding="utf-8"))

_ALIASES = {
    "FreeCAD.Gui": "FreeCADGui",
    "FreeCAD.Plot": "Plot",
    "freecad.app": "FreeCAD",
    "freecad.gui": "FreeCADGui",
}

# Names FreeCAD injects in Init.py, InitGui.py and macros
_INJECTED = {
    "App": "FreeCAD",
    "FreeCAD": "FreeCAD",
    "Gui": "FreeCADGui",
    "FreeCADGui": "FreeCADGui",
    "Workbench": "FreeCADGui.Workbench",
}

# Methods with a distinctive name: counted by name when the type of the object is unknown
_BY_NAME = {
    path.rpartition(".")[2]: path
    for path in (
        "FreeCAD.Document.openTransaction",
        "FreeCAD.Document.commitTransaction",
        "FreeCAD.Document.abortTransaction",
        "FreeCAD.DocumentObject.addProperty",
        "FreeCAD.DocumentObject.removeProperty",
        "FreeCAD.DocumentObject.setExpression",
        "FreeCAD.DocumentObject.getSubObject",
        "FreeCAD.PropertyContainer.setEditorMode",
        "FreeCAD.PropertyContainer.getTypeIdOfProperty",
        "FreeCAD.PropertyContainer.setPropertyStatus",
        "FreeCAD.GroupExtension.newObject",
        "FreeCAD.Base.BaseClass.isDerivedFrom",
        "FreeCAD.Vector.distanceToPoint",
        "FreeCAD.Placement.multVec",
        "FreeCAD.ParameterGrp.GetBool",
        "FreeCAD.ParameterGrp.SetBool",
        "FreeCAD.ParameterGrp.GetInt",
        "FreeCAD.ParameterGrp.SetInt",
        "FreeCAD.ParameterGrp.GetFloat",
        "FreeCAD.ParameterGrp.SetFloat",
        "FreeCAD.ParameterGrp.GetString",
        "FreeCAD.ParameterGrp.SetString",
        "FreeCAD.Units.Quantity.getValueAs",
        "Part.Shape.removeSplitter",
        "Part.Shape.distToShape",
        "Part.Shape.exportStep",
        "Part.Shape.exportBrep",
        "Part.Shape.makeFillet",
        "Part.Shape.makeChamfer",
        "Sketcher.SketchObject.addGeometry",
        "Sketcher.SketchObject.addConstraint",
        "Sketcher.SketchObject.setDatum",
    )
}

# FreeCAD.* names implemented in the C++ Base layer
_BASE = set(
    "Axis Base BoundBox Console Matrix ParamGet ParameterGrp Placement Rotation Units Vector".split()
)

# Top level module -> layer. Binary modules are in INDEX, the others are python only.
_LAYERS = {
    "FreeCAD": "App",
    "FreeCADGui": "Gui",
    "PartGui": "Part",
    "MatGui": "Material",
    "Materials": "Material",
    "_PartDesign": "PartDesign",
    "FreeCADDbg": "App",
    "QtUnitGui": "Test",
} | {
    module: layer
    for layer, modules in {
        "Assembly": "UtilsAssembly JointObject",
        "BIM": "Arch ArchAxis ArchBuildingPart ArchCommands ArchComponent ArchFloor ArchIFC "
        "ArchMaterial ArchPanel ArchPipe ArchProfile ArchRebar ArchRoof ArchSectionPlane ArchSite "
        "ArchSpace ArchStairs ArchStructure ArchWall ArchWindow BimStatus OfflineRenderingUtils "
        "bimcommands exportIFC importDAE importIFC importIFCHelper nativeifc",
        "CAM": "CAMSimulator Path PathApp PathCommands PathGui PathMachineState PathPythonGui "
        "PathScripts PathSimulator PathTests",
        "Draft": "Draft DraftGeomUtils DraftGui DraftTools DraftUtils DraftVecUtils SVGPath "
        "WorkingPlane draftfunctions draftgeoutils draftguitools draftmake draftobjects "
        "drafttaskpanels draftutils draftviewproviders importDWG importDXF importOCA importSVG",
        "Fem": "ObjectsFem feminout femexamples femguiutils femmesh femobjects femresult "
        "femsolver femtaskpanels femtools femviewprovider",
        "Material": "MaterialEditor importFCMat materialtools",
        "OpenSCAD": "OpenSCAD2Dgeom OpenSCADFeatures OpenSCADUtils importCSG exportCSG",
        "Part": "AttachmentEditor BOPTools BasicShapes CompoundTools JoinFeatures",
        "PartDesign": "InvoluteGearFeature SprocketFeature WizardShaft fcgear",
        "Plot": "Plot",
        "Show": "Show",
        "Spreadsheet": "importXLSX",
    }.items()
    for module in modules.split()
}

# Prefixes of object types ("Part::Box") and commands ("Std_New") that are not module names
_PREFIXES = {
    "App": "App",
    "Std": "Gui",
    "FEM": "Fem",
    "BIM": "BIM",
    "Inspection": "Inspection",
    "Image": "Image",
}
_OBJECT_TYPE = re.compile(r"([A-Za-z]+)::\w+")
_COMMAND = re.compile(r"([A-Za-z]+)_\w+")

# FeaturePython protocol: type of the first argument after self
_CALLBACKS = {
    "execute": "FreeCAD.DocumentObject",
    "onChanged": None,  # shared by objects and view providers
    "onBeforeChange": "FreeCAD.DocumentObject",
    "onDocumentRestored": "FreeCAD.DocumentObject",
    "updateData": "FreeCAD.DocumentObject",
    "attach": "FreeCADGui.ViewProviderDocumentObject",
    "getDisplayModes": "FreeCADGui.ViewProviderDocumentObject",
    "setEdit": "FreeCADGui.ViewProviderDocumentObject",
    "unsetEdit": "FreeCADGui.ViewProviderDocumentObject",
    "doubleClicked": "FreeCADGui.ViewProviderDocumentObject",
    "setupContextMenu": "FreeCADGui.ViewProviderDocumentObject",
}


@dataclass
class Usage:
    """Usage in one addon."""

    calls: Counter[str] = field(default_factory=Counter)
    refs: Counter[str] = field(default_factory=Counter)
    kinds: dict[str, str] = field(default_factory=dict)
    own: set[str] = field(default_factory=set)  # attributes the addon itself adds to core modules
    names: set[str] = field(default_factory=set)  # every attribute, method and imported name
    commands: set[str] = field(default_factory=set)  # commands registered by the addon
    files: int = 0
    failed: int = 0


@dataclass
class ApiStats:
    """Usage of one API across addons."""

    name: str
    kind: str
    calls: int = 0
    refs: int = 0
    addons: list[tuple[str, int, int]] = field(default_factory=list)

    @property
    def top(self) -> tuple[str, float]:
        """Addon with most uses of the API, and its share of the total in percent."""
        name, calls, refs = max(self.addons, key=lambda a: a[1] + a[2])
        return name, 100 * (calls + refs) / (self.calls + self.refs)

    @property
    def deprecated(self) -> list | None:
        return DEPRECATED.get(self.name)

    @property
    def unknown(self) -> bool:
        """Not in the known API: typos, removed or undocumented names."""
        root, dot, _ = self.name.partition(".")
        return bool(dot) and root in INDEX and self.name not in INDEX and not self.deprecated


def canonical(path: str) -> str:
    """The same object can be reached as FreeCAD.Vector, App.Base.Vector, etc."""
    for alias, target in _ALIASES.items():
        if path == alias or path.startswith(f"{alias}."):
            path = target + path[len(alias) :]
            break
    if path not in INDEX and path.startswith("FreeCAD.Base."):
        name = path.removeprefix("FreeCAD.Base.")
        for prefix in ("FreeCAD", "FreeCAD.Units"):
            if f"{prefix}.{name}" in INDEX:
                return f"{prefix}.{name}"
    return path


def is_core(path: str) -> bool:
    root = path.partition(".")[0]
    return root in INDEX or root in _LAYERS


def layer(path: str) -> str:
    if "::" in path or not is_core(path):  # object type or command
        path = re.split("::|_", path)[0]
        if path in _PREFIXES:
            return _PREFIXES[path]
    root, _, rest = path.partition(".")
    if root == "FreeCAD" and rest.partition(".")[0] in _BASE:
        return "Base"
    return _LAYERS.get(root) or root.removesuffix("Gui")


def find_member(cls: str, name: str) -> str | None:
    """Path of the class member, in the class of the hierarchy that defines it."""
    if (path := f"{cls}.{name}") in INDEX:
        return path
    for base in (INDEX.get(cls) or [None, None, []])[2:]:
        for b in base:
            if found := find_member(b, name):
                return found
    return None


# Inferred values are ("sym", path): a module, class or function, ("obj", class): an instance,
# ("fn", path): a function or method of the index, ("text", strings): a list with string literals,
# or None if unknown. A class with a "[]" suffix is a sequence of instances.
Value = tuple[str, str | tuple[str, ...]] | None


def _instance(cls: str | None) -> Value:
    return ("obj", cls) if cls else None


class Scanner:
    """
    Resolves names to FreeCAD API paths with a simple forward type inference.

    shortcut: values are followed inside one file only (assignments, loops, self attributes),
    untyped parameters are unknown and not counted; upgrade to a type checker if that is needed.
    """

    def __init__(self, usage: Usage, local_modules: set[str]) -> None:
        self.usage = usage
        self.local = local_modules

    def scan(self, tree: ast.Module, injected: bool = False) -> None:
        names = {name: ("sym", path) for name, path in _INJECTED.items()} if injected else {}
        self.run(tree.body, names, {})

    def run(self, body: list[ast.stmt], env: dict[str, Value], attrs: dict[str, Value]) -> None:
        # Function bodies run after the enclosing scope is complete, as at runtime
        queue = [(body, env, attrs)]
        while queue:
            body, self.env, self.attrs = queue.pop(0)
            self.pending: list = []
            for stmt in body:
                self.stmt(stmt)
            queue.extend(self.pending)

    # -- recording ------------------------------------------------------------

    def record(self, path: str, kind: str, call: bool) -> None:
        (self.usage.calls if call else self.usage.refs)[path] += 1
        if self.usage.kinds.get(path) in (None, "attribute"):
            self.usage.kinds[path] = kind

    def symbol(self, path: str, call: bool, inner: bool) -> Value:
        path = canonical(path)
        entry = INDEX.get(path)
        if entry:
            if entry[0] == "module":
                return ("sym", path)
            kind, cls = entry[0], entry[1]
            self.record(path, kind, call)
            if kind in ("attribute", "property"):
                return _instance(cls)
            return ("fn" if kind in ("function", "method") else "sym", path)
        name = path.rpartition(".")[2]
        if not inner and (call or not name.startswith("__")):
            # not in the index: only the full dotted path is meaningful
            kind = ("class" if name[:1].isupper() else "function") if call else "attribute"
            self.record(path, kind, call)
        return ("sym", path)

    def load(self, value: Value, call: bool, inner: bool) -> Value:
        """Use of a variable: count it if it is another name for an API."""
        if value and (value[0] == "fn" or value[0] == "sym" and "." in value[1]):
            return self.symbol(value[1], call, inner)
        return value

    def literals(self, name: str, args: list[ast.expr], values: list[Value]) -> Value:
        """Object types and commands passed as strings."""
        texts = []
        for arg, value in zip(args[:2], values):
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                texts.append(arg.value)
            elif value and value[0] == "text":
                texts.extend(value[1])
        if name in ("addObject", "newObject"):
            pattern, kind = _OBJECT_TYPE, "object type"
            texts = texts[:1]
        elif name in ("runCommand", "appendToolbar", "appendMenu", "appendContextMenu"):
            pattern, kind = _COMMAND, "command"
        elif name == "addCommand":
            self.usage.commands.update(texts[:1])
            return None
        else:
            return None
        for text in texts:
            match = pattern.fullmatch(text)
            if match and (match[1] in _PREFIXES or is_core(match[1])):
                self.record(text, kind, False)
                cls = text.replace("::", ".")
                if (INDEX.get(cls) or [None])[0] == "class":
                    return ("obj", cls)
        return None

    # -- expressions ----------------------------------------------------------

    def expr(self, node: ast.AST | None, call: bool = False, inner: bool = False) -> Value:
        """Record the API used by the expression and return its inferred value."""
        match node:
            case None:
                return None
            case ast.Name(id=name):
                return self.load(self.env.get(name), call, inner)
            case ast.Attribute(value=owner, attr=name):
                return self.attribute(node, self.expr(owner, inner=True), name, call, inner)
            case ast.Call(func=func, args=args, keywords=keywords):
                value = self.expr(func, call=True)
                values = [self.expr(arg) for arg in args]
                for kw in keywords:
                    self.expr(kw.value)
                if isinstance(func, ast.Attribute):
                    if created := self.literals(func.attr, args, values):
                        return created
                match value:
                    case ("fn", path):
                        return _instance(INDEX[path][1])
                    case ("sym", path) if path in INDEX and INDEX[path][0] == "class":
                        return _instance(path)
                return None
            case ast.Subscript(value=owner, slice=index):
                value = self.expr(owner)
                self.expr(index)
                if value and value[0] == "obj" and value[1].endswith("[]"):
                    return value if isinstance(index, ast.Slice) else self.item(value)
                return None
            case ast.BinOp(left=left, op=op, right=right):
                a, b = self.expr(left), self.expr(right)
                if a and b and a[0] == b[0] == "text":
                    return ("text", a[1] + b[1])
                return a if a == b and isinstance(op, (ast.Add, ast.Sub)) else None
            case ast.BoolOp(values=values):
                return next((v for v in [self.expr(n) for n in values] if v), None)
            case ast.IfExp(test=test, body=body, orelse=orelse):
                self.expr(test)
                a, b = self.expr(body), self.expr(orelse)
                return a or b
            case ast.NamedExpr(target=target, value=value):
                result = self.expr(value)
                self.bind(target, result)
                return result
            case ast.Lambda(args=args, body=body):
                outer, self.env = self.env, _Scope(self.env, self.params(args))
                self.expr(body)
                self.env = outer
                return None
            case ast.ListComp() | ast.SetComp() | ast.GeneratorExp() | ast.DictComp():
                outer, self.env = self.env, _Scope(self.env, {})
                for gen in node.generators:
                    self.bind(gen.target, self.item(self.expr(gen.iter)))
                    for cond in gen.ifs:
                        self.expr(cond)
                if isinstance(node, ast.DictComp):
                    self.expr(node.key)
                    result = self.expr(node.value) and None
                else:
                    result = self.sequence([self.expr(node.elt)])
                self.env = outer
                return result
            case ast.List(elts=elts) | ast.Tuple(elts=elts):
                values = [self.expr(e) for e in elts]
                texts = [e.value for e in elts if isinstance(e, ast.Constant)]
                texts = tuple(t for t in texts if isinstance(t, str))
                return ("text", texts) if texts else self.sequence(values)
        for child in ast.iter_child_nodes(node):
            self.expr(child)
        return None

    def attribute(self, node: ast.Attribute, owner: Value, name: str, call: bool, inner: bool) -> Value:
        self.usage.names.add(name)
        if isinstance(node.value, ast.Name) and node.value.id == "self" and not owner:
            if name in self.attrs:
                return self.load(self.attrs[name], call, inner)
            owner = self.attrs.get("")  # inherited from a FreeCAD class
            if not owner:
                return None
        match owner:
            case ("sym", path):
                if (INDEX.get(path) or [None])[0] == "class":
                    path = find_member(path, name)
                    return self.symbol(path, call, inner) if path else None
                return self.symbol(f"{path}.{name}", call, inner)
            case ("obj", cls) if not cls.endswith("[]"):
                path = find_member(cls, name)
                if not path and cls == "FreeCADGui.Workbench":  # its actual class at runtime
                    path = find_member("FreeCADGui.PythonWorkbench", name)
                if not path and name == "Shape" and find_member(cls, "ViewObject"):
                    path = "Part.Feature.Shape"  # dynamic property
                if not path and call:  # the object can be of a more specific class
                    path = _BY_NAME.get(name)
                return self.symbol(path, call, inner) if path else None
            case None if call and name in _BY_NAME:
                return self.symbol(_BY_NAME[name], call, inner)
        return None

    @staticmethod
    def item(value: Value) -> Value:
        if value and value[0] == "obj" and value[1].endswith("[]"):
            return ("obj", value[1][:-2])
        return None

    @staticmethod
    def sequence(values: list[Value]) -> Value:
        first = values[0] if values else None
        if first and first[0] == "obj" and all(v == first for v in values):
            return None if first[1].endswith("[]") else ("obj", f"{first[1]}[]")
        return None

    # -- statements -----------------------------------------------------------

    def bind(self, target: ast.expr, value: Value) -> None:
        match target:
            case ast.Name(id=name):
                self.env[name] = value
            case ast.Attribute(value=ast.Name(id="self"), attr=name):
                self.attrs[name] = value
            case ast.Tuple(elts=elts) | ast.List(elts=elts):
                for t in elts:
                    self.bind(t, self.item(value))
            case ast.Starred(value=inner):
                self.bind(inner, None)
            case ast.Attribute(value=ast.Name(id=owner), attr=name):
                base = self.env.get(owner)
                if base and base[0] == "sym" and f"{base[1]}.{name}" not in INDEX:
                    self.usage.own.add(f"{base[1]}.{name}")
                self.expr(target)
            case _:
                self.expr(target)

    def annotation(self, node: ast.expr | None) -> Value:
        """Instance described by a type hint. Hints are not counted as usage."""
        match node:
            case ast.Constant(value=str() as text):
                try:
                    return self.annotation(ast.parse(text, mode="eval").body)
                except SyntaxError:
                    return None
            case ast.BinOp(left=left, right=right):
                return self.annotation(left) or self.annotation(right)
            case ast.Name() | ast.Attribute():
                head, _, rest = ast.unparse(node).partition(".")
                value = self.env.get(head)
                if value and value[0] == "sym":
                    path = value[1] + (f".{rest}" if rest else "")
                    if (INDEX.get(path) or [None])[0] == "class":
                        return ("obj", path)
        return None

    def params(self, args: ast.arguments) -> dict[str, Value]:
        every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
        for default in [*args.defaults, *args.kw_defaults]:
            self.expr(default)
        return {a.arg: self.annotation(a.annotation) for a in every if a}

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for decorator in node.decorator_list:
            self.expr(decorator)
        params = self.params(node.args)
        args = node.args.args
        if len(args) > 1 and args[0].arg == "self" and not params[args[1].arg]:
            params[args[1].arg] = _instance(_CALLBACKS.get(node.name))
        self.env[node.name] = None
        self.usage.names.add(node.name)  # may override a FreeCAD method
        outer = self.env
        while getattr(outer, "is_class", False):  # methods do not see the names of the class body
            outer = outer.outer
        self.pending.append((node.body, _Scope(outer, params), self.attrs))

    def imports(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.partition(".")[0]
                name, path = (a.asname, a.name) if a.asname else (root, root)
                self.env[name] = self.imported(a.name) and ("sym", canonical(path))
        else:
            module = "" if node.level else node.module or ""
            if module == "freecad":
                for a in node.names:
                    path = canonical(f"freecad.{a.name}")
                    self.env[a.asname or a.name] = self.imported(path)
                return
            found = self.imported(module)
            for a in node.names:
                if a.name == "*" and found:
                    for path in INDEX:
                        owner, _, name = path.rpartition(".")
                        if owner == found[1] and not name.startswith("_"):
                            self.env[name] = ("sym", path)
                    continue
                self.usage.names.add(a.name)
                path = canonical(f"{module}.{a.name}")
                self.env[a.asname or a.name] = ("sym", path) if found else None

    def imported(self, module: str) -> Value:
        module = canonical(module)
        root = module.partition(".")[0]
        if not is_core(module) or root in self.local:
            return None
        self.record(module, "module", False)
        return ("sym", module)

    def stmt(self, node: ast.AST) -> None:
        match node:
            case ast.Import() | ast.ImportFrom():
                self.imports(node)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self.function(node)
            case ast.ClassDef():
                for n in [*node.decorator_list, *(k.value for k in node.keywords)]:
                    self.expr(n)
                bases = [self.expr(n) for n in node.bases]
                core = next((v[1] for v in bases if v and v[1] in INDEX), None)
                outer = self.env, self.attrs
                self.env, self.attrs = _Scope(self.env, {}), {"": _instance(core)}
                self.env.is_class = True
                for child in node.body:
                    self.stmt(child)
                self.attrs.update({name: v for name, v in self.env.items() if v})
                self.env, self.attrs = outer
                self.env[node.name] = None
            case ast.Assign(targets=targets, value=value):
                result = self.expr(value)
                empty = isinstance(value, ast.Constant) and value.value is None
                for target in targets:
                    match target:
                        case ast.Name() | ast.Attribute(value=ast.Name(id="self")) if empty:
                            pass  # "X = None" placeholders (optional imports) keep the known type
                        case _:
                            self.bind(target, result)
            case ast.AugAssign(target=target, op=ast.Add(), value=value):
                a, b = self.expr(target), self.expr(value)
                if a and b and a[0] == b[0] == "text":
                    self.bind(target, ("text", a[1] + b[1]))
            case ast.Try():
                for child in [*node.body, *node.orelse]:
                    self.stmt(child)
                known = {name: v for name, v in self.env.items() if v}
                for child in node.handlers:
                    self.stmt(child)
                self.env.update(known)  # fallbacks in "except" do not hide the real API
                for child in node.finalbody:
                    self.stmt(child)
            case ast.AnnAssign(target=target, annotation=hint, value=value):
                self.bind(target, self.expr(value) or self.annotation(hint))
            case ast.For() | ast.AsyncFor():
                self.bind(node.target, self.item(self.expr(node.iter)))
                for child in [*node.body, *node.orelse]:
                    self.stmt(child)
            case ast.withitem(context_expr=context, optional_vars=target):
                self.expr(context)
                if target:
                    self.bind(target, None)
            case ast.expr():
                self.expr(node)
            case _:
                for child in ast.iter_child_nodes(node):
                    self.stmt(child)


class _Scope(dict):
    """Local names over a live view of the enclosing scope."""

    is_class = False

    def __init__(self, outer: dict[str, Value], names: dict[str, Value]) -> None:
        super().__init__(names)
        self.outer = outer

    def get(self, key: str, default: Value = None) -> Value:
        return self[key] if key in self else self.outer.get(key, default)


def scan_source(
    source: str | bytes,
    usage: Usage,
    local_modules: set[str] = frozenset(),
    injected: bool = False,
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # invalid escapes in addon code
        tree = ast.parse(source)
    Scanner(usage, local_modules).scan(tree, injected)


def scan_repo(repo: Path) -> Usage:
    usage = Usage()
    files = [
        p for p in repo.rglob("*") if p.suffix.lower() in (".py", ".fcmacro") and p.is_file()
    ]
    # Addons may ship their own module with the name of a core module. For binary modules only
    # the root of the addon counts: deeper ones are usually stubs or mocks for tests.
    modules = {p.parent if p.name == "__init__.py" else p.with_suffix("") for p in files}
    local = {m.name for m in modules if m.name not in INDEX or m.parent == repo}
    local -= {"FreeCAD", "FreeCADGui"}
    for file in files:
        try:
            injected = file.name in ("Init.py", "InitGui.py") or file.suffix != ".py"
            scan_source(file.read_bytes(), usage, local, injected)
        except (SyntaxError, ValueError, RecursionError, OSError) as e:
            usage.failed += 1
            print(f"API usage: skipped {file}: {type(e).__name__}: {e}")
    usage.files = len(files)
    for counter in (usage.calls, usage.refs):
        for path in list(counter):
            if path in usage.commands or any(path == own or path.startswith(f"{own}.") for own in usage.own):
                del counter[path]
    return usage


def unused(usages: dict[str, Usage]) -> dict[str, list[str]]:
    """Layer -> known APIs whose name is not mentioned by any addon."""
    used = set().union(*(u.names | u.calls.keys() | u.refs.keys() for u in usages.values()))
    layers: dict[str, list[str]] = defaultdict(list)
    for path, entry in sorted(INDEX.items()):
        if entry[0] != "module" and path not in used and path.rpartition(".")[2] not in used:
            layers[layer(path)].append(path)
    return layers


def aggregate(usages: dict[str, Usage]) -> dict[str, list[ApiStats]]:
    """Layer -> APIs, both sorted by number of addons, then calls."""
    stats: dict[str, ApiStats] = {}
    for addon, usage in usages.items():
        for path in usage.calls.keys() | usage.refs.keys():
            calls, refs = usage.calls[path], usage.refs[path]
            kind = usage.kinds[path]
            api = stats.setdefault(path, ApiStats(path, kind))
            if api.kind == "attribute":
                api.kind = kind
            api.calls += calls
            api.refs += refs
            api.addons.append((addon, calls, refs))
    layers: dict[str, list[ApiStats]] = defaultdict(list)
    for api in stats.values():
        api.addons.sort(key=lambda a: (-a[1], -a[2], a[0].lower()))
        layers[layer(api.name)].append(api)
    for apis in layers.values():
        apis.sort(key=lambda a: (-len(a.addons), -a.calls, a.name))
    return layers


if __name__ == "__main__":  # self-check
    check = Usage()
    scan_source(
        """
import FreeCAD as App, Part
from FreeCAD import Base
try:
    import FreeCADGui as Gui
except ImportError:
    Gui = None
doc = App.ActiveDocument
box = doc.addObject("Part::Box", "Box")
def f(untyped):
    for face in box.Shape.Faces:
        face.normalAt(0, 0).cross(Base.Vector(1, 0, 0))
    untyped.addProperty("a").cut(1)
class Proxy:
    def execute(self, obj):
        obj.recompute()
Gui.Selection.getSelection()[0].Name
Gui.addCommand("Part_Mine", None)
Gui.runCommand("Part_Mine")
Gui.runCommand("Std_New")
App.Console.PrintVarning("x")
""",
        check,
    )
    assert check.calls == {
        "FreeCAD.Document.addObject": 1,
        "Part.Face.normalAt": 1,
        "FreeCAD.Vector.cross": 1,
        "FreeCAD.Vector": 1,
        "FreeCAD.DocumentObject.addProperty": 1,
        "FreeCAD.DocumentObject.recompute": 1,
        "FreeCADGui.Selection.getSelection": 1,
        "FreeCADGui.addCommand": 1,
        "FreeCADGui.runCommand": 2,
        "FreeCAD.Console.PrintVarning": 1,
    }, check.calls
    more = Usage()
    scan_source(
        """
import FreeCAD
from freecad import gui
from Part import *
from FreeCAD import Vector
try:
    translate = FreeCAD.Qt.translate
except AttributeError:
    def translate(context, text): return text
translate("a", "b")
translate("a", "c")
makeBox(1, 1, 1)
FreeCAD.mine = None
FreeCAD.mine.go()
class A(gui.Workbench):
    menu = ["Part_Box"]
    def Vector(self):
        self.tools = ["Std_New"] + ["Std_Open"]
        self.tools += ["Std_Save"]
        self.appendToolbar("x", self.tools)
        self.appendMenu("x", self.menu)
        return Vector(1, 2, 3)
""",
        more,
    )
    assert more.calls["FreeCAD.Qt.translate"] == 2, more.calls
    assert more.calls["Part.makeBox"] == more.calls["FreeCAD.Vector"] == 1, more.calls
    assert more.refs["FreeCADGui.Workbench"] == 1
    assert "FreeCAD.mine" in more.own
    assert all(more.refs[c] == 1 for c in ("Std_New", "Std_Open", "Std_Save", "Part_Box"))
    assert check.refs["Part::Box"] == check.refs["Std_New"] == 1
    assert check.commands == {"Part_Mine"}
    found = {a.name: a for apis in aggregate({"x": check}).values() for a in apis}
    assert [n for n, a in found.items() if a.unknown] == ["FreeCAD.Console.PrintVarning"]
    assert found["FreeCAD.Vector"].top == ("x", 100)
    assert DEPRECATED["Draft.makeWire"][2] == "Draft.make_wire()"
    assert [layer(n) for n in ("Part::Box", "Std_New", "_PartDesign")] == ["Part", "Gui", "PartDesign"]
    assert check.refs["FreeCAD.ActiveDocument"] == 1
    assert check.refs["Part.Feature.Shape"] == 1
    assert (layer("FreeCAD.Vector.x"), layer("FreeCADGui.X"), layer("PartGui")) == ("Base", "Gui", "Part")
    print("ok")
