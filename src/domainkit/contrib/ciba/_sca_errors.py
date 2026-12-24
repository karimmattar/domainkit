"""The refusals of the phone's transactions routes: deprecated with auth.sca.

Only ``/app-sign-in/transactions/{id}`` raises them. Their public paths,
``domainkit.contrib.ciba`` and ``domainkit.contrib.ciba.exceptions``, warn
when read (2.17); 3.0 removes them with the routes.
"""

from fastapi import status

from domainkit.http.errors import APIError


class TransactionClosed(APIError):
    """The transaction was confirmed or used already, or expired (409)."""

    def __init__(self) -> None:
        """Use status 409 and the code ``transaction_closed``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "This transaction was confirmed already, or expired; start it again.",
            code="transaction_closed",
        )


class TransactionNeedsOtherFactors(APIError):
    """``AUTH.SCA.METHODS`` asks for more than the phone's key proves (409).

    A bound device proves ``hwk``, which stands for an authenticator's code
    (``otp``) and nothing else: confirm with ``/sca/{id}/confirm`` instead.
    """

    def __init__(self) -> None:
        """Use status 409 and the code ``transaction_needs_other_factors``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "This transaction needs your password too: confirm it on this page.",
            code="transaction_needs_other_factors",
        )
