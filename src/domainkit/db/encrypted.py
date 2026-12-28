"""Columns encrypted at rest: sealed by the ORM, bound to their row.

A field marked ``Encrypted`` (``domainkit.ddd``) is stored in an
``EncryptedType`` column: text that holds the value sealed with
AES-256-GCM under a data key of the process's key ring (``domainkit.keys.ring``,
from ``KEYS``), never the value::

    card = Table(
        "payments_cards", metadata,
        Column("id", Uuid, primary_key=True),
        Column("holder_id", Uuid, nullable=False),
        *EncryptedColumns("number", subject="holder_id", blind_index=True),
        Column("version", Integer, nullable=False),
    )

``table_for`` derives the same columns for ``Annotated[str | None,
Encrypted(subject="holder_id", blind_index=True)]``. ``map_imperatively``
then seals each changed value as its row is written, and opens it as the
row is loaded, so the aggregate holds the value and the database its
ciphertext. A sealed value is bound to its table, column, and row (its
primary key): copied to another row or column it does not open. Its key
is named in it (``dk1:k.<id>:`` or ``dk1:s.<id>:``), so the ring can
change keys while older values stay readable.

With ``subject``, the value is sealed under the key of the person the
``subject`` column names (``Encrypted(subject=...)``); erasing that person
destroys the key, and the value reads as None from then on.

An encrypted column is not queryable by value: its ciphertexts differ for
equal values. A query can ask whether it is None; with ``blind_index``,
whether it equals a value, through the ``<name>_index`` column, which
holds an HMAC of the value under a key derived from the current data key
(``<key id>:<32 hex digits>``). The index leaks which rows hold equal
values, and lets whoever holds the data keys test a guessed value: see
``docs/contrib/keys.md``. Raw SQL, fixtures (``dumpdata``), and backups
see only ciphertext and indexes. See ADR 0120.
"""

import base64
import binascii
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast
from weakref import WeakKeyDictionary

from sqlalchemy import (
    Column,
    ColumnElement,
    Index,
    String,
    Table,
    Text,
    and_,
    event,
    select,
)
from sqlalchemy.engine import Connection, Dialect, Result, Transaction
from sqlalchemy.orm import Mapper, ORMExecuteState, QueryContext, Session, attributes
from sqlalchemy.orm.attributes import instance_state, set_committed_value
from sqlalchemy.orm.base import PASSIVE_NO_INITIALIZE
from sqlalchemy.orm.exc import UnmappedColumnError
from sqlalchemy.sql.schema import SchemaItem
from sqlalchemy.types import TypeDecorator

from domainkit.ddd.fields import InvalidQuery, primitive, wrapped_field
from domainkit.exceptions import ImproperlyConfigured

if TYPE_CHECKING:
    from domainkit.keys.ring import Keyring

__all__ = [
    "Ciphertext",
    "EncryptedColumns",
    "EncryptedType",
    "Plaintext",
    "lookup",
]

INDEX: Final = "blind_index"
"""The ``info`` key of a blind index column: the name of the column it indexes."""
INDEX_SUFFIX: Final = "_index"
INDEX_LENGTH: Final = 72
"""Room for ``<key id, up to 32>:<32 hex digits>``, and some to spare."""
_PENDING: Final = "domainkit.encrypted.pending"
"""The ``Session.info`` key of the values sealed in a flush, until written."""
_FIELDS: WeakKeyDictionary[Mapper[Any], tuple["_Field", ...]] = WeakKeyDictionary()
"""Each mapper's encrypted attributes, read once."""
_KEYS: Final = "domainkit.encrypted.attributes"
"""Where a mapped class's manager keeps its encrypted attributes (its ``info``)."""
_OPENING: Final = "domainkit.encrypted.opening"
"""The ``Session.info`` key of the queries running whose rows wait to be opened:
for each, the values sealed for subjects its rows loaded (PERF-22)."""
_FOR_SUBJECTS: set[type] = set()
"""The mapped classes with a value sealed for a subject: their queries open
their rows together, once loaded."""

type _Waiting = tuple[object, "_Field", Mapper[Any], str, bytes]
"""A loaded value sealed for a subject: the object, its field, its mapper,
the sealed text, and its context."""


