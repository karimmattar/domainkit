"""Typed hooks a domain registers for what it takes part in.

A ``HookPoint`` is one thing the framework lets domains join: a commit, a
migration, an erasure. A domain registers a function on it in
``DomainConfig.ready()``, and only the domains that registered are called::

    from domainkit.apps.hooks import on_startup
    from domainkit.db.hooks import on_committed

    class LedgerConfig(DomainConfig):
        def ready(self) -> None:
            on_startup(open_client)
            on_committed(publish_entries)

This module declares the points of a domain's life; ``domainkit.db.hooks``
those of SQL commits and migrations. Each ``DomainConfig`` hook method
``x`` became the point ``on_x``:

- ``on_startup`` and ``on_shutdown``: open and release process resources
  (the application's lifespan). A domain's shutdown hooks run, in reverse
  domain order, once all its startup hooks ran.
- ``on_ready``: raise when the domain cannot serve traffic (``/ready``).
- ``on_seed``: add the rows a fresh database needs (``manage.py seed``).
- ``on_erase_subject`` and ``on_export_subject``: the copies of a person's
  data a domain keeps outside its aggregates (``domainkit.contrib.privacy``);
  ``on_retain_subject``: why a person's data must be kept for now, before
  any of it is erased.
- ``on_check_application``: problems with the built application.
- ``on_deployment_warnings``: weak but valid settings where deployed, and
  code ``check`` warns about anywhere.

A registered function is checked when it registers: it must take the
point's arguments, and be a coroutine function where the point awaits it.
A mistake fails ``setup()``, naming the domain, rather than the first
commit or probe that calls it.

Hooks run in ``INSTALLED_DOMAINS`` order, each domain's in the order it
registered them. A hook registered with an ``order`` runs by it, lowest
first, before or after the others (0 by default), whatever its domain's
place: approvals registers its hold of an admin change with
``order=100``, so the project's checks of that change come first (since
2.7). Domains start, stop, and answer ``/ready`` each as a whole, so
there (``on_startup``, ``on_shutdown``, ``on_ready``) an order sorts a
domain's own hooks only. Only what a domain registered is called: 0.13 removed
the hook methods, and ``setup()`` refuses a ``DomainConfig`` that still
defines one (``apps.E002``).

Registrations belong to the domains loaded at the time: ``registry.clear()``
and the next ``populate`` forget them, and the domains register again in
``ready()``. ``hooks_kept()`` puts every point's registrations back as they
were when the block began: the pytest plugin drops what a test registered.
"""

import inspect
import threading
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, NamedTuple
from weakref import WeakKeyDictionary, WeakSet

from domainkit.exceptions import ImproperlyConfigured

if TYPE_CHECKING:
    from fastapi import FastAPI

    from domainkit.apps.registry import DomainRegistry

__all__ = [
    "Hook",
    "HookPoint",
    "hooks_kept",
    "on_check_application",
    "on_deployment_warnings",
    "on_erase_subject",
    "on_export_subject",
    "on_ready",
    "on_retain_subject",
    "on_seed",
    "on_shutdown",
    "on_startup",
    "unregistered_methods",
]


class Hook[F: Callable[..., object]](NamedTuple):
    """One registered function, and the domain that registered it."""

    domain: str
    """The domain's label, for logs and error reports."""
    call: F


