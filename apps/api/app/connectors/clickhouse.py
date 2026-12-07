from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import clickhouse_connect
from clickhouse_connect.driver.client import Client
from clickhouse_connect.driver.exceptions import ClickHouseError

from app.config import get_settings
from app.connectors.base import (
    DatabaseConnector,
    ProfiledColumn,
    ProfiledTable,
    QueryLogSample,
    SchemaProfileResult,
    is_candidate_tenant_column,
    is_sensitive_pii_column,
)

__all__ = ["ClickHouseConnector", "rewrite_clickhouse_params"]

logger = logging.getLogger(__name__)


def rewrite_clickhouse_params(sql: str, params: dict[str, Any]) -> str:
    """Safely rewrite sqlglot ClickHouse / `:param` placeholders without prefix collisions."""
    if not params:
        return sql
    escaped_keys = "|".join(re.escape(k) for k in sorted(params, key=len, reverse=True))
    # Handles `{key: }`, `{key:}`, `{key:String}`, and `:key`
    pattern = re.compile(
        rf"\{{\s*({escaped_keys})\s*:[^}}]*\}}|(?<!:):({escaped_keys})(?![A-Za-z0-9_])"
    )
    return pattern.sub(lambda m: f"%({m.group(1) or m.group(2)})s", sql)


