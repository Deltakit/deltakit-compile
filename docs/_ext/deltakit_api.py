# (c) Copyright Riverlane 2025-2026. All rights reserved.
"""Sphinx extension that builds the deltakit-compile API reference.

Every public module of ``deltakit_compile`` gets a page, and so does every public class and
function. An object re-exported by several modules is documented once, in the module users import
it from, and linked from the others. Objects re-exported from other packages, such as the xDSL
dialects the compiler extends, are linked rather than copied.

A class page documents the public methods and attributes the class defines, then those it inherits
from our own base classes, then those it inherits from its *first-level* xDSL bases: the first xDSL
class met on each path up the bases, such as ``IRDLOperation`` or ``ModulePass``. What xDSL defines
higher up, on ``Operation`` or ``Attribute`` say, is left to the xDSL documentation, which each base
class name links to.

Operations and attributes also get a table of their IRDL definition. Their fields appear there
rather than as members, because xDSL replaces each field with an accessor that has no docstring of
its own.

Python names are long, so the pages are laid out to fit them: a signature too long for one line
puts each parameter on a line of its own, and a dotted page title wraps after its dots.
"""

from __future__ import annotations

import ast
import dataclasses
import functools
import importlib
import importlib.util
import inspect
import pkgutil
import re
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from sphinx import addnodes
from sphinx.domains import python
from sphinx.ext.napoleon.docstring import GoogleDocstring
from sphinx.pycode import ModuleAnalyzer
from sphinx.util.docutils import SphinxDirective
from sphinx.util.parsing import nested_parse_to_nodes
from xdsl.dialects.builtin import ArrayOfConstraint, IntAttrConstraint
from xdsl.ir import ParametrizedAttribute
from xdsl.irdl import (
    AllOf,
    AnyAttr,
    AnyOf,
    AttrConstraint,
    AttrOrPropDef,
    AttributeDef,
    AttrConstraint,
    AttributeDef,
    AttrOrPropDef,
    BaseAttr,
    EqAttrConstraint,
    IntConstraint,
    IRDLOperation,
    IntConstraint,
    OpDef,
    OperandDef,
    OperandOrResultDef,
    OpDef,
    OperandDef,
    OperandOrResultDef,
    OptionalDef,
    ParamAttrConstraint,
    ParamAttrDef,
    ParamDef,
    PropertyDef,
    RangeConstraint,
    RegionDef,
    ResultDef,
    SuccessorDef,
    VariadicDef,
    ParamDef,
    PropertyDef,
    RangeConstraint,
    RegionDef,
    ResultDef,
    SuccessorDef,
)
from xdsl.utils.runtime_final import is_runtime_final

if TYPE_CHECKING:
    from types import ModuleType

    from docutils.nodes import Node, document
    from sphinx.application import Sphinx
    from sphinx.config import Config

PACKAGE = "deltakit_compile"

# Class variables of operations and attributes that the IRDL table already shows.
IRDL_MACHINERY = frozenset(
    {"name", "traits", "assembly_format", "custom_directives", "irdl_options"}
)


def _origin(obj: object) -> str:
    return (getattr(obj, "__module__", None) or "").split(".")[0]


def _is_private(dotted_name: str) -> bool:
    return any(part.startswith("_") for part in dotted_name.split("."))


# -- Modules ---------------------------------------------------------------------------------------


def _public_modules() -> list[ModuleType]:
    root = importlib.import_module(PACKAGE)
    names = [info.name for info in pkgutil.walk_packages(root.__path__, f"{PACKAGE}.")]
    return [root, *(importlib.import_module(n) for n in names if not _is_private(n))]


def _exports(module: ModuleType) -> dict[str, Any]:
    """What ``module`` offers: its ``__all__`` or, without one, what it defines itself."""
    if hasattr(module, "__all__"):
        return {name: getattr(module, name) for name in module.__all__}
    try:
        attr_docs = ModuleAnalyzer.for_module(module.__name__).find_attr_docs()
    except Exception:  # A module without source just has no documented data.
        attr_docs = {}
    documented_data = {name for namespace, name in attr_docs if not namespace}
    return {
        name: obj
        for name, obj in vars(module).items()
        if not name.startswith("_")
        and (
            name in documented_data
            or (
                (inspect.isclass(obj) or inspect.isfunction(obj))
                and obj.__module__ == module.__name__
            )
        )
    }


