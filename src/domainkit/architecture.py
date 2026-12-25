"""Enforce the dependency rules of a domain-driven package layout.

Each domain package has four layers; dependencies point inward only::

    api  ->  infrastructure  ->  application  ->  domain

A layer is a package (``domain/``, ``application/``, ...) or, in the simple
layout ``startdomain`` writes by default, one module: ``domain.py`` (the
domain layer), ``controllers.py`` (application), ``models.py``
(infrastructure), and ``routes.py`` (api). The same rules hold either way.

- ``domain``: the standard library, ``domainkit.ddd``, ``domainkit.clock``,
  ``domainkit.money``, ``domainkit.i18n.lazy`` (to mark its texts for
  translation), and its own domain layer. No frameworks, no I/O, no
  settings.
- ``application``: no ``infrastructure`` or ``api`` code, no web or
  database libraries, and no outgoing calls (``domainkit.outbound``); it
  reaches storage and other services through ports.
- ``infrastructure``: no ``api`` code and no web libraries. It calls other
  services through ``domainkit.outbound`` (the outgoing HTTP client):
  calling another service is what an adapter does. Of ``domainkit.http``
  it may import the checks and storing of uploads (``domainkit.http.uploads``),
  which a file gateway runs on what its route hands it, typed as
  ``Upload`` rather than Starlette's ``UploadFile`` (ADR 0177); and the
  problems a route raises (``domainkit.http.problems``: ``APIError``,
  ``FieldError``), so a file gateway refuses a file with the code a route
  would (ADR 0182), and only the names its ``__all__`` lists. The rest of
  ``domainkit.http.errors``, which builds responses, stays out.
- Another domain may be used only through its ``application`` layer or its
  ``domain.events`` (bounded contexts stay decoupled).

``python manage.py check`` and the test suite run these rules for every
installed domain. The tables below are the defaults; a project extends them
with the ``ARCHITECTURE`` setting (``LayerRules.extend``): packages its domain
layers may import, such as a shared kernel, libraries a layer must not use,
layers of its own, and modules of its own that are a built-in layer, as
``gateways.py`` the infrastructure layer.
"""

import ast
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Self

from domainkit.conf.global_settings import LAYER_MODULES as LAYER_MODULES
from domainkit.conf.global_settings import LAYERS as LAYERS

if TYPE_CHECKING:
    from domainkit.conf.global_settings import ArchitectureConfig

__all__ = [
    "ALLOWED_MODULES",
    "FORBIDDEN_LAYERS",
    "FORBIDDEN_LIBRARIES",
    "LAYER_MODULES",
    "PUBLIC_SURFACE",
    "LayerRules",
    "Violation",
    "check_domain",
    "check_domains",
    "layer_warnings",
]

DOMAIN_ALLOWED_PREFIXES: Final = (
    "domainkit.ddd",
    "domainkit.clock",
    "domainkit.money",
    "domainkit.i18n.lazy",
)
"""Non-stdlib modules a domain layer may import (besides its own layer)."""

FORBIDDEN_LIBRARIES: Final = {
    "application": (
        "fastapi",
        "starlette",
        "sqlalchemy",
        "alembic",
        "redis",
        "domainkit.db",
        "domainkit.http",
        "domainkit.outbound",
    ),
    "infrastructure": ("fastapi", "starlette", "domainkit.http"),
}
"""Libraries each layer must not import."""

ALLOWED_MODULES: Final = {
    "infrastructure": (
        "domainkit.outbound.client",
        "domainkit.http.uploads",
        "domainkit.http.problems",
    )
}
"""Modules a layer may import although a library it must not use holds them.

An entry lifts only a library entry less specific than itself: a project
that forbids ``domainkit.outbound.client`` by name forbids it. No default
rule names ``domainkit.outbound`` for the infrastructure layer; the
exception lifts the client from a project's rule on all of ``domainkit``
(ADR 0195). 3.0 removed the client's 2.8 path, ``domainkit.http.client``,
and its exception with it.
"""

MOVED: Final = MappingProxyType(
    {
        "domainkit.http.client": "domainkit.outbound.client",
        "domainkit.http.guard": "domainkit.outbound.guard",
    }
)
"""Modules that left ``domainkit.http`` in 2.9, by their 2.8 path (ADR 0195).

A project's rule that names an old path, or a package that held it, names
the new one too: it keeps applying to the same code. 3.0 removed the old
paths; a rule that names one still holds the code it held, and
``check`` names the new path when code still imports an old one.
"""

