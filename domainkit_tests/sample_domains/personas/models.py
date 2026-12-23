"""A user with a display name, a date of birth, and a shoe size of their own.

The display name and the date of birth are erased by default; the shoe
size, which no default erases, by the user's own ``erase_personal_data``.
"""

from datetime import date
from typing import Annotated, ClassVar

from domainkit.contrib.auth import AbstractUser
from domainkit.ddd import Personal


class Persona(AbstractUser):
    """The project's own user."""

    display_name: Annotated[str, Personal(of="id")] = ""
    birth_date: Annotated[date | None, Personal(of="id")] = None
    shoe_size: Annotated[int, Personal(of="id")] = 0

    ERASED_BY_HOOK: ClassVar[frozenset[str]] = AbstractUser.ERASED_BY_HOOK | {
        "shoe_size"
    }

    def erase_personal_data(self, fields: frozenset[str]) -> None:
        """Erase the shoe size, then what ``AbstractUser`` erases."""
        if "shoe_size" in fields:
            self.shoe_size = 0
        super().erase_personal_data(fields)
