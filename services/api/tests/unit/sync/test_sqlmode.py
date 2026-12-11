from datetime import date

import pytest

from tests.unit.sync.helpers import (
    SQL_HEADER,
    SQL_HEADER_DELETE,
    SQL_LINES,
    SQL_LINES_DELETE,
    po_catalog,
    po_config,
    po_context,
    po_tables,
)


def checked(write, delete=SQL_HEADER_DELETE, *, delete_before_write=True):
    from app.sync.rule_config import SqlSpec
    from app.sync.sqlmode import validate_step_sql

    return validate_step_sql(
        0,
        SqlSpec(write=write, delete=delete, delete_before_write=delete_before_write),
        po_catalog(),
        "public",
        po_tables(),
    )


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE po_header",
        "INSERT INTO po_header(po_no) VALUES ('a'); DELETE FROM po_header",
        "INSERT INTO po_header(po_no) SELECT username FROM saiflow_v3.users",
        "BEGIN",
        "COPY po_header FROM '/tmp/x'",
        "SELECT 1",
        "WITH gone AS (DELETE FROM po_lines RETURNING *) "
        "INSERT INTO po_header(po_no) SELECT sku FROM gone",
        "INSERT INTO po_header(po_no) VALUES (evil.function('x'))",
    ],
)
def test_forbidden_statements(sql):
    errors, _ = checked(sql)
    assert errors and errors[0].location == "steps[0].sql.write" and errors[0].line == 1


def test_injection_text_is_only_a_parameter():
    from app.sync.sqlmode import bind, scan

    parsed = scan(
        "INSERT INTO po_header(po_no,order_date) VALUES (:header.po_no, :header.order_date|date)"
    )
    assert ":header" not in parsed.text and "%(p0)s" in parsed.text
    values = bind(parsed, po_context(po_no="x'); DROP TABLE po_header; --"), revoke=False)
    assert values == {"p0": "x'); DROP TABLE po_header; --", "p1": date(2024, 3, 15)}


def test_literals_with_percent_and_colon_are_untouched():
    from app.sync.sqlmode import scan

    parsed = scan(
        "UPDATE t SET a = '100%:x', b = $q$:y$q$, c = d::text -- :z\n WHERE e = :sys.job_id"
    )
    assert [p.name for p in parsed.params] == ["sys.job_id"]
    assert "'100%%:x'" in parsed.text and "d::text" in parsed.text
    assert parsed.params[0].line == 2


def test_escaped_quotes_identifiers_and_nested_comments_are_skipped():
    from app.sync.sqlmode import scan

    parsed = scan(r"""UPDATE t SET a=E'escaped\':fake', b='doubled'':fake', ":fake" = 1,
      c=$$:fake$$ /* :fake /* :fake */ :fake */ WHERE id=:sys.job_id""")
    assert [p.name for p in parsed.params] == ["sys.job_id"]


def test_repeated_parameters_have_separate_bound_values_and_percent_modulus():
    from app.sync.sqlmode import bind, scan

    parsed = scan(
        "UPDATE po_header SET po_no=:header.po_no WHERE saiflow_job_id=:sys.job_id "
        "AND 5 % 2 = 1 OR po_no=:header.po_no"
    )
    assert "5 %% 2" in parsed.text and "%(p2)s" in parsed.text
    assert bind(parsed, po_context(), revoke=False) == {
        "p0": "PO-0012",
        "p1": "po-job",
        "p2": "PO-0012",
    }


def test_row_param_rejected_with_hint():
    errors, _ = checked("INSERT INTO po_header(po_no) VALUES (:row.sku)")
    issue = next(e for e in errors if e.code == "sync_param_row_unavailable")
    assert issue.fix and issue.column > 1


def test_unknown_parameter_and_type_rejected():
    from app.sync.issues import IssueError
    from app.sync.sqlmode import scan

    with pytest.raises(IssueError) as exc:
        scan("UPDATE t SET x=:sys.job_id|uuid")
    assert exc.value.issue.code == "sync_param_type_unknown"
    errors, _ = checked("INSERT INTO po_header(po_no) VALUES (:header.foo)")
    assert any(e.code == "sync_param_unknown" for e in errors)


@pytest.mark.parametrize(
    "delete",
    [
        "DELETE FROM po_header WHERE po_no=:header.po_no",
        "DELETE FROM po_header WHERE po_no=(SELECT header__po_no FROM src_document)",
        "DELETE FROM po_header USING src_items__goods l WHERE po_no=l.sku",
        "DELETE FROM po_header USING src_document d WHERE po_no=d.header__po_no",
    ],
)
def test_delete_sql_only_sys(delete):
    errors, _ = checked(SQL_HEADER, delete)
    assert any(
        e.code == "sync_sql_delete_non_sys" and e.location.endswith(".delete") for e in errors
    )


