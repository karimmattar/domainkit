"""What limits refuse, each with its code and HTTP status.

Messages are fixed sentences, so the HTTP boundary translates them. A
breach names the limit it broke on the error (``limit``, ``window``), for
the code that caught it; the answer to a client carries the code alone.
"""

from datetime import datetime, timedelta

from domainkit.ddd import BusinessRuleViolation, DuplicateValue, NotFound
from domainkit.money import AmountOutOfRange


class LimitNotFound(NotFound):
    """No limit has that id."""

    code = "limit_not_found"


class InvalidLimit(BusinessRuleViolation):
    """A limit, or a movement checked against limits, that cannot be as written."""

    code = "invalid_limit"


class MovementOutOfRange(BusinessRuleViolation, AmountOutOfRange):
    """A movement larger than usage keeps: ``NUMERIC(18, 4)`` (SEC-16b-5).

    A movement sums an entry's postings for its subject, so it can be past
    the columns when each posting fits. Refused as the ledger refuses an
    amount it cannot keep, and a ``DomainError`` as the ledger's are.
    """

    code = "amount_out_of_range"


class LimitTaken(DuplicateValue):
    """Another limit has the same code, kind, direction, currency, and subject."""

    code = "limit_taken"


class LimitExceeded(BusinessRuleViolation):
    """A movement over what a limit allows in its window: an amount, or a count.

    Run again once the window has moved on, or the limit is raised.
    """

    code = "limit_exceeded"

    def __init__(self, message: str, *, limit: str = "", window: str = "") -> None:
        """Store the message, and the code and window of the limit broken."""
        super().__init__(message)
        self.limit = limit
        self.window = window


class CurrencyNotLimited(LimitExceeded):
    """A movement in a currency none of its subject's limits names (FIN-89).

    A subject bounded in one currency is bounded in all: name the
    currency in a limit, or give a default for every currency (``"*"``).
    """

    code = "currency_not_limited"


class TransactionLimitExceeded(LimitExceeded):
    """A movement over the most one movement may be (``per_transaction``).

    Running it again is refused again: split it, or raise the limit.
    """

    code = "transaction_limit_exceeded"


class BudgetExceeded(BusinessRuleViolation):
    """An act a budget has no room for in one of its windows (``acts.spend``).

    ``budget`` and ``window`` name the window that refused it; ``retry_at``
    is when it will have room, and ``retry_after`` the whole seconds until
    then, for a ``Retry-After``. The answer to a client carries the code
    alone, as the other breaches do: a route that answers 429 says so
    itself.
    """

    code = "budget_exceeded"

    def __init__(
        self,
        message: str,
        *,
        budget: str,
        window: timedelta,
        retry_at: datetime,
        retry_after: int,
    ) -> None:
        """Store the message, the window that refused, and when it has room."""
        super().__init__(message)
        self.budget = budget
        self.window = window
        self.retry_at = retry_at
        self.retry_after = retry_after
