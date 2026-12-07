"""The agent sees statement-level database errors (to fix its SQL) but never connection details."""

from __future__ import annotations

import psycopg
from clickhouse_connect.driver.exceptions import ClickHouseError

from app.sql_engine.governed_sql_capability import _database_error_hint


def test_undefined_column_is_returned_to_the_agent() -> None:
    exc = psycopg.errors.UndefinedColumn('column "agee" does not exist\nLINE 1: SELECT agee')
    assert _database_error_hint(exc) == 'column "agee" does not exist'


def test_data_exception_is_returned_to_the_agent() -> None:
    exc = psycopg.errors.InvalidTextRepresentation('invalid input syntax for type integer: "x"')
    assert _database_error_hint(exc) == 'invalid input syntax for type integer: "x"'


def test_connection_errors_are_never_returned() -> None:
    exc = psycopg.OperationalError('connection to server at "10.0.0.5", port 5432 failed: password')
    assert _database_error_hint(exc) is None


def test_timeouts_and_other_drivers_are_never_returned() -> None:
    assert _database_error_hint(psycopg.errors.QueryCanceled("canceling statement")) is None
    assert _database_error_hint(TimeoutError()) is None
    assert _database_error_hint(ClickHouseError("Code: 47. Unknown identifier")) is None


def test_hint_is_truncated() -> None:
    exc = psycopg.errors.SyntaxError("syntax error " + "x" * 1000)
    hint = _database_error_hint(exc)
    assert hint is not None
    assert len(hint) == 240


def test_empty_message_returns_none() -> None:
    assert _database_error_hint(psycopg.errors.SyntaxError("")) is None