class HookPoint[F: Callable[..., object]]:
    """Functions installed domains registered for one purpose, in domain order.

    Call the point with a function to register it, from
    ``DomainConfig.ready()``; iterate it to get the ``Hook`` of each. The
    registering domain is the one whose ``ready()`` is running, unless
    ``domain`` names another label. ``order`` places a hook before (below
    0) or after (above 0) those registered without one, whatever their
    domains (since 2.7); a caller that runs each domain's hooks apart, as
    the lifespan does, gets them by order within each (``of``). Event
    loops on several threads read the
    hooks; registering takes a lock, and reading takes none.
    """

    def __init__(
        self,
        name: str,
        *,
        arguments: int | None = None,
        awaited: bool | None = None,
    ) -> None:
        """Name the point (``stage``), and say how it calls its hooks.

        Args:
            name: How errors name the point.
            arguments: How many positional arguments the point calls a
                hook with, checked when it registers; None checks nothing.
            awaited: Whether the point awaits a hook (it must be a
                coroutine function) or not (it must not be); None checks
                nothing.
        """
        self.name = name
        self.arguments = arguments
        self.awaited = awaited
        self._lock = threading.Lock()
        self._registered: WeakKeyDictionary[DomainRegistry, _Registered[F]] = (
            WeakKeyDictionary()
        )
        self._hooks: _Known[F] | None = None
        self._registry: DomainRegistry | None = None
        _points.add(self)

    def __repr__(self) -> str:
        """Show the point's name."""
        return f"<HookPoint {self.name}>"

    def __call__(self, function: F, *, domain: str | None = None, order: int = 0) -> F:
        """Register ``function`` for the domain being made ready; return it.

        ``domain`` registers for an installed domain from outside its
        ``ready()``, once the domains are loaded (a test, a command).
        ``order`` says when it runs among the point's hooks: lowest first;
        those of one order in ``INSTALLED_DOMAINS`` order, then in the
        order they were registered (0, the default, keeps that order).

        Raises:
            ImproperlyConfigured: Called outside a domain's ``ready()``
                without ``domain``; ``domain`` names no domain loaded yet
                (the registration would be forgotten when they load, or
                never be called); ``order`` is not a whole number; or
                ``function`` cannot take the point's arguments, or is not
                awaitable where the point awaits it (or the reverse).
        """
        registry = _populating[-1] if _populating else _registry()
        if domain is None:
            readying = registry.readying
            if readying is None:
                raise ImproperlyConfigured(
                    f"Register {self.name} hooks in DomainConfig.ready(); "
                    "outside it, once the domains are loaded, name an "
                    "installed domain: domain='label'."
                )
            domain = readying.label
        elif not any(config.label == domain for config in registry):
            raise ImproperlyConfigured(
                f"{self.name} hook {_name(function)} names domain {domain!r}, "
                "which is not loaded: register it in that domain's "
                "DomainConfig.ready(), where it is kept as long as the "
                "domain is installed."
            )
        if isinstance(order, bool) or not isinstance(order, int):
            raise ImproperlyConfigured(
                f"{self.name} hook {_name(function)} takes a whole number as "
                f"its order, not {order!r}."
            )
        self._check(function, domain)
        with self._lock:
            functions = self._current(registry).functions
            functions.setdefault(domain, []).append(_Entry(order, function))
            self._hooks = None
        return function

    def _check(self, function: F, domain: str) -> None:
        """Refuse ``function`` if the point cannot call it as it calls hooks.

        Raises:
            ImproperlyConfigured: It takes other arguments, or is a
                coroutine function where the point does not await it (or
                the reverse).
        """
        where = f"{domain}'s {self.name} hook {_name(function)}"
        if self.arguments is not None:
            try:
                signature = inspect.signature(function)
            except (TypeError, ValueError):  # A built-in without one: trust it.
                signature = None
            if signature is not None:
                try:
                    signature.bind(*(None,) * self.arguments)
                except TypeError as exc:
                    raise ImproperlyConfigured(
                        f"{where} must take {self.arguments} positional "
                        f"argument{'' if self.arguments == 1 else 's'} ({exc})."
                    ) from None
        if self.awaited is not None and _is_async(function) is not self.awaited:
            kind = "an async function" if self.awaited else "a plain function"
            raise ImproperlyConfigured(f"{where} must be {kind}.")

    def of(
        self, domain: str, registry: "DomainRegistry | None" = None
    ) -> tuple[Hook[F], ...]:
        """The hooks of the installed domain labelled ``domain``, in order."""
        return tuple(hook for hook in self.hooks(registry) if hook.domain == domain)

    def __iter__(self) -> Iterator[Hook[F]]:
        """The hooks of the installed domains, in ``INSTALLED_DOMAINS`` order."""
        return iter(self.hooks())

    def hooks(self, registry: "DomainRegistry | None" = None) -> tuple[Hook[F], ...]:
        """The hooks of the installed domains, worked out once per change.

        ``registry`` defaults to the process's (``domainkit.apps.registry``).
        Each commit reads them: when nothing changed, that is one lookup.
        """
        if registry is None:
            registry = self._registry or _registry()
            self._registry = registry
        known = self._hooks
        if (
            known is not None
            and known.registry is registry
            and known.generation == registry.generation
        ):
            return known.hooks
        with self._lock:
            generation = registry.generation
            hooks = tuple(self._collect(registry, self._current(registry)))
            if registry.generation == generation:
                self._hooks = _Known(registry, generation, hooks)
        return hooks

    def _collect(
        self, registry: "DomainRegistry", registered: "_Registered[F]"
    ) -> Iterator[Hook[F]]:
        """Each domain's registered hooks, by order, then in domain order."""
        found = [
            (entry.order, Hook(config.label, entry.call))
            for config in registry
            for entry in registered.functions.get(config.label, ())
        ]
        found.sort(key=lambda each: each[0])  # Stable: domain order holds within.
        for _, hook in found:
            yield hook

    def _kept(self, registry: "DomainRegistry") -> "_Kept[F] | None":
        """What ``registry``'s domains registered now, to put back later."""
        registered = self._registered.get(registry)
        if registered is None or registered.generation != registry.generation:
            return None
        return _Kept(
            registered.generation,
            {label: list(each) for label, each in registered.functions.items()},
        )

    def _put_back(self, registry: "DomainRegistry", kept: "_Kept[F] | None") -> None:
        """Drop what was registered since ``kept``; restore what was removed.

        Registrations of a later generation (the domains loaded again) are
        theirs, and stay.
        """
        with self._lock:
            registered = self._registered.get(registry)
            if registered is None or registered.generation != registry.generation:
                return
            if kept is None or kept.generation == registered.generation:
                registered.functions = (
                    {}
                    if kept is None
                    else {k: list(v) for k, v in kept.functions.items()}
                )
                self._hooks = None

    def _current(self, registry: "DomainRegistry") -> "_Registered[F]":
        """What ``registry``'s domains registered since it last changed.

        Registrations made before the registry last changed are forgotten.
        """
        registered = self._registered.get(registry)
        if registered is None or registered.generation != registry.generation:
            registered = self._registered[registry] = _Registered(registry.generation)
        return registered