class Ciphertext(str):
    """A sealed value, as an ``EncryptedType`` column holds it.

    What the column gives back, and the only text it takes: a plain
    string bound to it is refused, so a query cannot compare ciphertext
    with a value by mistake.
    """

    __slots__ = ()


@dataclass(frozen=True, slots=True, repr=False)
class Plaintext:
    """A value a fixture gives in clear (``{"plaintext": ...}``), sealed as it loads."""

    value: object

    def __repr__(self) -> str:
        """Never the value."""
        return "Plaintext(<hidden>)"


class EncryptedType(TypeDecorator[Any]):
    """Text holding a value sealed under the key ring (see the module).

    ``kind`` is the class of the values: ``str``, ``bytes``, or a value
    object with one field of either (or of such an object). ``subject``
    names the column whose value identifies the person the value is
    about; ``blind_index`` names the column of its blind index.
    """

    impl = Text
    cache_ok = True

    def __init__(
        self,
        kind: type = str,
        *,
        subject: str | None = None,
        blind_index: str | None = None,
    ) -> None:
        """Store ``kind`` values, sealed for ``subject``'s key if given.

        Raises:
            TypeError: ``kind`` is not text, bytes, or a value object of one.
        """
        super().__init__()
        self.kind = kind
        self.subject = subject
        self.blind_index = blind_index
        self._chain = _chain(kind)

    def __repr__(self) -> str:
        """``EncryptedType(str, subject='holder_id')``."""
        options = "".join(
            f", {name}={value!r}"
            for name, value in (
                ("subject", self.subject),
                ("blind_index", self.blind_index),
            )
            if value is not None
        )
        return f"EncryptedType({self.kind.__name__}{options})"

    def process_bind_param(self, value: object, dialect: Dialect) -> str | None:
        """The sealed text; a value in clear is refused.

        Raises:
            TypeError: ``value`` is not sealed: the ORM seals what it writes,
                and a query cannot compare a value with ciphertext.
        """
        if value is None:
            return None
        if isinstance(value, Ciphertext):
            return str(value)
        raise TypeError(
            "An encrypted column holds sealed values only: the ORM seals what "
            "an aggregate holds, and a query can compare it only with None, or "
            "by equality through its blind index (domainkit.db.encrypted.lookup)."
        )

    def process_result_value(
        self, value: object, dialect: Dialect
    ) -> Ciphertext | None:
        """The sealed text, marked as such; the ORM opens it on load."""
        return None if value is None else Ciphertext(str(value))

    def to_bytes(self, value: object) -> bytes:
        """The bytes sealed for ``value``: text as UTF-8; a value object's field.

        Raises:
            TypeError: ``value`` is not of the column's kind.
        """
        for cls, field in self._chain[:-1]:
            if isinstance(value, cls):
                value = getattr(value, field)
        if isinstance(value, str) and self._chain[-1][0] is str:
            return value.encode("utf-8", "surrogatepass")
        if isinstance(value, bytes) and self._chain[-1][0] is bytes:
            return value
        raise TypeError(
            f"An encrypted column of {self.kind.__name__} takes "
            f"{self.kind.__name__}, not {type(value).__name__}."
        )

    def from_bytes(self, data: bytes) -> object:
        """The value ``data`` holds, as the column's kind."""
        value: object = (
            data.decode("utf-8", "surrogatepass") if self._chain[-1][0] is str else data
        )
        for cls, _ in reversed(self._chain[:-1]):
            value = cls(value)
        return value

    def to_json(self, value: object) -> object:
        """A value in a fixture: text as it is, bytes as base64."""
        data = self.to_bytes(value)
        if self._chain[-1][0] is str:
            return data.decode("utf-8", "surrogatepass")
        return base64.b64encode(data).decode()

    def from_json(self, value: object) -> object:
        """What ``to_json`` wrote, as the column's kind.

        Raises:
            ValueError: It is not text (and base64, for bytes).
        """
        if not isinstance(value, str):
            raise ValueError("not text")
        if self._chain[-1][0] is str:
            return self.from_bytes(value.encode("utf-8", "surrogatepass"))
        try:
            return self.from_bytes(base64.b64decode(value, validate=True))
        except binascii.Error:
            raise ValueError("not base64") from None


