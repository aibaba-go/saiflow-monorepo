from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Transform(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    op: Literal[
        "trim",
        "upper",
        "lower",
        "replace",
        "left",
        "prefix",
        "suffix",
        "map",
        "number",
        "round",
        "date",
    ]
    find: str = ""
    with_: str = Field(default="", alias="with")
    n: int = Field(default=1, ge=1, le=1000)
    text: str = ""
    values: dict[str, Any] = Field(default_factory=dict, max_length=200)
    else_: Literal["keep", "null"] | dict[str, Any] = Field(default="keep", alias="else")
    places: int = Field(default=2, ge=0, le=6)
    order: Literal["DMY", "MDY", "YMD"] = "DMY"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Source(_Strict):
    kind: Literal["field", "row", "sys", "const", "concat"]
    path: str | None = None
    name: str | None = None
    value: Any = None
    parts: list[Source] | None = None
    skip_empty: bool = True


class ColumnMap(_Strict):
    column: str
    source: Source
    transforms: list[Transform] = Field(default_factory=list)
    default: Any = None
    on_error: Literal["FAIL", "NULL"] = "FAIL"


class Grain(_Strict):
    kind: Literal["DOCUMENT", "LINE"] = "DOCUMENT"
    table: str | None = None
    skip_empty_rows: bool = True
    require_column: str | None = None


class SqlSpec(_Strict):
    write: str = Field(min_length=1, max_length=20000)
    delete: str = Field(min_length=1, max_length=20000)
    delete_before_write: bool = True
    on_type_error: Literal["FAIL", "NULL"] = "FAIL"


class Step(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    name: str = ""
    table: str
    mode: Literal["FIELDS", "SQL"] = "FIELDS"
    grain: Grain = Field(default_factory=Grain)
    write: Literal["REPLACE", "UPSERT"] = "REPLACE"
    link_column: str | None = None
    row_no_column: str | None = None
    columns: list[ColumnMap] = Field(default_factory=list)
    sql: SqlSpec | None = None


class RuleConfig(_Strict):
    revoke: Literal["DELETE", "KEEP"] = "DELETE"
    steps: list[Step] = Field(min_length=1, max_length=10)
