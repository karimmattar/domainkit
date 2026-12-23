"""Routes that read gadgets in each way a read-only unit of work reads.

Tests serve them through ``AsyncTestClient``, in the test's own event loop,
so the test can close the pool's connections between requests.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import text

from domainkit.db import Reads
from domainkit.http.deadlines import RequestTimeout
from domainkit_tests.gadgets import GadgetsUnitOfWork

router = APIRouter()


@router.get("/gadgets")
async def gadget_names(reads: Reads | None = None) -> list[str]:
    """The names of every gadget: read as ``reads`` says, or in a writable one."""
    async with GadgetsUnitOfWork(reads=reads) as uow:
        return sorted(gadget.name for gadget in await uow.gadgets.filter())


@router.get("/gadgets/unhurried", dependencies=[Depends(RequestTimeout(None))])
async def unhurried_gadget_names(reads: Reads | None = None) -> list[str]:
    """``/gadgets`` with no deadline: a test's read before and after the cut-off ones.

    A short ``REQUEST_TIMEOUT`` is for the requests a test cuts off; on a
    loaded machine a plain read once took 1.3 s, past a 1 s deadline.
    """
    return await gadget_names(reads)


@router.get("/slow")
async def slow(reads: Reads) -> dict[str, str]:
    """A read that takes 30 seconds, unless something cuts it off."""
    async with GadgetsUnitOfWork(reads=reads) as uow:
        await uow.session.execute(text("SELECT pg_sleep(30)"))
    return {"slept": "30s"}


@router.get("/slow-second")
async def slow_second(reads: Reads | None = None) -> dict[str, str]:
    """A statement of 0.3 seconds, then one of 3: a short deadline cuts the second.

    In a transaction (no ``reads``), the first keeps the second's
    ``statement_timeout``, the deadline's time when the transaction began,
    from ending it before the deadline does: it ends 0.3 seconds later.
    """
    async with GadgetsUnitOfWork(reads=reads) as uow:
        await uow.session.execute(text("SELECT pg_sleep(0.3)"))
        await uow.session.execute(text("SELECT pg_sleep(3)"))
    return {"slept": "3.3s"}