def _chain(kind: type) -> tuple[tuple[type, str], ...]:
    """The value objects ``kind`` wraps, outside in, then ``str`` or ``bytes``.

    Raises:
        TypeError: It ends in neither.
    """
    chain: list[tuple[type, str]] = []
    current = kind
    while (inner := wrapped_field(current)) is not None and isinstance(
        inner.kind, type
    ):
        chain.append((current, inner.name))
        current = inner.kind
    if current not in {str, bytes}:
        raise TypeError(
            f"An encrypted field holds text or bytes (or a value object of "
            f"them), not {kind.__name__}."
        )
    chain.append((current, ""))
    return tuple(chain)


class EncryptedColumns:
    """The column of an encrypted field, and its blind index if it has one.

    Pass them to a ``Table`` (``*EncryptedColumns("number")``): ``<name>``
    holds the sealed value (``EncryptedType``), and with ``blind_index``,
    ``<name>_index`` the value's blind index, indexed.
    """

    def __init__(
        self,
        name: str,
        kind: type = str,
        *,
        subject: str | None = None,
        blind_index: bool = False,
        nullable: bool = True,
    ) -> None:
        """Describe the columns of the encrypted field ``name``."""
        index = f"{name}{INDEX_SUFFIX}" if blind_index else None
        self.value: Column[Any] = Column(
            name,
            EncryptedType(kind, subject=subject, blind_index=index),
            nullable=nullable,
        )
        self.index: Column[str] | None = None
        if index is not None:
            self.index = Column(index, String(INDEX_LENGTH), info={INDEX: name})

    def __iter__(self) -> Iterator[SchemaItem]:
        """The value column, then the index column and its index."""
        yield self.value
        if self.index is not None:
            yield self.index
            yield Index(None, self.index)


def encrypted_columns(table: Table) -> list[Column[Any]]:
    """The encrypted columns of ``table``."""
    return [
        column for column in table.columns if isinstance(column.type, EncryptedType)
    ]


def index_properties(table: Table, given: Mapping[str, Any]) -> dict[str, Any]:
    """The blind index columns of ``table``, mapped to private attributes.

    ``_<column>`` (``_number_index``), unless ``given`` maps one.
    """
    return {
        f"_{column.name}": column
        for column in table.columns
        if INDEX in column.info and f"_{column.name}" not in given
    }


def context(column: Column[Any], identity: Sequence[object]) -> bytes:
    """What a value of ``column`` in the row ``identity`` (its key) is sealed for.

    The table, the column, and each part of the key as it prints (an id
    object as the id it wraps), as a JSON array: no part can run into the
    next, so two rows of a composite key never share a context (SEC-15a-5).
    """
    parts = [str(primitive(part)) for part in identity]
    document = [column.table.name, column.name, parts]
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8", "surrogatepass"
    )


def index_context(column: Column[Any]) -> bytes:
    """What a blind index of ``column`` is made for: its table and column, no row."""
    return f"{column.table.name}\x00{column.name}".encode()


def lookup(column: Column[Any], values: Sequence[object]) -> ColumnElement[bool]:
    """The rows whose ``column`` equals one of ``values``, through its blind index.

    Each value is hashed under every data key of the ring, so rows not yet
    moved to the current key still match.

    Raises:
        InvalidQuery: ``column`` has no blind index.
    """
    type_ = cast("EncryptedType", column.type)
    if type_.blind_index is None:
        raise InvalidQuery(
            f"{column.table.name}.{column.name} is encrypted without a blind "
            "index: a query can only ask whether it is None."
        )
    ring = keyring()
    where = index_context(column)
    hashes = [
        index
        for value in values
        for index in ring.blind_indexes(type_.to_bytes(value), where)
    ]
    return column.table.c[type_.blind_index].in_(hashes)


