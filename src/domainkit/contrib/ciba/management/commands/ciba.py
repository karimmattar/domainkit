"""``ciba``: register, list, rotate, and remove CIBA clients; a user's phone.

``phone USER_ID`` shows why a user's phone can or cannot be asked now, and
their last requests; ``liftreport USER_ID --reason ...`` lifts a report
made by mistake, which held back every push (since 2.16, user report A29).

A client's secret is read from the standard input, one line, never from
the command line (where shell history and process lists keep it) and
never printed: generate it, and pipe it in::

    openssl rand -base64 32 | tee acme.secret | manage.py ciba add "Acme Bank"
"""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

from domainkit.ddd import NotFound
from domainkit.exceptions import ImproperlyConfigured
from domainkit.management import ActionCommand, CommandError, action, option

from ...clients import METHODS, register, rotate_secret
from ...services import lift_report, phone_status
from ...stores import CibaUnitOfWork


class Command(ActionCommand):
    """Clients: ``list`` (the default), ``add``, ``rotate``, ``remove``; a phone's.

    ``phone`` and ``liftreport`` (since 2.16).
    """

    help = "Register, list, rotate, and remove the OIDC clients that use CIBA."
    default_action = "list"
    read_secret: Callable[[], str] = staticmethod(lambda: sys.stdin.readline())
    """Read a client's secret: a line of the standard input; tests replace it."""

    @action(name="list", help="every client: its id, name, method, and scopes")
    async def listed(self) -> None:
        """One line per client."""
        async with CibaUnitOfWork() as uow:
            found = await uow.clients.all()
        if not found:
            self.write("No CIBA client is registered.")
        for client in found:
            self.write(
                f"{client.client_id}  {client.name!r}  {client.auth_method}  "
                f"scopes: {client.scopes or '-'}"
            )

    @action(
        help="register a client; its secret is read from the standard input",
        options=[
            option("name", help="what the user's phone shows"),
            option("--scope", nargs="*", default=[], help="permission keys allowed"),
            option("--method", choices=METHODS, default="client_secret_basic"),
            option("--jwks", type=Path, help="a file of the client's JWK Set"),
        ],
        operator=True,
    )
    async def add(self, **options: Any) -> None:  # noqa: ANN401 - the options.
        """Register the client and print its id."""
        path: Path | None = options["jwks"]
        try:
            jwks = None if path is None else _read(path)
            client = await register(
                options["name"],
                scopes=options["scope"],
                method=options["method"],
                jwks=jwks,
                secret=None if jwks is not None else self._secret(),
            )
        except (ImproperlyConfigured, OSError) as exc:
            raise CommandError(str(exc)) from None
        self.write(f"client_id: {client.client_id}")

    @action(
        help="give a client the secret read from the standard input; the old stops",
        options=[option("client_id")],
        operator=True,
    )
    async def rotate(self, *, client_id: str) -> None:
        """Give the client its new secret."""
        try:
            await rotate_secret(client_id, self._secret())
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from None
        self.write(f"The secret of {client_id} changed; the old one stopped working.")

    @action(
        help="remove a client: it can start and poll no more; tokens it holds run out",
        options=[option("client_id")],
        operator=True,
    )
    async def remove(self, *, client_id: str) -> None:
        """Remove the client."""
        async with CibaUnitOfWork() as uow:
            removed = await uow.clients.remove(client_id)
            await uow.commit()
        if not removed:
            raise CommandError(f"No client has id {client_id!r}.")
        self.write(f"Removed {client_id}.")

    @action(
        help="why a user's phone can or cannot be asked now, and their last requests",
        options=[option("user_id", type=UUID)],
    )
    async def phone(self, *, user_id: UUID) -> None:
        """The hold, its counts, and one line per recent request."""
        try:
            found = await phone_status(user_id)
        except NotFound:
            raise CommandError(f"No user has id {user_id}.") from None
        hold = found.hold
        self.write(
            "Can be asked."
            if hold is None
            else f"Cannot be asked: {hold.reason}"
            + ("" if hold.until is None else f", until {hold.until.isoformat()}")
            + "."
        )
        self.write(f"Bound devices: {found.bound_devices}")
        self.write(f"Live pushes: {found.live_pushes} of {found.max_pending}")
        self.write(
            f"Unanswered asks of its sessions: {found.unanswered} "
            f"of {found.unanswered_limit}"
        )
        reported = found.reported_at
        self.write(f"Reported: {'-' if reported is None else reported.isoformat()}")
        for each in found.recent:
            self.write(
                f"{each.created_at.isoformat()}  {each.id}  {each.kind}  "
                f"{each.channel}  {each.state}{'  reported' if each.reported else ''}"
            )

    @action(
        help="lift a user's reports, so pushes reach their phone again",
        options=[
            option("user_id", type=UUID),
            option("--reason", required=True, help="why, for the audit trail"),
        ],
        operator=True,
    )
    async def liftreport(self, *, user_id: UUID, reason: str) -> None:
        """Lift the reports, recorded as the operator's."""
        async with self.recorded(
            "ciba.liftreport", user=str(user_id), reason=reason
        ) as recorded:
            try:
                recorded["lifted"] = lifted = await lift_report(user_id, reason=reason)
            except NotFound:
                raise CommandError(f"No user has id {user_id}.") from None
            except ValueError as exc:
                raise CommandError(str(exc)) from None
        self.write(
            f"Lifted {lifted} report(s) of {user_id}."
            if lifted
            else f"No report holds back the pushes of {user_id}."
        )

    def _secret(self) -> str:
        """The secret on the standard input's first line, without its newline."""
        return self.read_secret().strip()


def _read(path: Path) -> str:
    """The text of a small local file, read before the database is."""
    return path.read_text(encoding="utf-8")