class _Entry[F](NamedTuple):
    """One registered function, and the order it runs in."""

    order: int
    call: F


@dataclass(slots=True)
class _Registered[F]:
    """The functions one registry's domains registered, by domain label."""

    generation: int
    """The registry's generation they were registered in."""
    functions: dict[str, list[_Entry[F]]] = field(default_factory=dict)


class _Kept[F](NamedTuple):
    """One point's registrations, as ``hooks_kept`` found them."""

    generation: int
    functions: dict[str, list[_Entry[F]]]


class _Known[F: Callable[..., object]](NamedTuple):
    """The hooks last worked out, and for which registry and generation."""

    registry: "DomainRegistry"
    generation: int
    hooks: tuple[Hook[F], ...]


_points: "WeakSet[HookPoint[Any]]" = WeakSet()
"""Every hook point made, for ``hooks_kept``."""


@contextmanager
def hooks_kept() -> Iterator[None]:
    """Put every hook point's registrations back as they were, when the block ends.

    A test that registers a hook for an installed domain
    (``on_ready(check, domain="payments")``) has it dropped afterwards, and
    one it removed comes back; the pytest plugin keeps each test in such a
    block, as ``subscriptions_kept()`` keeps the event bus's.
    """
    registry = _registry()
    kept = [(point, point._kept(registry)) for point in list(_points)]
    try:
        yield
    finally:
        for point, before in kept:
            point._put_back(registry, before)


_populating: "list[DomainRegistry]" = []
"""The registries running their domains' ``ready()``, innermost last."""


@contextmanager
def populating(registry: "DomainRegistry") -> Iterator[None]:
    """Register the hooks of the domains made ready in the block for ``registry``."""
    _populating.append(registry)
    try:
        yield
    finally:
        _populating.pop()


def _name(function: object) -> str:
    """How errors name a registered function."""
    return getattr(function, "__qualname__", None) or repr(function)


def _is_async(function: object) -> bool:
    """Whether calling ``function`` gives a coroutine: it, or its ``__call__``."""
    return inspect.iscoroutinefunction(function) or inspect.iscoroutinefunction(
        getattr(function, "__call__", None)  # noqa: B004 - an object's own method.
    )


def _registry() -> "DomainRegistry":
    """The process's domain registry (imported late: ``domainkit.apps`` loads it)."""
    from domainkit.apps.registry import registry

    return registry


type LifeHook = Callable[[], Awaitable[None]]
type EraseHook = Callable[[str, str], Awaitable[Mapping[str, int]]]
type RetainHook = Callable[[str, str], Awaitable[object]]
"""A sentence, None, or what the domain keeps (``privacy.Retained``)."""
type ExportHook = Callable[[str], Awaitable[Mapping[str, object]]]
type ApplicationCheck = Callable[["FastAPI"], Iterable[str]]
type DeploymentCheck = Callable[[], Iterable[str]]