def _import_sources(module: ModuleType) -> dict[str, str]:
    """The full name each ``from ... import`` at the top of ``module`` binds a name to."""
    try:
        tree = ast.parse(inspect.getsource(module))
    except (OSError, TypeError):
        return {}
    sources = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            source = importlib.util.resolve_name(relative, module.__package__)
            for alias in node.names:
                sources[alias.asname or alias.name] = f"{source}.{alias.name}"
    return sources


def _inventory() -> dict[str, dict[str, list[str]]]:
    """For each public module, what its page documents and what it links to."""
    modules = _public_modules()
    exports = {module.__name__: _exports(module) for module in modules}
    imported = {module.__name__: _import_sources(module) for module in modules}
    is_package = {module.__name__: hasattr(module, "__path__") for module in modules}

    # A class or function exported from several modules is documented in its defining module if
    # that is public, and otherwise in a re-exporting module, preferring modules to packages:
    # ``CircuitBuilder`` is defined in a private module that ``frontend.common`` gathers from, and
    # is documented in ``frontend.circuit``, which re-exports it.
    exporters: dict[int, list[str]] = defaultdict(list)
    for module_name, names in exports.items():
        for obj in names.values():
            exporters[id(obj)].append(module_name)

    def home(obj: object) -> str:
        candidates = exporters[id(obj)]
        if obj.__module__ in candidates:
            return obj.__module__
        return min(candidates, key=lambda m: (is_package[m], m.count("."), m))

    inventory = {}
    for module_name, names in exports.items():
        entry: dict[str, list[str]] = {
            "modules": [m for m in exports if m.rpartition(".")[0] == module_name],
            "classes": [],
            "functions": [],
            "data": [],
            "links": [],
        }
        for name, obj in names.items():
            # Link what comes from another package under the name the module imports it by:
            # ``deltakit_stim.Circuit`` rather than the private module that defines it.
            source = imported[module_name].get(name, "")
            if source and source.split(".")[0] != PACKAGE:
                entry["links"].append(source)
            elif not (inspect.isclass(obj) or inspect.isfunction(obj)):
                entry["data"].append(name)
            elif _origin(obj) != PACKAGE:
                entry["links"].append(f"{obj.__module__}.{obj.__qualname__}")
            elif home(obj) != module_name:
                entry["links"].append(f"{home(obj)}.{name}")
            else:
                entry["classes" if inspect.isclass(obj) else "functions"].append(name)
        inventory[module_name] = entry
    return inventory


def _add_inventory(_app: Sphinx, config: Config) -> None:
    config.autosummary_context = {**config.autosummary_context, "api_modules": _inventory()}


# -- Classes ---------------------------------------------------------------------------------------


def first_xdsl_bases(cls: type) -> list[type]:
    """The xDSL classes reached first on every path up from ``cls`` through our own classes."""
    found: list[type] = []
    pending, seen = list(cls.__bases__), set()
    while pending:
        base = pending.pop(0)
        if base in seen:
            continue
        seen.add(base)
        if _origin(base) == "xdsl":
            found.append(base)
        elif _origin(base) == PACKAGE:
            pending.extend(base.__bases__)
    return found


def _injected_by_xdsl(value: object) -> bool:
    """Whether ``value`` is a method xDSL's decorators wrote onto our class, such as ``parse``."""
    func = getattr(value, "__func__", value)
    return inspect.isfunction(func) and _origin(func) == "xdsl"


def _defined_names(owner: type) -> list[str]:
    """Public names ``owner`` itself defines, in definition order."""
    try:
        annotations = list(inspect.get_annotations(owner))
    except Exception:  # Unresolvable annotations only hide annotation-only names.
        annotations = []
    names = dict.fromkeys([*annotations, *vars(owner)])
    # The keys of a ``TypedDict`` need not be identifiers, and autodoc cannot document those.
    return [
        name
        for name in names
        if name.isidentifier()
        and not name.startswith("_")
        and not (_origin(owner) == PACKAGE and _injected_by_xdsl(vars(owner).get(name)))
    ]


def _irdl_accessors(cls: type) -> set[str]:
    """Names of the accessors xDSL writes onto an operation or attribute for its fields."""
    names = {name for name, _, _ in _irdl_fields(cls)}
    return names | set(getattr(_irdl_definition(cls), "accessor_names", ()))


def _documented_in_docstring(cls: type, config: Config) -> set[str]:
    """Attributes the class docstring's ``Attributes:`` section already documents."""
    lines = GoogleDocstring(inspect.getdoc(cls) or "", config, what="class").lines()
    return {m.group(1) for line in lines if (m := re.match(r"\.\. attribute:: (\S+)", line))}


