"""The custom user's table."""

from sqlalchemy import Column, Date, Integer, String, Table

from domainkit.contrib.auth.tables import abstract_user_columns
from domainkit.db import metadata

personas = Table(
    "personas_users",
    metadata,
    *abstract_user_columns(),
    Column("display_name", String(64), nullable=False),
    Column("birth_date", Date, nullable=True),
    Column("shoe_size", Integer, nullable=False),
    info={"domain": "personas"},
)
