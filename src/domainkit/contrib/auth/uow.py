"""The unit of work over users, groups, and permissions."""

import warnings
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from domainkit.db import SqlAlchemyUnitOfWork
from domainkit.ddd import DeferredTask, DomainEvent
from domainkit.deprecation import DomainkitDeprecationWarning

from .repositories import (
    AuthorizationStore,
    GroupRepository,
    MfaStore,
    PasswordHistoryStore,
    PendingIdentifierStore,
    PermissionStore,
    PrincipalStore,
    ScaStore,
    SignupStore,
    StepFlowStore,
    StepUpStore,
    TokenStore,
    UserRepository,
)

if TYPE_CHECKING:
    from .codes import CodeStore


class AuthUnitOfWork(SqlAlchemyUnitOfWork):
    """One transaction on the auth tables, wherever ``auth`` is routed.

    For example::

        async with AuthUnitOfWork() as uow:
            user = await uow.users.create_user("alice", password)
            user.join(await uow.groups.create("editors"))
            await uow.commit()
    """

    users: UserRepository
    groups: GroupRepository
    permissions: PermissionStore
    principals: PrincipalStore
    tokens: TokenStore
    mfa: MfaStore
    signups: SignupStore
    pending_identifiers: PendingIdentifierStore
    step_ups: StepUpStore
    _sca: ScaStore
    authorizations: AuthorizationStore
    passwords: PasswordHistoryStore
    step_flows: StepFlowStore

    def create_repositories(self, session: AsyncSession) -> None:
        """Bind the repositories to the session."""
        self.users = UserRepository(session)
        self.groups = GroupRepository(session)
        self.permissions = PermissionStore(session)
        self.principals = PrincipalStore(session)
        self.tokens = TokenStore(session, self.lock)
        self.mfa = MfaStore(session)
        self.signups = SignupStore(session)
        self.pending_identifiers = PendingIdentifierStore(session)
        self.step_ups = StepUpStore(session)
        self._sca = ScaStore(session)
        self.authorizations = AuthorizationStore(session)
        self.passwords = PasswordHistoryStore(session)
        self.step_flows = StepFlowStore(session)

    @property
    def sca(self) -> ScaStore:
        """auth.sca's transactions: deprecated with auth.sca (2.17), gone in 3.0."""
        warnings.warn(
            "AuthUnitOfWork.sca is deprecated with auth.sca: declare the payment "
            "as an Action, whose authorizations are AuthUnitOfWork.authorizations; "
            'see docs/upgrading.md, "Move from auth.sca to action authorizations". '
            "It is removed in domainkit 3.0.",
            DomainkitDeprecationWarning,
            stacklevel=2,
        )
        return self._sca

    async def _stage(
        self, events: Sequence[DomainEvent], tasks: Sequence[DeferredTask]
    ) -> None:
        """Refuse an email address another user has, then stage as usual."""
        await self.users.refuse_taken_emails(self.lock)
        await super()._stage(events, tasks)

    @property
    def verification_codes(self) -> "CodeStore":
        """The codes that verify addresses and numbers (``codes``).

        Loaded on first use: a project that sends no code never imports it.
        """
        from .codes import CodeStore

        return CodeStore(self.session)