def _directive_for(owner: type, name: str) -> str:
    value = vars(owner).get(name)
    if inspect.isfunction(value) or isinstance(value, classmethod | staticmethod):
        return "automethod"
    if isinstance(value, property | functools.cached_property):
        return "autoproperty"
    return "autoattribute"


def _member_groups(cls: type, config: Config) -> list[tuple[type, list[tuple[str, str]]]]:
    """Members to document, grouped by the class that defines them, nearest class first."""
    cut = first_xdsl_bases(cls)
    owners = [c for c in cls.__mro__ if _origin(c) == PACKAGE or c in cut]
    hidden = _documented_in_docstring(cls, config) | _irdl_accessors(cls)
    if issubclass(cls, IRDLOperation | ParametrizedAttribute):
        hidden |= IRDL_MACHINERY

    groups: dict[type, list[tuple[str, str]]] = {owner: [] for owner in owners}
    resolved: set[str] = set()
    # Walk the whole MRO so a name resolves to the class Python would take it from, even when that
    # class is above the first xDSL level and the name is therefore not shown.
    for owner in cls.__mro__:
        for name in _defined_names(owner):
            if name in resolved:
                continue
            resolved.add(name)
            if owner in groups and name not in hidden:
                groups[owner].append((name, _directive_for(owner, name)))
    return [(owner, members) for owner, members in groups.items() if members]


class ApiClass(SphinxDirective):
    """Document a class, its own public members and those of its first-level xDSL bases."""

    required_arguments = 1

    def run(self) -> list[Node]:
        full_name = self.arguments[0]
        module_name, _, name = full_name.rpartition(".")
        cls = getattr(importlib.import_module(module_name), name)

        lines = [f".. autoclass:: {full_name}", "   :show-inheritance:", ""]
        for owner, members in _member_groups(cls, self.config):
            if owner is not cls:
                origin = f"{owner.__module__}.{owner.__qualname__}"
                lines += [f"   .. rubric:: Inherited from :py:class:`{origin}`", ""]
            for member, directive in members:
                lines += [f"   .. {directive}:: {full_name}.{member}", ""]
        return nested_parse_to_nodes(self.state, "\n".join(lines))


# -- IRDL definitions ------------------------------------------------------------------------------


# The definition of a field of an operation, or of a parameter of an attribute.
IRDLField = OperandOrResultDef | AttrOrPropDef | RegionDef | SuccessorDef | ParamDef


def _irdl_definition(cls: type) -> OpDef | ParamAttrDef | None:
    """The IRDL definition of an operation or attribute, or ``None`` for anything else.

    Only the classes that ``irdl_op_definition`` or ``irdl_attr_definition`` define have one. On
    any other subclass of ``IRDLOperation`` or ``ParametrizedAttribute``, such as an abstract base
    class, ``get_irdl_definition`` returns ``None`` despite its type hint.
    """
    if issubclass(cls, IRDLOperation | ParametrizedAttribute):
        return cls.get_irdl_definition()
    return None


def _field_kind(field: IRDLField, noun: str) -> str:
    # An optional field is also variadic: it holds zero or one value.
    if isinstance(field, OptionalDef):
        return f"optional {noun}"
    if isinstance(field, VariadicDef):
        return f"variadic {noun}"
    return noun


def _irdl_fields(cls: type) -> list[tuple[str, str, IRDLField]]:
    """The name, kind and definition of each field of an operation or attribute."""
    definition = _irdl_definition(cls)
    if definition is None:
        return []
    if isinstance(definition, ParamAttrDef):
        return [(name, "parameter", param) for name, param in definition.parameters]

    fields: list[tuple[str, str, IRDLField]] = []
    for name, operand in definition.operands:
        fields.append((name, _field_kind(operand, "operand"), operand))
    for name, result in definition.results:
        fields.append((name, _field_kind(result, "result"), result))
    for name, prop in definition.properties.items():
        fields.append((name, _field_kind(prop, "property"), prop))
    for name, attr in definition.attributes.items():
        fields.append((name, _field_kind(attr, "attribute"), attr))
    for name, region in definition.regions:
        fields.append((name, _field_kind(region, "region"), region))
    for name, successor in definition.successors:
        fields.append((name, _field_kind(successor, "successor"), successor))
    return fields