_PUBLIC_ONLY: Final = (
    "domainkit.http.uploads",
    "domainkit.http.problems",
)
"""Allowed modules a layer may import only the names of their ``__all__`` from.

``from domainkit.http.problems import HTTPException`` would pass otherwise:
the rules read names, and a module holds every name it imports. The 2.7
module ``uploads`` is held to it since 3.0: 2.9 to 2.x warned of the
rest (``architecture.W001``, ADR 0182, ADR 0188), such as Starlette's
``UploadFile`` and ``StreamingResponse``.
"""

_SERVING: Final = MappingProxyType({"domainkit.http.uploads": frozenset({"serve"})})
"""Names of an allowed module's ``__all__`` that answer a request with a response.

A route answers; a gateway hands it what to answer with. Refused since
3.0, warned of before.
"""

FORBIDDEN_LAYERS: Final = {
    "application": ("infrastructure", "api"),
    "infrastructure": ("api",),
}
"""Layers of the same domain that each layer must not import."""

PUBLIC_SURFACE: Final = ("application", "domain.events", "controllers")
"""Parts of a domain that other domains may import."""

FRAMEWORK_PACKAGES: Final = ("domainkit",)
"""Installed framework apps (``domainkit.contrib.*``) are services, not domains:
they are neither checked nor protected by the cross-domain rule."""


def _frozen(table: Mapping[str, Iterable[str]]) -> Mapping[str, tuple[str, ...]]:
    """A read-only copy of ``table`` with tuple values."""
    return MappingProxyType({key: tuple(value) for key, value in table.items()})


@dataclass(frozen=True, slots=True)
class LayerRules:
    """The rules one check applies; the defaults are the tables above.

    Projects do not build these by hand: ``ARCHITECTURE`` extends the
    defaults (``project_rules``), and only extends them, so every rule the
    framework states still holds. The defaults are read from the tables
    when the rules are made, so a project that replaced a table before
    0.9.2 still has its way.
    """

    layers: tuple[str, ...] = field(default_factory=lambda: LAYERS)
    """Layer packages a domain may have, innermost first."""
    domain_allowed: tuple[str, ...] = field(
        default_factory=lambda: DOMAIN_ALLOWED_PREFIXES
    )
    """Non-stdlib modules a domain layer may import (besides its own layer)."""
    forbidden_libraries: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: _frozen(FORBIDDEN_LIBRARIES)
    )
    """Libraries each layer must not import."""
    allowed_modules: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: _frozen(ALLOWED_MODULES)
    )
    """Modules each layer may import although a forbidden library holds them."""
    forbidden_layers: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: _frozen(FORBIDDEN_LAYERS)
    )
    """Layers of the same domain that each layer must not import."""
    public_surface: tuple[str, ...] = field(default_factory=lambda: PUBLIC_SURFACE)
    """Parts of a domain that other domains may import."""
    layer_modules: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType(dict(LAYER_MODULES))
    )
    """Modules of a domain that are a layer, and the layer each one is (since 2.10)."""

    def extend(
        self,
        *,
        layers: Iterable[str] = (),
        domain_allowed: Iterable[str] = (),
        forbidden_libraries: Mapping[str, Iterable[str]] | None = None,
        forbidden_layers: Mapping[str, Iterable[str]] | None = None,
        public_surface: Iterable[str] = (),
        layer_modules: Mapping[str, str] | None = None,
    ) -> Self:
        """These rules with more entries; nothing already here is removed.

        Nothing extends ``allowed_modules``: a project adds rules, never
        exceptions to them. A library entry that names a module's path of
        2.8 (``domainkit.http.client``), or a package that held it
        (``domainkit.http``), names its 2.9 home too (``MOVED``), where the
        entry kept a layer from the old path. A module ``layer_modules``
        names is that layer, with its rules and their exceptions; one named
        here already keeps its layer.
        """
        more = {
            layer: (*entries, *self._moved(layer, entries))
            for layer, entries in (forbidden_libraries or {}).items()
        }
        return type(self)(
            layers=_merged(self.layers, layers),
            domain_allowed=_merged(self.domain_allowed, domain_allowed),
            forbidden_libraries=_merged_table(self.forbidden_libraries, more),
            allowed_modules=self.allowed_modules,
            forbidden_layers=_merged_table(
                self.forbidden_layers, forbidden_layers or {}
            ),
            public_surface=_merged(self.public_surface, public_surface),
            layer_modules=MappingProxyType(
                {**(layer_modules or {}), **self.layer_modules}
            ),
        )

    def _moved(self, layer: str, entries: Iterable[str]) -> Iterator[str]:
        """The 2.9 homes of what ``entries`` forbade ``layer`` at a path of 2.8.

        Under the default exceptions: a project's ``domainkit.http`` entry
        for the infrastructure layer left the client to it in 2.8, as the
        exception for ``domainkit.http.client`` lifted it, and leaves
        ``domainkit.outbound.client`` to it now, whose exception stands
        for the old one since 3.0 removed the old path. An entry these rules hold
        already for the layer adds nothing: a project that repeats a default
        rule asks for no more than the default.
        """
        held = self.forbidden_libraries.get(layer, ())
        for entry in entries:
            if entry in held:
                continue
            for old, new in MOVED.items():
                if _within(entry, (old,)):
                    yield new + entry.removeprefix(old)
                elif _within(old, (entry,)):
                    exception = _closest(new, self.allowed_modules.get(layer, ()))
                    if exception is None or len(exception) <= len(entry):
                        yield new

    @classmethod
    def from_config(cls, config: "ArchitectureConfig") -> Self:
        """The default rules extended by an ``ARCHITECTURE`` setting."""
        return cls().extend(
            layers=config.EXTRA_LAYERS,
            domain_allowed=config.DOMAIN_ALLOWED,
            forbidden_libraries=config.FORBIDDEN_LIBRARIES,
            forbidden_layers=config.FORBIDDEN_LAYERS,
            public_surface=config.PUBLIC_SURFACE,
            layer_modules=config.LAYER_MODULES,
        )


