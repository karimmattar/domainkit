"""Hourly purge of expired tokens, codes, and signups (needs ``contrib.messaging``)."""

from datetime import timedelta

from domainkit.contrib.messaging import periodic

from .settings import MAX_STEP_UP_AGE
from .tokens import utc_now
from .uow import AuthUnitOfWork


@periodic(every=timedelta(hours=1), name="domainkit.auth.clear_expired_tokens")
async def clear_expired_tokens() -> None:
    """Delete tokens whose lifetime is over (``cleartokens`` does it by hand).

    Pending signups whose link no longer works go too, and flows that can
    no longer be resumed, with their hashes,
    codes that no longer work, and the new addresses and numbers held past
    their last code; so do step-ups older than any
    ``StepUp`` takes, and transactions and acts whose authorization no
    longer works.
    """
    async with AuthUnitOfWork() as uow:
        await uow.tokens.clear_expired()
        await uow.signups.clear_expired()
        await uow.step_flows.clear_expired()
        await uow.pending_identifiers.clear_expired()
        await uow.verification_codes.clear_expired()
        await uow.step_ups.clear_older(utc_now() - MAX_STEP_UP_AGE)
        await uow._sca.clear_expired()
        await uow.authorizations.clear_expired()
        await uow.commit()