def _constraint(
    constraint: AttrConstraint | RangeConstraint | IntConstraint, *, in_intersection: bool = False
) -> str:
    """A constraint as the type it allows, such as ``QubitType | QubitRegType``.

    Constraints that narrow another one, by a length, a variable shared between fields or the
    message of the error they raise, show as the constraint they narrow. The field's kind already
    says whether it holds one value or several. Any other constraint shows as its class name.
    """
    match constraint:
        case BaseAttr():
            text = constraint.attr.__name__
        case EqAttrConstraint():
            # Name an attribute without parameters by its class, ``QubitType``, rather than as IR.
            attr = constraint.attr
            text = type(attr).__name__ if getattr(attr, "parameters", None) == () else str(attr)
        case AnyAttr():
            text = "Attribute"
        case AnyOf():
            # Options that differ only in how they narrow a constraint show the same.
            options = dict.fromkeys(_constraint(c) for c in constraint.attr_constrs)
            text = " | ".join(options)
            text = f"({text})" if in_intersection and len(options) > 1 else text
        case AllOf():
            parts = (_constraint(c, in_intersection=True) for c in constraint.attr_constrs)
            text = " & ".join(dict.fromkeys(parts))
        case ParamAttrConstraint():
            params = constraint.param_constrs
            shown = (
                ""
                if all(isinstance(c, AnyAttr) for c in params)
                else f"[{', '.join(map(_constraint, params))}]"
            )
            text = constraint.base_attr.__name__ + shown
        case ArrayOfConstraint():
            text = f"ArrayAttr[{_constraint(constraint.elem_range_constraint)}]"
        case IntAttrConstraint():
            text = "IntAttr"
        case _:
            wrapped = getattr(constraint, "constr", None) or getattr(constraint, "constraint", None)
            text = (
                type(constraint).__name__
                if wrapped is None
                else _constraint(wrapped, in_intersection=in_intersection)
            )
    return text


def _irdl_lines(cls: type) -> list[str]:
    definition = _irdl_definition(cls)
    if definition is None:
        return []
    if isinstance(definition, OpDef):
        header = [f":Operation name: ``{definition.name}``"]
        if definition.assembly_format:
            header.append(f":Assembly format: ``{' '.join(definition.assembly_format.split())}``")
        # xDSL keeps the traits in a set: sort them, so every build lists them in the same order.
        trait_names = sorted(type(trait).__name__ for trait in definition.traits)
        if traits := ", ".join(f"``{name}``" for name in trait_names):
            header.append(f":Traits: {traits}")
    else:
        header = [f":Attribute name: ``{definition.name}``"]

    lines = ["", ".. rubric:: IRDL definition", "", *header, ""]
    if rows := _irdl_fields(cls):
        lines += [
            ".. list-table::",
            "   :header-rows: 1",
            "   :widths: 20 20 60",
            "",
            "   * - Field",
            "     - Kind",
            "     - Constraint",
        ]
        for name, kind, field in rows:
            # A region is constrained by the arguments of its entry block. A successor is not.
            constraint: AttrConstraint | RangeConstraint | None = None
            if isinstance(field, RegionDef):
                constraint = field.entry_args
            elif isinstance(field, OperandDef | ResultDef | AttributeDef | PropertyDef | ParamDef):
                constraint = field.constr
            shown = f"``{_constraint(constraint)}``" if constraint is not None else ""
            lines += [f"   * - ``{name}``", f"     - {kind}", f"     - {shown}"]
    return lines


def _append_irdl(
    _app: Sphinx, what: str, _name: str, obj: object, _options: object, lines: list[str]
) -> None:
    """Add the IRDL definition of an operation or attribute to the end of its docstring.

    Sphinx calls this on its ``autodoc-process-docstring`` event, once for each object autodoc
    documents, with the object's docstring as lines of reStructuredText. Autodoc then shows
    ``lines`` as the body of the object's entry, so what this appends shows under the class
    description and above its members.

    Args:
        _app: The Sphinx application. Unused.
        what: The kind of object documented, such as ``"class"`` or ``"method"``.
        _name: The full dotted name of the object. Unused.
        obj: The object documented.
        _options: The options given to the autodoc directive. Unused.
        lines: The lines of the processed docstring, which this changes in place.
    """
    if what == "class" and inspect.isclass(obj):
        lines.extend(_irdl_lines(obj))


# -- Signatures ------------------------------------------------------------------------------------

# The longest signature, in characters as shown, that fits on one line of a class member.
SIGNATURE_LINE_LENGTH = 58


def _call_of(factory: object) -> str:
    name = getattr(factory, "__qualname__", "")
    return f"{name}()" if all(part.isidentifier() for part in name.split(".")) else "..."