def project_rules() -> LayerRules:
    """The rules of the loaded settings' ``ARCHITECTURE``, or the defaults.

    Without a settings module (a script, a test of the rules themselves) the
    defaults apply.
    """
    from domainkit.conf import settings  # Read only when the rules are asked for.
    from domainkit.exceptions import ImproperlyConfigured

    try:
        config: ArchitectureConfig = settings.ARCHITECTURE
    except ImproperlyConfigured:
        return LayerRules()
    return LayerRules.from_config(config)


def _merged(first: Iterable[str], more: Iterable[str]) -> tuple[str, ...]:
    """``first`` then the new entries of ``more``, each once, in order."""
    return tuple(dict.fromkeys((*first, *more)))


def _merged_table(
    first: Mapping[str, Iterable[str]], more: Mapping[str, Iterable[str]]
) -> Mapping[str, tuple[str, ...]]:
    """``first`` with the entries of ``more`` added, key by key."""
    keys = dict.fromkeys((*first, *more))
    return _frozen(
        {key: _merged(first.get(key, ()), more.get(key, ())) for key in keys}
    )


@dataclass(frozen=True, slots=True)
class Violation:
    """One import that breaks a rule."""

    module: str
    imported: str
    rule: str

    def __str__(self) -> str:
        """Render as ``module imports name: rule``."""
        return f"{self.module} imports {self.imported}: {self.rule}"


def iter_imports(package: str) -> Iterator[tuple[str, str]]:
    """Yield ``(module, imported)`` for every import in ``package``'s files.

    Relative imports are resolved, and ``from x import y`` yields both ``x``
    and ``x.y`` because ``y`` may be a submodule. Imports under
    ``TYPE_CHECKING`` count: they are dependencies too.
    """
    for module, base, names in _statements(package):
        if base is not None:
            yield module, base
        for name in names:
            yield module, name


