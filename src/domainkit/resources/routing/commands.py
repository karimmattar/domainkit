"""A route that runs a command through an application service.

A command with the resource's ``lookup`` field changes one aggregate: its
route is ``/{lookup}<path>``, it is held to ``If-Match``, and the caller
must reach the aggregate first. Others act on the collection. The command
is built from the body, the ids in the path, and the ``provide``
dependencies, and answered as ``returns`` says. A route whose rules ask
for an authorization of the act gets a twin that asks for one
(``authorizing``).
"""

import dataclasses
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Literal

from fastapi import Request, Response, params, status
from pydantic import BaseModel

from domainkit.ddd.messages import Command
from domainkit.utils.text import snake_case

from ..access import ADD, CHANGE, DELETE
from ..schemas import PatchModel
from . import presenting, reach
from .authorizing import AuthorizationRoute
from .context import COMMAND, DEFAULT, Returns, RouteContext, RouteSpec, Service
from .declaring import add_route
from .values import changes, check_given, instances, summary_of

if TYPE_CHECKING:
    from domainkit.ddd.uow import Retry, UnitOfWork
    from domainkit.http.access import Rule

    from . import ResourceRouter
    from .reach import Joined


class CommandRoute:
    """``ResourceRouter.command_route`` (see the module)."""

    def __init__(  # noqa: PLR0913
        self,
        router: "ResourceRouter",
        command: type[Command],
        *,
        service: Service,
        body: type[BaseModel] | None,
        returns: Returns,
        method: Literal["POST", "PUT", "PATCH", "DELETE"],
        path: str,
        action: str | None,
        rule: "Rule | None",
        status_code: int | None,
        name: str | None,
        summary: str | None,
        provide: Mapping[str, Callable[..., object]] | None,
        body_limit: int | None = None,
        retry: "Retry | None" = None,
        dependencies: Sequence[params.Depends] = (),
        before_rules: Sequence[params.Depends] = (),
        body_limit_per_request: bool = False,
        require_if_match: bool | None = None,
        body_limit_first: Callable[[Request], Awaitable[int]] | None = None,
    ) -> None:
        """Check the command against what gives its fields.

        Raises:
            TypeError: The body has fields the command lacks, or the
                command needs fields nothing gives; or the route acts on a
                tenants' collection without naming its action
                (``reach.named_action``); or ``require_if_match`` is
                given to a route on the collection, which reads none, or
                is no bool.
        """
        if require_if_match is not None and not isinstance(require_if_match, bool):
            raise TypeError(
                f"require_if_match is True, False or None, not {require_if_match!r}."
            )
        names = {field.name for field in dataclasses.fields(command)}
        self.router = router
        self.command = command
        self.service = service
        self.retry = retry
        """Run the service again when its transaction loses a race (``run``)."""
        self.detail = router.lookup in names
        if require_if_match is not None and not self.detail:
            raise TypeError(
                f"{command.__name__} acts on the collection, which has no version: "
                "require_if_match is for a command on one aggregate "
                f"(with {router.lookup})."
            )
        reach.named_action(
            router, f"/{{{router.lookup}}}{path}" if self.detail else path, action
        )
        self.from_path = {router.lookup} if self.detail else set()
        if router.parent_field is not None and router.parent_field in names:
            self.from_path.add(router.parent_field)
        self.provided = dict(provide or {})
        given = set(body.model_fields) if body is not None else set()
        check_given(command, given, self.provided, self.from_path)
        self.instances = instances(command, body)
        """The body's fields that give the command its dataclasses as validated."""
        self.returns, self.status_code, self.action = _answers(
            method, self.detail, returns, status_code, action
        )
        self.partial = body is not None and issubclass(body, PatchModel)
        if self.partial and router.policy is not None:
            body = router.policy.describe_changes(body)  # type: ignore[arg-type]
        self.body = body
        self.rules = reach.rules_of(router, self.action, rule)
        self.objects = reach.asks_objects(self.rules)
        """Whether a rule looks at the aggregate itself."""
        self.spec = RouteSpec(
            f"/{{{router.lookup}}}{path}" if self.detail else path,
            method,
            name or snake_case(command.__name__),
            summary or summary_of(command),
            self.action,
            rule=rule,
            detail=self.detail,
            body=body,
            returns=self.returns,
            status_code=self.status_code,
            writes=True,
            provided=self.provided,
            body_limit=router.body_limit_of(COMMAND, body_limit),
            body_limit_per_request=body_limit_per_request,
            body_limit_first=body_limit_first,
            dependencies=tuple(dependencies),
            before_rules=tuple(before_rules),
            require_if_match=require_if_match,
        )
        self.twin = AuthorizationRoute.of(self)
        """``POST <path>/authorization``, if a rule asks for an authorization."""

    def declare(self) -> None:
        """Add the route to the resource, and its twin if it has one."""
        add_route(self.router, self.spec, self.handle)
        if self.twin is not None:
            self.twin.declare()

    async def build(self, context: RouteContext) -> Command:
        """The command the request names: its body, ``provide``, and the path's ids.

        The path wins over ``provide``, and ``provide`` over the body. A
        ``PatchModel`` body gives the fields the request set, and the
        resource's policy must let the caller change them. A dataclass the
        command declares comes as the body validated it (``instances``).

        Raises:
            FieldNotEditable: The policy keeps the caller from changing a field.
        """
        router = self.router
        given = changes(context.body, self.instances)
        if self.partial and router.policy is not None:
            await router.policy.check_changes(context.request, given)
        return self.command(
            **{
                **given,
                **context.provided,
                **{
                    name: context.ids[reach.path_name(router, name)]
                    for name in self.from_path
                },
            }
        )

    async def handle(self, context: RouteContext) -> Response:
        """Build the command, run it, and answer with what the service returned."""
        router = self.router
        built = await self.build(context)
        if self.retry is not None:
            work = partial(self._run, built, context)
            result = await context.uow.run(work, retry=self.retry)
        elif not self.detail:
            result = await self.service(built, context.uow)
        else:

            async def run(uow: "UnitOfWork | Joined") -> object:
                return await reach.conditionally(
                    router,
                    context,
                    lambda: self.service(built, uow),
                    required=self.spec.require_if_match,
                )

            result = await reach.on_one(router, context, self.rules, self.objects, run)
        return await presenting.answer(
            router, context, result, self.returns, self.status_code
        )

    async def _run(self, built: Command, context: RouteContext) -> object:
        """One run of a route that retries: the reach check and the service.

        As ``handle`` runs them without ``retry``; the check is made again
        in each run's transaction.
        """
        if not self.detail:
            return await self.service(built, context.uow)

        async def run(uow: "UnitOfWork | Joined") -> object:
            return await reach.conditionally(
                self.router,
                context,
                lambda: self.service(built, uow),
                required=self.spec.require_if_match,
            )

        return await reach.on_one(self.router, context, self.rules, self.objects, run)


def _answers(
    method: str,
    detail: bool,
    returns: Returns,
    status_code: int | None,
    action: str | None,
) -> tuple[Returns, int, str]:
    """What a command route answers with, its status, and the action it checks.

    A ``DELETE`` answers nothing by default (``204``); a ``POST`` on the
    collection creates (``201``, ``add``); others change (``200``).
    """
    if returns is DEFAULT and method == "DELETE":
        returns = None
    creates = method == "POST" and not detail
    code = status_code or (
        status.HTTP_204_NO_CONTENT
        if returns is None
        else status.HTTP_201_CREATED
        if creates
        else status.HTTP_200_OK
    )
    verb = action or (DELETE if method == "DELETE" else ADD if creates else CHANGE)
    return returns, code, verb