on_startup: HookPoint[LifeHook] = HookPoint("startup", arguments=0, awaited=True)
"""Open process resources, such as clients and pools: ``()``."""
on_shutdown: HookPoint[LifeHook] = HookPoint("shutdown", arguments=0, awaited=True)
"""Release what the domain's startup hooks opened: ``()``."""
on_ready: HookPoint[LifeHook] = HookPoint("ready", arguments=0, awaited=True)
"""Raise when the domain cannot serve traffic (``/ready``): ``()``."""
on_seed: HookPoint[LifeHook] = HookPoint("seed", arguments=0, awaited=True)
"""Add the rows a fresh database needs (``manage.py seed``): ``()``.

Write rows through the domain's own units of work, and make running twice
harmless: rows that exist stay as they are.
"""
on_erase_subject: HookPoint[EraseHook] = HookPoint(
    "erase_subject", arguments=2, awaited=True
)
"""Erase the copies kept of a person's data: ``(subject, reason)``.

Return counts by kind (``{"deliveries": 2}``), never the data itself: they
are audited. Count copies left to finish first under ``pending``.

The contract (FIN-94): these hooks run only once every ``on_retain_subject``
of every domain let the erasure go on, so a domain that must keep a
person's data refuses there, before anything is erased, and never here.
Since 2.11 every one of them runs before the ``Personal`` fields are
erased: a hook may still read the person's address or number, to find
the copies kept under it.
Records a law asks to keep (books, the evidence of who approved what)
are kept, with the person's id replaced by a pseudonym, not deleted.
"""
on_retain_subject: HookPoint[RetainHook] = HookPoint(
    "retain_subject", arguments=2, awaited=True
)
"""Say why a person's data must be kept for now: ``(subject, reason)``.

Return a sentence for the operator (``"Holds an account with money on
it."``), or None to let the erasure go on. Any one holds it: nothing is
erased, and ``domainkit.contrib.privacy`` raises ``ErasureHeld`` naming
each domain's sentence. Or, since 2.11, return what the domain keeps
(``domainkit.contrib.privacy.Retained``): the rest of the erasure goes on,
and the fields of the aggregates it names stay. Never return the
person's data.
"""
on_export_subject: HookPoint[ExportHook] = HookPoint(
    "export_subject", arguments=1, awaited=True
)
"""What the domain keeps about a person outside its aggregates: ``(subject)``.

Return JSON-ready data, or nothing when there is nothing.
"""
on_check_application: HookPoint[ApplicationCheck] = HookPoint(
    "check_application", arguments=1, awaited=False
)
"""Problems with the built application: ``(app)``, best as ``CheckMessage``."""
on_deployment_warnings: HookPoint[DeploymentCheck] = HookPoint(
    "deployment_warnings", arguments=0, awaited=False
)
"""Warnings ``check`` lists: ``()``. Weak but valid settings where deployed,
none elsewhere; code to change (a ``def`` the loop awaits), anywhere."""

LIFECYCLE_METHODS: Final = ("start", "stop")
"""What domainkit's own apps name the methods they register on ``on_startup``
and ``on_shutdown`` (``on_startup(self.start)``)."""


def unregistered_methods(registry: "DomainRegistry | None" = None) -> list[str]:
    """``apps.W001``: each ``start`` or ``stop`` coroutine method no point holds.

    Since 0.13 only the functions a domain registers run, and a method of
    these names, written as domainkit's own apps write theirs, does nothing
    until ``ready()`` registers it: a check it makes at startup never runs,
    without a word (user report C1). In every environment.
    """
    from domainkit.checks import CheckMessage  # The checks import the domains.

    registry = registry or _registry()
    held = [hook.call for point in list(_points) for hook in point.hooks(registry)]
    found: list[str] = []
    for config in registry:
        for name in LIFECYCLE_METHODS:
            method = getattr(config, name, None)
            if method is None or not _is_async(method) or method in held:
                continue
            found.append(
                CheckMessage(
                    "apps.W001",
                    f"Domain {config.label!r}: {type(config).__qualname__}.{name} "
                    "is a coroutine method that no hook point holds, so nothing "
                    "calls it.",
                    f"Register it in ready(): on_startup(self.{name}) or "
                    f"on_shutdown(self.{name}); or name a helper otherwise.",
                )
            )
    return found