def _statements(package: str) -> Iterator[tuple[str, str | None, tuple[str, ...]]]:
    """Yield ``(module, base, names)`` for every import statement in ``package``.

    ``base`` is the module of a ``from`` import that names what it takes,
    ``None`` otherwise; ``names`` are what the statement imports: the
    modules of an ``import``, ``x.y`` for ``from x import y``, and ``x``
    for ``from x import *``, which takes all of it.
    """
    for path, module in _modules(package):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        is_package = path.name == "__init__.py"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                yield module, None, tuple(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = _resolve(module, is_package, node.level, node.module)
                names = tuple(
                    f"{base}.{alias.name}" for alias in node.names if alias.name != "*"
                )
                if len(names) < len(node.names):
                    yield module, None, (base, *names)
                else:
                    yield module, base, names


def iter_names(package: str) -> Iterator[tuple[str, str]]:
    """Yield ``(module, name)`` for every name ``package``'s files take from a module.

    A name is what a ``from`` import takes (``x.y`` for ``from x import y``,
    an alias read as the name it stands for), and what code reads off an
    imported module (``x.y`` for ``x.y`` after ``import x``, or after
    ``from w import x`` as ``w.x.y``). After ``from x import *``, each name
    the module reads but does not import may be ``x``'s, and is yielded
    as such. Names are read from the source: nothing is imported, and a
    name taken by ``getattr`` or ``importlib`` is not seen (New in 3.1).
    """
    for path, module in _modules(package):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        is_package = path.name == "__init__.py"
        bound: dict[str, str] = {}  # A local name: the dotted name it stands for.
        starred: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname is not None:
                        bound[alias.asname] = alias.name
                    else:  # ``import x.y`` binds ``x``.
                        top = alias.name.partition(".")[0]
                        bound[top] = top
            elif isinstance(node, ast.ImportFrom):
                base = _resolve(module, is_package, node.level, node.module)
                for alias in node.names:
                    if alias.name == "*":
                        starred.append(base)
                        continue
                    name = f"{base}.{alias.name}"
                    bound[alias.asname or alias.name] = name
                    yield module, name
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and (dotted := _dotted(node)):
                head, _, rest = dotted.partition(".")
                if head in bound:
                    yield module, f"{bound[head]}.{rest}"
            elif isinstance(node, ast.Name) and node.id not in bound:
                for base in starred:
                    yield module, f"{base}.{node.id}"


def _dotted(node: ast.expr) -> str | None:
    """``x.y.z`` for an attribute read off a plain name, None for anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id, *reversed(parts)])


def check_domain(
    package: str, installed: Sequence[str] = (), rules: LayerRules | None = None
) -> list[Violation]:
    """Return the rule violations in domain ``package``.

    ``installed`` lists the other domain packages, for the cross-domain rule.
    ``rules`` defaults to the project's (``project_rules``).
    """
    rules = project_rules() if rules is None else rules
    others = [
        name
        for name in installed
        if name != package and not _within(name, FRAMEWORK_PACKAGES)
    ]
    violations = []
    for module, base, names in _statements(package):
        layer = _layer(package, module, rules)
        found = [
            Violation(module, imported, rule)
            for imported in names
            if (rule := _rule(package, layer, imported, others, rules))
        ]
        # ``from domainkit import clock`` takes ``domainkit.clock``, which a
        # domain layer may import: the package it is taken from is no
        # dependency of its own unless what is taken from it breaks a rule.
        if (
            base is not None
            and found
            and (rule := _rule(package, layer, base, others, rules))
        ):
            found.insert(0, Violation(module, base, rule))
        violations.extend(found)
    return list(dict.fromkeys(violations))


def _rule(
    package: str,
    layer: str | None,
    imported: str,
    others: Sequence[str],
    rules: LayerRules,
) -> str | None:
    """The rule ``imported`` breaks in ``layer``, with how to fix a removed path."""
    rule = _cross_domain_rule(imported, others, rules) or _layer_rule(
        package, layer, imported, rules
    )
    if rule is None:
        return None
    for old, new in MOVED.items():
        if _within(imported, (old,)):
            home = new + imported.removeprefix(old)
            fix = (
                f"import {home} instead"
                if _layer_rule(package, layer, home, rules) is None
                else f"its home since 2.9 is {new}, which the {layer} layer "
                "must not use either"
            )
            return f"{rule}; {old} was removed in domainkit 3.0: {fix}"
    return rule


def check_domains(
    installed: Iterable[str], rules: LayerRules | None = None
) -> list[Violation]:
    """Check every domain in ``installed``, under ``rules`` (the project's)."""
    rules = project_rules() if rules is None else rules
    names = [name for name in installed if not _within(name, FRAMEWORK_PACKAGES)]
    return [
        violation for name in names for violation in check_domain(name, names, rules)
    ]


def layer_warnings(
    installed: Iterable[str], rules: LayerRules | None = None
) -> list[Violation]:
    """Nothing since 3.0: what it warned of is ``check_domains``'s error now.

    2.9 to 2.x listed here the imports 3.0 refuses (``architecture.W001``):
    a name a layer took from ``domainkit.http.client`` or
    ``domainkit.http.uploads`` that their ``__all__`` does not list, and
    ``uploads.serve``. ``check_domains`` refuses them (``architecture.E001``).
    Deprecated in 3.0, removed in 4.0: it warns, and returns no warning.
    """
    import warnings

    from domainkit.deprecation import DomainkitDeprecationWarning

    del installed, rules
    warnings.warn(
        "domainkit.architecture.layer_warnings is deprecated and returns nothing: "
        "since domainkit 3.0, check_domains refuses what it warned of "
        "(architecture.E001). It is removed in domainkit 4.0.",
        DomainkitDeprecationWarning,
        stacklevel=2,
    )
    return []


def _layer_rule(
    package: str, layer: str | None, imported: str, rules: LayerRules
) -> str | None:
    """Return the broken layer rule, if any."""
    if layer == "domain":
        own = [f"{package}.{name}" for name in _names_of("domain", rules)]
        allowed = (*own, *rules.domain_allowed)
        if not _is_stdlib(imported) and not _within(imported, allowed):
            return (
                "the domain layer may import only the standard library, "
                + "".join(f"{prefix}, " for prefix in rules.domain_allowed)
                + "and its own domain layer"
            )
        return None
    if layer is None:
        return None
    forbidden = [
        f"{package}.{name}"
        for outer in rules.forbidden_layers.get(layer, ())
        for name in _names_of(outer, rules)
    ]
    if _within(imported, forbidden):
        return f"the {layer} layer must not depend on outer layers"
    library = _closest(imported, rules.forbidden_libraries.get(layer, ()))
    exception = _closest(imported, rules.allowed_modules.get(layer, ()))
    if library is not None and (exception is None or len(exception) <= len(library)):
        return f"the {layer} layer must not use {imported.partition('.')[0]}"
    if library is not None and exception in _PUBLIC_ONLY and imported != exception:
        name = imported.removeprefix(f"{exception}.").partition(".")[0]
        if name in _SERVING.get(exception, ()):
            return (
                f"the {layer} layer may not answer a request with "
                f"{exception}.{name}, which is its route's"
            )
        if name not in _public_names(exception):
            return f"the {layer} layer may import only the __all__ of {exception}"
    return None


@cache
def _public_names(module: str) -> frozenset[str]:
    """The names ``module``, one of domainkit's own, lists in its ``__all__``."""
    return frozenset(import_module(module).__all__)


def _cross_domain_rule(
    imported: str, others: Sequence[str], rules: LayerRules
) -> str | None:
    """Return the broken cross-domain rule, if any."""
    for other in others:
        if _within(imported, (other,)) and imported != other:
            public = tuple(f"{other}.{part}" for part in rules.public_surface)
            if not _within(imported, public):
                return "use another domain only through " + " or ".join(public)
    return None


def _modules(package: str) -> Iterator[tuple[Path, str]]:
    """Yield ``(path, dotted name)`` for each Python file of ``package``."""
    spec = find_spec(package)
    if spec is None or not spec.submodule_search_locations:
        raise ValueError(f"{package!r} is not an importable package.")
    for location in spec.submodule_search_locations:
        root = Path(location)
        for path in sorted(root.rglob("*.py")):
            parts = path.relative_to(root).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            yield path, ".".join((package, *parts))


def _resolve(module: str, is_package: bool, level: int, target: str | None) -> str:
    """Turn a possibly relative ``from`` import into an absolute module name."""
    if level == 0:
        return target or ""
    base = module.split(".")
    if not is_package:
        base = base[:-1]
    base = base[: len(base) - (level - 1)]
    return ".".join([*base, target] if target else base)


def _layer(package: str, module: str, rules: LayerRules) -> str | None:
    """Return the layer ``module`` belongs to, or None for a module of no layer."""
    if module == package:
        return None
    first = module.removeprefix(f"{package}.").partition(".")[0]
    if first in rules.layers:
        return first
    return rules.layer_modules.get(first)


def _names_of(layer: str, rules: LayerRules) -> tuple[str, ...]:
    """The package name of ``layer``, and the modules that are that layer."""
    return (layer, *(name for name, of in rules.layer_modules.items() if of == layer))


def _within(name: str, prefixes: Iterable[str]) -> bool:
    """Report whether ``name`` is one of ``prefixes`` or inside one."""
    return any(name == prefix or name.startswith(f"{prefix}.") for prefix in prefixes)


def _closest(name: str, prefixes: Iterable[str]) -> str | None:
    """The longest of ``prefixes`` that ``name`` is or is inside; None if none."""
    return max(
        (prefix for prefix in prefixes if _within(name, (prefix,))),
        key=len,
        default=None,
    )


def _is_stdlib(name: str) -> bool:
    """Report whether ``name`` belongs to the standard library."""
    return name.partition(".")[0] in sys.stdlib_module_names