def test_unknown_view_column_lists_available():
    errors, _ = checked("INSERT INTO po_header(po_no) SELECT d.missing FROM src_document d")
    issue = next(e for e in errors if e.code == "sync_sql_view_column_missing")
    assert "header__po_no" in issue.params["available"]
    errors, _ = checked("INSERT INTO po_header(po_no) SELECT missing FROM src_document")
    assert any(e.code == "sync_sql_view_column_missing" for e in errors)


def test_unknown_view_and_writing_into_view_rejected():
    errors, _ = checked("INSERT INTO po_header(po_no) SELECT po_no FROM src_missing")
    assert any(e.code == "sync_sql_view_missing" for e in errors)
    errors, _ = checked("INSERT INTO src_document(header__po_no) VALUES ('x')")
    assert any(e.code == "sync_sql_writes_view" for e in errors)


def test_duplicate_risk_warning():
    errors, warnings = checked(
        "INSERT INTO po_header(po_no) VALUES ('x')", delete_before_write=False
    )
    assert not errors and any(
        w.code == "sync_sql_duplicate_risk" and w.severity == "warning" for w in warnings
    )


def test_design_sql_examples_valid():
    assert checked(SQL_HEADER, delete_before_write=False) == ([], [])
    assert checked(SQL_LINES, SQL_LINES_DELETE) == ([], [])


def test_used_views_excludes_literals_and_comments():
    from app.sync.sqlmode import used_views

    assert used_views(SQL_LINES, po_catalog()) == {"src_items__goods", "src_document"}
    assert (
        used_views(
            "INSERT INTO po_header(po_no) VALUES ('src_document') -- src_items__goods", po_catalog()
        )
        == set()
    )


def test_revoke_binding_only_retains_identity_and_conversion_has_location():
    from app.sync.render import RenderError
    from app.sync.sqlmode import bind, scan

    parsed = scan("UPDATE t SET a=:sys.job_id, b=:sys.official_at|timestamp, c=:header.po_no")
    assert bind(parsed, po_context(), revoke=True) == {"p0": "po-job", "p1": None, "p2": None}
    with pytest.raises(RenderError) as exc:
        bind(scan("UPDATE t SET a=:header.po_no|int"), po_context(), revoke=False)
    assert exc.value.column == "header.po_no" and exc.value.raw == "PO-0012"


def test_trailing_comment_is_not_an_extra_statement():
    assert not checked("INSERT INTO po_header(po_no) VALUES ('x');\n-- operator note")[0]


def test_regular_cte_and_pg_catalog_function_are_allowed():
    sql = (
        "WITH s AS (SELECT header__po_no FROM src_document) INSERT INTO po_header(po_no) "
        "SELECT pg_catalog.upper(header__po_no) FROM s"
    )
    assert not checked(sql)[0]


def test_sql_parse_error_has_line_and_column():
    errors, _ = checked("INSERT INTO po_header(po_no)\nSELECT ( FROM src_document")
    assert errors[0].code == "sync_sql_parse" and errors[0].line == 2 and errors[0].column > 1


def test_sql_validation_is_wired_into_draft_validation():
    from app.sync.validate import validate_rule

    config = po_config()
    config["steps"][0] = {
        "key": "header",
        "table": "po_header",
        "mode": "SQL",
        "sql": {"write": "DROP TABLE po_header", "delete": SQL_HEADER_DELETE},
    }
    assert validate_rule(config, po_catalog(), po_tables(), "public").errors


def test_qualified_source_view_cannot_select_a_persistent_schema_table():
    errors, _ = checked(
        "INSERT INTO po_header(po_no) SELECT header__po_no FROM public.src_document"
    )
    assert any(e.code == "sync_sql_foreign_object" for e in errors)


def test_delete_view_star_cannot_read_document_fields():
    errors, _ = checked(
        SQL_HEADER, "DELETE FROM po_header WHERE po_no=(SELECT * FROM src_document)"
    )
    assert any(e.code == "sync_sql_delete_non_sys" for e in errors)


def test_sys_row_count_parameter_matches_document_view():
    from app.sync.sqlmode import bind, scan

    parsed = scan("UPDATE po_header SET po_no=:sys.row_count|int")
    assert bind(parsed, po_context(), revoke=False) == {"p0": 2}
    assert bind(parsed, po_context(), revoke=True) == {"p0": None}


def test_foreign_catalog_and_quoted_schema_are_checked():
    errors, _ = checked("INSERT INTO po_header(po_no) SELECT x FROM other.public.t")
    assert any(e.code == "sync_sql_foreign_object" for e in errors)
    assert not checked(
        'INSERT INTO "public"."po_header"(po_no) SELECT header__po_no FROM src_document'
    )[0]