def seal_row(
    connection: Connection, table: Table, row: Mapping[str, Any]
) -> dict[str, Any]:
    """``row`` of ``table``, its ``Plaintext`` values sealed and their indexes made.

    For rows written without the ORM, as ``loaddata`` writes a fixture's
    values given in clear: each is bound to the row's primary key, and
    sealed for the subject its column names.

    Raises:
        ImproperlyConfigured: The row lacks part of its primary key.
    """
    sealed = dict(row)
    for column in encrypted_columns(table):
        value = sealed.get(column.name)
        if not isinstance(value, Plaintext):
            continue
        type_ = cast("EncryptedType", column.type)
        identity = [sealed.get(key.name) for key in table.primary_key.columns]
        if any(part is None for part in identity):
            raise ImproperlyConfigured(
                f"{table.name}.{column.name} is bound to its row's primary key, "
                "which this row lacks."
            )
        index = None
        if value.value is None:
            sealed[column.name] = None
        else:
            ring = keyring()
            data = type_.to_bytes(value.value)
            subject = sealed.get(type_.subject) if type_.subject else None
            sealed[column.name] = Ciphertext(
                ring.seal(
                    data,
                    context(column, identity),
                    connection=connection,
                    subject=None if subject is None else str(primitive(subject)),
                )
            )
            index = ring.blind_index(data, index_context(column))
        if type_.blind_index is not None:
            sealed[type_.blind_index] = index
    return sealed


def hold_subject_keys(
    connection: Connection, table: Table, rows: Sequence[Mapping[Any, Any]]
) -> None:
    """Read the keys of the subjects ``rows`` were sealed for, together.

    ``open_row`` then finds them held: a dump of N people's rows reads their
    keys in one statement, not N (PERF-22).
    """
    from domainkit.keys.ring import SUBJECT, sealed_key

    key_ids = [
        found[1]
        for column in encrypted_columns(table)
        for row in rows
        if (value := row.get(column.name)) is not None
        and (found := sealed_key(str(value))) is not None
        and found[0] == SUBJECT
    ]
    if key_ids:
        keyring().subject_keys_by_id(connection, key_ids)


def open_row(
    connection: Connection, table: Table, row: Mapping[str, Any]
) -> dict[str, Any]:
    """The values of ``row``'s encrypted columns, opened: None where shredded.

    For reads without the ORM, as ``dumpdata --decrypt`` reads.

    Raises:
        DecryptionFailed: A value does not open.
    """
    opened: dict[str, Any] = {}
    ring = keyring()
    for column in encrypted_columns(table):
        value = row.get(column.name)
        if value is None:
            opened[column.name] = None
            continue
        identity = [row[key.name] for key in table.primary_key.columns]
        data = ring.open(str(value), context(column, identity), connection=connection)
        type_ = cast("EncryptedType", column.type)
        opened[column.name] = None if data is None else type_.from_bytes(data)
    return opened


@dataclass(frozen=True, slots=True)
class _Field:
    """One encrypted attribute of a mapped class, and the attributes it depends on."""

    key: str
    column: Column[Any]
    type: EncryptedType
    subject: str | None
    """The attribute naming the subject, if sealed for one."""
    index: str | None
    """The attribute holding the blind index, if there is one."""


def keyring() -> "Keyring":
    """The process's key ring (``domainkit.keys.ring``, imported on first use).

    A project that encrypts no field never imports the key ring (ADR 0104,
    PERF-31).
    """
    from domainkit.keys.ring import keyring as ring

    return ring()


def watch(class_: type, table: Table) -> None:
    """Seal and open ``class_``'s encrypted attributes as its rows are written, read."""
    if not encrypted_columns(table):
        return
    event.listen(class_, "before_insert", _seal)
    event.listen(class_, "before_update", _seal)
    event.listen(class_, "after_insert", _restore)
    event.listen(class_, "after_update", _restore)
    event.listen(class_, "load", _open)
    event.listen(class_, "refresh", _refreshed)
    if any(
        cast("EncryptedType", column.type).subject is not None
        for column in encrypted_columns(table)
    ):
        _FOR_SUBJECTS.add(class_)


