"""Transactions authorized for one amount and one payee: deprecated in 2.15.

3.0 folds ``auth.sca`` into action authorizations (ADR 0144, decision 2,
and its 2.15 amendment): one table, one encoding, one way to confirm. A
payment is declared as an ``Action`` instead, with its amount, currency,
and payee in the command and in what the user is shown; the act binds
them as this module bound them (PSD2 RTS, Article 5). The steps are in
``docs/upgrading.md``, "Move from auth.sca to action authorizations".

Through 2.x every name works as before: each read here warns with
``DomainkitDeprecationWarning``, naming what takes its place, and returns
the same object (``isinstance`` and ``except`` hold). The routes
(``/sca/{id}``, ``/sca/{id}/confirm``) answer with ``Deprecation`` and
``Link`` headers and warn, and ``AUTH["SCA"]`` warns when a project sets
it. ``pytest -W error::domainkit.deprecation.DomainkitDeprecationWarning``
finds each use.
"""

import warnings
from typing import TYPE_CHECKING, Any, Final

from domainkit.deprecation import DomainkitDeprecationWarning

from . import _sca

if TYPE_CHECKING:
    from ._sca import InvalidTransaction as InvalidTransaction
    from ._sca import TransactionNotAuthorized as TransactionNotAuthorized
    from ._sca import confirm_transaction_with as confirm_transaction_with
    from ._sca import consume_authorization as consume_authorization
    from ._sca import request_authorization as request_authorization
    from ._sca import router as router
    from ._sca import sca_transaction as sca_transaction
    from .repositories import ScaChallenge as ScaChallenge

__all__ = [
    "InvalidTransaction",
    "ScaChallenge",
    "TransactionNotAuthorized",
    "confirm_transaction_with",
    "consume_authorization",
    "request_authorization",
    "router",
    "sca_transaction",
]

ACTIONS: Final = "domainkit.contrib.auth.actions"
INSTEAD: Final = {
    "InvalidTransaction": "validate the act's command (a 422 before it is asked for)",
    "ScaChallenge": f"{ACTIONS}.ActionAuthorization",
    "TransactionNotAuthorized": f"{ACTIONS}.ActionNotAuthorized",
    "confirm_transaction_with": f"{ACTIONS}.confirm_action_with",
    "consume_authorization": (
        f"{ACTIONS}.requires_authorization on the service that pays, "
        f"or {ACTIONS}.spend_authorization"
    ),
    "request_authorization": (
        f"an Action of the payment, and {ACTIONS}.request_action_authorization "
        "(or a ResourceRouter's POST <path>/authorization)"
    ),
    "router": f"{ACTIONS}.router (POST /authorizations/{{id}}/confirm)",
    "sca_transaction": f"{ACTIONS}.action_authorization",
}
"""What takes the place of each public name, for its warning."""
REMOVED_IN: Final = "domainkit 3.0"


def __getattr__(name: str) -> Any:  # noqa: ANN401 - whichever name auth.sca had.
    """``name`` of ``auth.sca``, the same object; warned of (2.15).

    A dunder, which tools ask any module for, reads through unwarned; a
    name the module lacks raises ``AttributeError``, unwarned.
    """
    value = getattr(_sca, name)
    if not (name.startswith("__") and name.endswith("__")):
        instead = INSTEAD.get(name, f"the names of {ACTIONS}")
        warnings.warn(
            f"{__name__}.{name} is deprecated: declare the payment as an Action "
            f'and use {instead}; see docs/upgrading.md, "Move from auth.sca to '
            f'action authorizations". auth.sca is removed in {REMOVED_IN}.',
            DomainkitDeprecationWarning,
            stacklevel=2,
        )
    return value
