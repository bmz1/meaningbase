from __future__ import annotations

import logging
import re
from typing import Any

import psycopg
from psycopg import sql as pg_sql_builder
from psycopg.rows import dict_row

from app.connectors.base import (
    DatabaseConnector,
    ForeignKeyInfo,
    ProfiledColumn,
    ProfiledTable,
    SchemaProfileResult,
    is_candidate_tenant_column,
    is_sensitive_pii_column,
)

__all__ = ["PostgresConnector", "rewrite_postgres_params"]

logger = logging.getLogger(__name__)

SAMPLEABLE_PG_TYPES = frozenset(
    {"text", "character varying", "character", "USER-DEFINED", "boolean"}
)


def rewrite_postgres_params(sql: str, params: dict[str, Any]) -> str:
    """Safely rewrite `:param` placeholders to psycopg `%(param)s` without prefix collisions."""
    if not params:
        return sql
    # Sort longest-first and match whole identifier tokens, skipping PostgreSQL `::type` casts.
    escaped_keys = "|".join(re.escape(k) for k in sorted(params, key=len, reverse=True))
    pattern = re.compile(rf"(?<!:):({escaped_keys})(?![A-Za-z0-9_])")
    return pattern.sub(lambda m: f"%({m.group(1)})s", sql)


class PostgresConnector(DatabaseConnector):
    def __init__(self, dsn: str, *, connect_timeout_seconds: int = 5, schemas: tuple[str, ...] = ()) -> None:
        self.dsn = dsn
        self.connect_timeout_seconds = connect_timeout_seconds
        self.schemas = schemas

    async def list_schemas(self) -> list[str]:
        async with (
            await psycopg.AsyncConnection.connect(
                self.dsn, connect_timeout=self.connect_timeout_seconds
            ) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute("SET LOCAL statement_timeout = '5000ms'")
            await cur.execute(
                """
                SELECT DISTINCT table_schema FROM information_schema.tables
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND table_type = 'BASE TABLE'
                ORDER BY table_schema
                """
            )
            return [row[0] for row in await cur.fetchall()]

    async def profile_schema(self) -> SchemaProfileResult:
        tables: list[ProfiledTable] = []
        async with (
            await psycopg.AsyncConnection.connect(
                self.dsn,
                connect_timeout=self.connect_timeout_seconds,
            ) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute("SET statement_timeout = '5000ms'")
            await cur.execute(
                """
                SELECT t.table_schema,
                       t.table_name,
                       GREATEST(COALESCE(c.reltuples::bigint, 0), 0) AS row_est
                FROM information_schema.tables t
                LEFT JOIN pg_catalog.pg_namespace n ON n.nspname = t.table_schema
                LEFT JOIN pg_catalog.pg_class c
                       ON c.relnamespace = n.oid AND c.relname = t.table_name
                WHERE t.table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND t.table_type = 'BASE TABLE'
                ORDER BY t.table_schema, t.table_name
                """
            )
            raw_tables = await cur.fetchall()

            for t in raw_tables:
                schema_name = t["table_schema"]
                if self.schemas and schema_name not in self.schemas:
                    continue
                table_name = t["table_name"]
                row_est = int(t["row_est"]) if t["row_est"] is not None else None

                # Primary key columns
                await cur.execute(
                    """
                    SELECT kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    WHERE tc.constraint_type = 'PRIMARY KEY'
                      AND tc.table_schema = %s
                      AND tc.table_name = %s
                    """,
                    (schema_name, table_name),
                )
                pk_cols = {r["column_name"] for r in await cur.fetchall()}

                # Foreign keys. Read from pg_constraint: information_schema.constraint_column_usage
                # only lists tables the connecting role owns, so a read-only account sees none.
                await cur.execute(
                    """
                    SELECT a.attname AS from_column,
                           rt.relname AS to_table,
                           ra.attname AS to_column
                    FROM pg_catalog.pg_constraint con
                    JOIN pg_catalog.pg_class t ON t.oid = con.conrelid
                    JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace
                    JOIN pg_catalog.pg_class rt ON rt.oid = con.confrelid
                    CROSS JOIN LATERAL unnest(con.conkey, con.confkey) AS k(from_attnum, to_attnum)
                    JOIN pg_catalog.pg_attribute a
                      ON a.attrelid = con.conrelid AND a.attnum = k.from_attnum
                    JOIN pg_catalog.pg_attribute ra
                      ON ra.attrelid = con.confrelid AND ra.attnum = k.to_attnum
                    WHERE con.contype = 'f'
                      AND n.nspname = %s
                      AND t.relname = %s
                    ORDER BY con.conname, k.from_attnum
                    """,
                    (schema_name, table_name),
                )
                fks = [
                    ForeignKeyInfo(
                        from_column=r["from_column"],
                        to_table=r["to_table"],
                        to_column=r["to_column"],
                    )
                    for r in await cur.fetchall()
                ]

                # Columns
                await cur.execute(
                    """
                    SELECT column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s
                    ORDER BY ordinal_position
                    """,
                    (schema_name, table_name),
                )
                raw_cols = await cur.fetchall()

                cols: list[ProfiledColumn] = []
                for c in raw_cols:
                    col_name = c["column_name"]
                    data_type = c["data_type"]
                    samples: list[Any] = []

                    if (
                        data_type in SAMPLEABLE_PG_TYPES
                        and not is_sensitive_pii_column(col_name)
                        and col_name not in pk_cols
                    ):
                        sample_q = pg_sql_builder.SQL(
                            "SELECT DISTINCT val FROM ("
                            "SELECT {col} AS val FROM {sch}.{tbl} WHERE {col} IS NOT NULL LIMIT 1000"
                            ") AS _mb_sample LIMIT 10"
                        ).format(
                            col=pg_sql_builder.Identifier(col_name),
                            sch=pg_sql_builder.Identifier(schema_name),
                            tbl=pg_sql_builder.Identifier(table_name),
                        )
                        try:
                            # Use SAVEPOINT so a failed sample never aborts the outer transaction
                            async with conn.transaction():
                                await cur.execute(sample_q)
                                samples = [r["val"] for r in await cur.fetchall()]
                        except (psycopg.Error, OSError) as exc:
                            logger.warning(
                                "Skipping sample values for %s.%s.%s: %s",
                                schema_name,
                                table_name,
                                col_name,
                                exc,
                            )
                            samples = []

                    cols.append(
                        ProfiledColumn(
                            column_name=col_name,
                            data_type=data_type,
                            is_nullable=(c["is_nullable"] == "YES"),
                            is_primary_key=(col_name in pk_cols),
                            is_candidate_tenant_field=is_candidate_tenant_column(col_name),
                            sample_values=samples,
                        )
                    )

                tables.append(
                    ProfiledTable(
                        schema_name=schema_name,
                        table_name=table_name,
                        row_count_estimate=row_est,
                        columns=cols,
                        foreign_keys=fks,
                    )
                )

        result = SchemaProfileResult(dialect="postgres", tables=tables)
        result.schema_hash = result.compute_hash()
        return result

    async def execute_readonly(
        self, sql: str, params: dict[str, Any], *, timeout_seconds: int = 15
    ) -> tuple[list[str], list[dict[str, Any]]]:
        pg_sql = rewrite_postgres_params(sql, params)
        timeout_ms = max(1, int(timeout_seconds)) * 1000

        async with (
            await psycopg.AsyncConnection.connect(
                self.dsn,
                connect_timeout=self.connect_timeout_seconds,
            ) as conn,
            conn.transaction(),
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute("SET TRANSACTION READ ONLY")
            await cur.execute(
                pg_sql_builder.SQL("SET LOCAL statement_timeout = {}").format(
                    pg_sql_builder.Literal(f"{timeout_ms}ms")
                )
            )
            await cur.execute(pg_sql.encode("utf-8"), params)
            rows = await cur.fetchall()
            columns = [desc.name for desc in (cur.description or [])]
            return columns, [dict(r) for r in rows]