class ClickHouseConnector(DatabaseConnector):
    def __init__(
        self,
        *,
        host: str,
        port: int = 8123,
        username: str = "default",
        password: str = "",
        database: str = "default",
        connect_timeout_seconds: int = 5,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.database = database
        self.connect_timeout_seconds = connect_timeout_seconds

    def _client(self, *, send_receive_timeout: int = 15) -> Client:
        return clickhouse_connect.get_client(
            host=self.host,
            port=self.port,
            username=self.username,
            password=self.password,
            database=self.database,
            connect_timeout=self.connect_timeout_seconds,
            send_receive_timeout=send_receive_timeout,
        )

    async def list_schemas(self) -> list[str]:
        return await asyncio.to_thread(self._list_schemas_sync)

    def _list_schemas_sync(self) -> list[str]:
        client = self._client(send_receive_timeout=5)
        try:
            client.query("SELECT 1")
            return [self.database]
        finally:
            client.close()

    def _profile_sync(self) -> SchemaProfileResult:
        client = self._client(send_receive_timeout=15)
        try:
            tbl_res = client.query(
                """
                SELECT database, name, engine, sorting_key, partition_key, total_rows
                FROM system.tables
                WHERE database = %(db)s
                ORDER BY name
                """,
                parameters={"db": self.database},
            )
            tables: list[ProfiledTable] = []
            for row in tbl_res.result_rows:
                db_name, tbl_name, engine, sorting_key, partition_key, total_rows = row
                col_res = client.query(
                    """
                    SELECT name, type, is_in_primary_key
                    FROM system.columns
                    WHERE database = %(db)s AND table = %(tbl)s
                    ORDER BY position
                    """,
                    parameters={"db": db_name, "tbl": tbl_name},
                )
                cols: list[ProfiledColumn] = []
                for c in col_res.result_rows:
                    col_name, col_type, is_pk = c[0], str(c[1]), bool(c[2])
                    samples: list[Any] = []
                    if (
                        ("LowCardinality" in col_type or "Enum" in col_type or col_type == "String")
                        and not is_sensitive_pii_column(col_name)
                    ):
                        try:
                            # Safe identifier quoting via backticks (table/col come from system.columns)
                            safe_db = db_name.replace("`", "")
                            safe_tbl = tbl_name.replace("`", "")
                            safe_col = col_name.replace("`", "")
                            try:
                                s_res = client.query(
                                    f"SELECT DISTINCT `{safe_col}` FROM `{safe_db}`.`{safe_tbl}` LIMIT 10",
                                    settings={"readonly": 1, "max_execution_time": 3},
                                )
                            except ClickHouseError as exc:
                                if "is readonly" not in str(exc).lower():
                                    raise
                                s_res = client.query(
                                    f"SELECT DISTINCT `{safe_col}` FROM `{safe_db}`.`{safe_tbl}` LIMIT 10"
                                )
                            samples = [r[0] for r in s_res.result_rows if r[0] is not None]
                        except (ClickHouseError, OSError) as exc:
                            logger.warning(
                                "Skipping ClickHouse sample values for %s.%s.%s: %s",
                                db_name,
                                tbl_name,
                                col_name,
                                exc,
                            )
                            samples = []

                    cols.append(
                        ProfiledColumn(
                            column_name=col_name,
                            data_type=col_type,
                            is_primary_key=is_pk,
                            is_candidate_tenant_field=is_candidate_tenant_column(col_name),
                            sample_values=samples,
                        )
                    )

                tables.append(
                    ProfiledTable(
                        schema_name=db_name,
                        table_name=tbl_name,
                        row_count_estimate=int(total_rows) if total_rows is not None else None,
                        columns=cols,
                        engine_metadata={
                            "engine": engine,
                            "sorting_key": sorting_key,
                            "partition_key": partition_key,
                        },
                    )
                )

            # Mine historical SELECT patterns from ClickHouse system.query_log if permitted
            query_samples: list[QueryLogSample] = []
            try:
                try:
                    q_res = client.query(
                        """
                        SELECT query, count() AS cnt
                        FROM system.query_log
                        WHERE type = 'QueryFinish'
                          AND query_kind = 'Select'
                          AND has(databases, %(db)s)
                          AND position(lower(query), 'system.') = 0
                        GROUP BY query
                        ORDER BY cnt DESC
                        LIMIT 15
                        """,
                        parameters={"db": self.database},
                        settings={"readonly": 1, "max_execution_time": 3},
                    )
                except ClickHouseError as exc:
                    if "is readonly" not in str(exc).lower():
                        raise
                    q_res = client.query(
                        """
                        SELECT query, count() AS cnt
                        FROM system.query_log
                        WHERE type = 'QueryFinish'
                          AND query_kind = 'Select'
                          AND has(databases, %(db)s)
                          AND position(lower(query), 'system.') = 0
                        GROUP BY query
                        ORDER BY cnt DESC
                        LIMIT 15
                        """,
                        parameters={"db": self.database},
                    )
                query_samples = [
                    QueryLogSample(sql_text=str(r[0]), execution_count=int(r[1]))
                    for r in q_res.result_rows
                ]
            except (ClickHouseError, OSError) as exc:
                logger.info("ClickHouse query_log mining unavailable for %s: %s", self.database, exc)
                query_samples = []

            result = SchemaProfileResult(
                dialect="clickhouse",
                tables=tables,
                query_samples=query_samples,
            )
            result.schema_hash = result.compute_hash()
            return result
        finally:
            client.close()

    async def profile_schema(self) -> SchemaProfileResult:
        return await asyncio.to_thread(self._profile_sync)

    def _execute_sync(
        self, sql: str, params: dict[str, Any], timeout_seconds: int
    ) -> tuple[list[str], list[dict[str, Any]]]:
        ch_sql = rewrite_clickhouse_params(sql, params)
        max_rows = get_settings().max_query_row_limit

        client = self._client(send_receive_timeout=max(5, timeout_seconds + 2))
        try:
            try:
                result = client.query(
                    ch_sql,
                    parameters=params,
                    settings={
                        "readonly": 1,
                        "max_execution_time": timeout_seconds,
                        "max_result_rows": max_rows,
                    },
                )
            except ClickHouseError as exc:
                if "is readonly" not in str(exc).lower():
                    raise
                # The ClickHouse user profile already enforces readonly=1 server-side
                # (disallowing per-query setting overrides); execute directly under that profile.
                result = client.query(ch_sql, parameters=params)
            columns = list(result.column_names)
            rows = [dict(zip(columns, row, strict=False)) for row in result.result_rows]
            return columns, rows
        finally:
            client.close()

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        return await asyncio.to_thread(self._execute_sync, sql, params, timeout_seconds)