def _fields(mapper: Mapper[Any]) -> tuple[_Field, ...]:
    """The encrypted attributes of ``mapper``, read once.

    Raises:
        ImproperlyConfigured: A subject or index column is not mapped.
    """
    if (found := _FIELDS.get(mapper)) is not None:
        return found
    fields = []
    for column in encrypted_columns(cast("Table", mapper.local_table)):
        type_ = cast("EncryptedType", column.type)
        fields.append(
            _Field(
                mapper.get_property_by_column(column).key,
                column,
                type_,
                _attribute(mapper, column, type_.subject),
                _attribute(mapper, column, type_.blind_index),
            )
        )
    _FIELDS[mapper] = found = tuple(fields)
    return found


def _attribute(
    mapper: Mapper[Any], column: Column[Any], name: str | None
) -> str | None:
    """The attribute the column ``name`` of ``column``'s table is mapped to.

    Raises:
        ImproperlyConfigured: The table has no such column, or it is not mapped.
    """
    if name is None:
        return None
    table = column.table
    try:
        return mapper.get_property_by_column(table.c[name]).key
    except KeyError:
        raise ImproperlyConfigured(
            f"{table.name}.{column.name} names the column {name!r}, which "
            f"{table.name} does not have."
        ) from None
    except UnmappedColumnError as exc:
        raise ImproperlyConfigured(
            f"{table.name}.{column.name} names the column {name!r}, which "
            f"{mapper.class_.__name__} does not map."
        ) from exc


def _identity(mapper: Mapper[Any], target: object) -> list[object]:
    """The primary key of ``target``.

    Raises:
        ImproperlyConfigured: Part of it is missing: an encrypted value is
            bound to its row, so the row needs its key before it is written.
    """
    identity = list(mapper.primary_key_from_instance(target))
    if any(part is None for part in identity):
        raise ImproperlyConfigured(
            f"{mapper.class_.__name__} has encrypted fields, which are bound to "
            "the row's primary key: give it its id before saving it, rather than "
            "letting the database number it."
        )
    return identity


def _changed(target: object, field: _Field, mapper: Mapper[Any]) -> bool:
    """Whether the value, its subject, or the row's key changed since loaded."""
    keys = [field.key, *([field.subject] if field.subject else [])]
    keys += [mapper.get_property_by_column(column).key for column in mapper.primary_key]
    return any(_history(target, key).has_changes() for key in keys)


def _history(target: object, key: str) -> attributes.History:
    """The changes of ``key`` since loaded, without loading what is not."""
    return attributes.get_history(target, key, PASSIVE_NO_INITIALIZE)


def _seal(mapper: Mapper[Any], connection: Connection, target: object) -> None:
    """Seal each new or changed value of ``target`` before its row is written.

    The attribute holds the ``Ciphertext`` while the statement runs, and
    the value again once it ran (``_restore``), or the flush failed.
    """
    state = instance_state(target)
    session = cast("Session", state.session)  # Flushing: it has one.
    ring = None
    for field in _fields(mapper):
        if state.has_identity and not _changed(target, field, mapper):
            continue
        value = state.dict.get(field.key)
        loaded = field.key in state.dict and not isinstance(value, Ciphertext)
        if not (loaded or _history(target, field.key).has_changes()):
            # Not loaded (load_only, defer), or loaded sealed during the
            # flush: read what the row holds, under its stored key.
            value = _stored_value(mapper, connection, target, field)
        if isinstance(value, Ciphertext):
            continue
        index = None
        if value is not None:
            ring = ring or keyring()
            data = field.type.to_bytes(value)
            subject = getattr(target, field.subject) if field.subject else None
            sealed = ring.seal(
                data,
                context(field.column, _identity(mapper, target)),
                connection=connection,
                subject=None if subject is None else str(primitive(subject)),
            )
            session.info.setdefault(_PENDING, []).append((target, field.key, value))
            setattr(target, field.key, Ciphertext(sealed))
            if field.index is not None:
                index = ring.blind_index(data, index_context(field.column))
                if field.subject is not None:
                    _wrote(connection, field.column.table)
        if field.index is not None:
            setattr(target, field.index, index)


