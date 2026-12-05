import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from psycopg.rows import dict_row


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    udt_name: str
    char_max: int | None
    precision: int | None
    scale: int | None
    nullable: bool
    has_default: bool


@dataclass
class TableInfo:
    name: str
    columns: dict[str, ColumnInfo]
    uniques: list[tuple[str, ...]]
    indexes: list[tuple[str, ...]] = field(default_factory=list)


async def read_tables(conn, schema: str) -> dict[str, TableInfo]:
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            "SELECT c.table_name, c.column_name, c.data_type, c.udt_name, "
            "c.character_maximum_length, c.numeric_precision, c.numeric_scale, c.is_nullable, "
            "c.column_default, c.is_identity, c.is_generated "
            "FROM information_schema.columns c "
            "JOIN information_schema.tables t USING (table_catalog, table_schema, table_name) "
            "WHERE c.table_schema = %s AND t.table_type = 'BASE TABLE' "
            "ORDER BY c.table_name, c.ordinal_position",
            (schema,),
        )
        tables = {}
        for row in await cursor.fetchall():
            table = tables.setdefault(row["table_name"], TableInfo(row["table_name"], {}, []))
            name = row["column_name"]
            table.columns[name] = ColumnInfo(
                name,
                row["data_type"],
                row["udt_name"],
                row["character_maximum_length"],
                row["numeric_precision"],
                row["numeric_scale"],
                row["is_nullable"] == "YES",
                row["column_default"] is not None
                or row["is_identity"] == "YES"
                or row["is_generated"] != "NEVER",
            )
        await cursor.execute(
            "SELECT t.relname AS table_name, array_agg(a.attname ORDER BY k.ord) AS columns "
            "FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum, ord) "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum "
            "WHERE n.nspname = %s AND i.indisunique AND i.indisvalid AND i.indimmediate "
            "AND i.indpred IS NULL AND i.indexprs IS NULL AND k.ord <= i.indnkeyatts "
            "GROUP BY t.relname, i.indexrelid, i.indisprimary "
            "ORDER BY t.relname, i.indisprimary DESC, i.indexrelid",
            (schema,),
        )
        for row in await cursor.fetchall():
            if row["table_name"] in tables:
                tables[row["table_name"]].uniques.append(tuple(row["columns"]))
        await cursor.execute(
            "SELECT t.relname AS table_name, array_agg(a.attname ORDER BY k.ord) AS columns "
            "FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid "
            "JOIN pg_class ix ON ix.oid = i.indexrelid JOIN pg_am am ON am.oid = ix.relam "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum, ord) "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum "
            "WHERE n.nspname = %s AND i.indisvalid AND am.amname = 'btree' "
            "AND i.indpred IS NULL AND i.indexprs IS NULL AND k.ord <= i.indnkeyatts "
            "GROUP BY t.relname, i.indexrelid ORDER BY t.relname, i.indexrelid",
            (schema,),
        )
        for row in await cursor.fetchall():
            if row["table_name"] in tables:
                tables[row["table_name"]].indexes.append(tuple(row["columns"]))
        return tables


class CatalogCache:
    def __init__(self):
        self._entries: dict[int, tuple[int, float, dict[str, TableInfo]]] = {}

    async def get(
        self, target_id: int, revision: int, loader: Callable[[], Awaitable[dict[str, TableInfo]]]
    ) -> dict[str, TableInfo]:
        entry = self._entries.get(target_id)
        if entry is not None and entry[0] == revision and time.monotonic() - entry[1] < 60:
            return entry[2]
        tables = await loader()
        self._entries[target_id] = (revision, time.monotonic(), tables)
        return tables