def _show_default_factories(what: str, obj: object, signature: str) -> str:
    """Show a dataclass field's default factory as the call that makes the default, ``list()``.

    Python shows such a default as ``<factory>``.
    """
    if what != "class" or not dataclasses.is_dataclass(obj):
        return signature
    calls = iter(
        [
            _call_of(field.default_factory)
            for field in dataclasses.fields(obj)
            if field.init and field.default_factory is not dataclasses.MISSING
        ]
    )
    return re.sub("<factory>", lambda _: next(calls, "..."), signature)


# The start of an ``Annotated`` type, as autodoc writes it.
ANNOTATED = re.compile(r"(?:~?typing(?:_extensions)?\.)?Annotated\[")


def _hide_annotated_metadata(annotation: str) -> str:
    """Show ``Annotated[T, metadata]`` as ``T``.

    Autodoc writes metadata such as typer's ``ArgumentInfo`` as its ``repr``, ``<... object at
    0x...>``, which changes from one build to the next.
    """
    while match := ANNOTATED.search(annotation):
        depth, type_end = 0, None
        for end in range(match.end(), len(annotation)):
            if annotation[end] in "[(":
                depth += 1
            elif annotation[end] in "])" and depth:
                depth -= 1
            elif annotation[end] in "])":
                break
            elif annotation[end] == "," and not depth and type_end is None:
                type_end = end
        else:
            return annotation  # Unbalanced brackets: leave the annotation as it is.
        shown = annotation[match.end() : type_end or end].strip()
        annotation = annotation[: match.start()] + shown + annotation[end + 1 :]
    return annotation


def _clean_signature(
    _app: Sphinx,
    what: str,
    _name: str,
    obj: object,
    _options: object,
    signature: str | None,
    return_annotation: str | None,
) -> tuple[str, str | None] | None:
    """Make a signature valid Python, so that Sphinx can parse it.

    Sphinx shows a signature it cannot parse as plain text, without links, colours or line breaks.
    """
    if not signature:
        return None
    signature = _hide_annotated_metadata(_show_default_factories(what, obj, signature))
    return signature, return_annotation and _hide_annotated_metadata(return_annotation)


class PyAttribute(python.PyAttribute):
    """Show an attribute's ``Annotated`` type as the type it annotates, as signatures do.

    Autodoc gives an attribute's type to this directive, and has no event to change it on the way.
    """

    def handle_signature(self, sig: str, signode: addnodes.desc_signature) -> tuple[str, str]:
        if "type" in self.options:
            self.options["type"] = _hide_annotated_metadata(self.options["type"])
        return super().handle_signature(sig, signode)


def _split_long_signatures(_app: Sphinx, doctree: document, _docname: str) -> None:
    """Put each parameter of a signature too long for one line on a line of its own.

    Sphinx's ``maximum_signature_line_length`` measures a signature as autodoc writes it, with
    every annotation fully qualified, so it also splits short signatures. Measure it as shown.
    """
    for signature in doctree.findall(addnodes.desc_signature):
        too_long = len(signature.astext()) > SIGNATURE_LINE_LENGTH
        for parameters in signature.findall(addnodes.desc_parameterlist):
            parameters["multi_line_parameter_list"] = too_long


# -- Page titles -----------------------------------------------------------------------------------

# The title of an API page: a dotted name, followed by the theme's link to the heading.
DOTTED_TITLE = re.compile(r"<h1>([\w.]+\.[\w.]+)(<a class=\"headerlink\")")


def _break_after_dots(
    _app: Sphinx, _pagename: str, _templatename: str, context: dict[str, Any], _doctree: object
) -> None:
    """Let a dotted page title wrap after its dots, rather than overflow or break mid-name."""
    if "body" in context:
        context["body"] = DOTTED_TITLE.sub(
            lambda m: f"<h1>{m[1].replace('.', '.<wbr>')}{m[2]}", context["body"], count=1
        )


def setup(app: Sphinx) -> dict[str, Any]:
    """Register the extension with Sphinx."""
    app.connect("config-inited", _add_inventory)
    app.connect("autodoc-process-docstring", _append_irdl)
    app.connect("autodoc-process-signature", _clean_signature)
    app.connect("doctree-resolved", _split_long_signatures)
    app.connect("html-page-context", _break_after_dots)
    app.add_directive("api-class", ApiClass)
    app.add_directive_to_domain("py", "attribute", PyAttribute, override=True)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