def _stored_value(
    mapper: Mapper[Any], connection: Connection, target: object, field: _Field
) -> object:
    """The value the row of ``target`` holds in ``field``, opened.

    Read under the row's key as stored (before a change of it in this
    flush), so a value that was not loaded is sealed again, not lost
    (SEC-15a-1). None where the row holds none, or its key is destroyed.
    """
    stored: list[object] = []
    for column in mapper.primary_key:
        history = _history(target, mapper.get_property_by_column(column).key)
        stored.append([*history.deleted, *history.unchanged][0])
    condition = and_(
        *(
            column == part
            for column, part in zip(mapper.primary_key, stored, strict=True)
        )
    )
    text = connection.execute(select(field.column).where(condition)).scalar()
    if text is None:
        return None
    opened = keyring().open(text, context(field.column, stored), connection=connection)
    return None if opened is None else field.type.from_bytes(opened)


def encrypted_attributes(mapper: Mapper[Any]) -> frozenset[str]:
    """The attributes of ``mapper`` stored encrypted; empty for one without.

    Kept in its class manager's ``info``, with the mapper they were read
    from (a class mapped again reads them again): ``get`` asks it of each
    aggregate it loads.
    """
    kept = mapper.class_manager.info
    entry: tuple[Mapper[Any], frozenset[str]] | None = kept.get(_KEYS)
    if entry is None or entry[0] is not mapper:
        entry = kept[_KEYS] = (mapper, frozenset(f.key for f in _fields(mapper)))
    return entry[1]


def guarded_attributes(mapper: Mapper[Any]) -> frozenset[str]:
    """What a statement may not set past the ORM's events, by attribute and column.

    The encrypted attributes, their blind indexes, the attributes naming
    their subjects, and the primary key: each is sealed, made, or bound
    to as the ORM writes a row. Empty for a mapper without encrypted fields.
    """
    if not encrypted_columns(cast("Table", mapper.local_table)):
        return frozenset()
    names: set[str] = set()
    for field in _fields(mapper):
        names.update(
            name for name in (field.key, field.subject, field.index) if name is not None
        )
    for column in mapper.primary_key:
        names.add(mapper.get_property_by_column(column).key)
    columns = {
        column.name
        for column in mapper.columns
        if isinstance(column, Column)
        and mapper.get_property_by_column(column).key in names
    }
    return frozenset(names | columns)


@event.listens_for(Session, "do_orm_execute")
def _refuse_bulk_writes(state: ORMExecuteState) -> None:
    """Refuse an ORM ``update()`` that sets what only the mapper's events may.

    A bulk statement runs no ``before_update``: it would leave a value
    under its old subject's key, or a blind index beside a cleared value
    (SEC-15a-1). ``update_rows`` writes such changes through the ORM.

    Raises:
        InvalidQuery: The statement sets an encrypted attribute, its index,
            its subject, or the primary key.
    """
    mapper = state.bind_mapper
    if not state.is_update or mapper is None:
        return
    guarded = guarded_attributes(mapper)
    statement = state.statement
    values = dict(getattr(statement, "_values", None) or {})
    values.update(getattr(statement, "_ordered_values", None) or ())
    names = {str(getattr(key, "key", key)) for key in values}
    if refused := sorted(names & guarded):
        raise InvalidQuery(
            f"An update() of {mapper.class_.__name__} cannot set {', '.join(refused)}: "
            "encrypted values are sealed, and bound to their subject and row, as "
            "the ORM writes each row. Load the aggregates and change them, or use "
            "the repository's update_rows."
        )


_written: WeakKeyDictionary[Transaction, set[Table]] = WeakKeyDictionary()
"""The tables each open transaction wrote a blind index of a subject's value to."""


def _wrote(connection: Connection, table: Table) -> None:
    """Remember that the transaction indexed a subject's value in ``table``."""
    transaction = cast("Transaction", connection.get_transaction())  # Flushing.
    _written.setdefault(transaction, set()).add(table)


def indexed_tables(connection: Connection) -> frozenset[Table]:
    """The tables the connection's transaction wrote subjects' blind indexes to."""
    transaction = cast("Transaction", connection.get_transaction())  # Committing.
    return frozenset(_written.get(transaction, ()))


def _restore(mapper: Mapper[Any], connection: Connection, target: object) -> None:
    """Give ``target`` its values back once its row is written."""
    session = cast("Session", instance_state(target).session)  # Just flushed in it.
    pending = session.info.get(_PENDING, [])
    for entry in [entry for entry in pending if entry[0] is target]:
        pending.remove(entry)
        set_committed_value(target, entry[1], entry[2])


@event.listens_for(Session, "after_soft_rollback")
def _rolled_back(session: Session, previous_transaction: object) -> None:
    """Give back the values a failed flush left sealed in their attributes."""
    for target, key, value in session.info.pop(_PENDING, []):
        set_committed_value(target, key, value)


@event.listens_for(Session, "do_orm_execute")
def _open_together(state: ORMExecuteState) -> Result[Any] | None:
    """Run a query of rows sealed for subjects, then open its rows together.

    Each row's values sealed for a subject wait while the query loads
    (``_open``); once it has, their subjects' keys are read in one
    statement (``Keyring.subject_keys_by_id``) and the values opened, so a
    page of N people costs one more statement, not N (PERF-22). A streamed
    query (``stream_results``, which ``yield_per`` sets) opens each row as
    it loads.
    """
    options = state.execution_options
    if (
        not _FOR_SUBJECTS  # No model seals for subjects: every query is free of it.
        or not state.is_select
        or options.get("stream_results")  # yield_per sets it too.
        or not any(
            mapper.class_ in _FOR_SUBJECTS
            for each in state.all_mappers
            for mapper in each.iterate_to_root()
        )
    ):
        return None
    session = state.session
    queries: list[list[_Waiting]] = session.info.setdefault(_OPENING, [])
    waiting: list[_Waiting] = []
    queries.append(waiting)
    try:
        loaded = state.invoke_statement().freeze()
    finally:
        queries.remove(waiting)
    _open_waiting(session, waiting)
    return loaded()


def _open_waiting(session: Session, waiting: Sequence[_Waiting]) -> None:
    """Open the values ``waiting``, their subjects' keys read together per mapper."""
    from domainkit.keys.ring import sealed_key

    ring = keyring()
    by_mapper: dict[Mapper[Any], list[_Waiting]] = {}
    for entry in waiting:
        by_mapper.setdefault(entry[2], []).append(entry)
    for mapper, entries in by_mapper.items():
        connection = session.connection(bind_arguments={"mapper": mapper})
        keys = ring.subject_keys_by_id(
            connection, [cast("tuple[str, str]", sealed_key(e[3]))[1] for e in entries]
        )
        for target, field, _, value, where in entries:
            opened = ring.open(value, where, connection=connection, subject_keys=keys)
            set_committed_value(
                target,
                field.key,
                None if opened is None else field.type.from_bytes(opened),
            )


def _open(target: object, context_: QueryContext) -> None:
    """Open each sealed value of a row just loaded.

    A value sealed for a subject, loaded by a query ``_open_together``
    runs, waits for the query's other rows, to be opened with them.
    """
    from domainkit.keys.ring import SUBJECT, sealed_key

    state = instance_state(target)
    mapper = state.mapper
    session = context_.session
    queries: list[list[_Waiting]] = session.info.get(_OPENING) or []
    for field in _fields(mapper):
        value = state.dict.get(field.key)
        if not isinstance(value, Ciphertext) or field.key in state.committed_state:
            continue  # In clear, or changed: sealed for this flush, not loaded.
        sealed = sealed_key(value)
        where = context(field.column, _identity(mapper, target))
        for_subject = sealed is not None and sealed[0] == SUBJECT
        if for_subject and queries:
            queries[-1].append((target, field, mapper, value, where))
            continue
        connection = (
            session.connection(bind_arguments={"mapper": mapper})
            if for_subject
            else None
        )
        opened = keyring().open(value, where, connection=connection)
        set_committed_value(
            target, field.key, None if opened is None else field.type.from_bytes(opened)
        )


def _refreshed(target: object, context_: QueryContext, attrs: object) -> None:
    """Open the sealed values a refresh loaded."""
    _open(target, context_)
