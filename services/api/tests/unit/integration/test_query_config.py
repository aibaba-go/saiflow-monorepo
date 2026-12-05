import pytest

from app.sync.rule_config import RuleConfig
from tests.unit.sync.helpers import po_config, po_tables


def derived():
    from app.integration.query_config import derive_default

    config = po_config()
    config["steps"][0]["columns"][-1]["source"]["name"] = "synced_at"
    return derive_default(RuleConfig.model_validate(config), po_tables())


def test_header_lines_default():
    from app.integration.query_config import derive_default

    config = po_config()
    config["steps"][0]["columns"][-1]["source"]["name"] = "synced_at"
    cfg = derive_default(RuleConfig.model_validate(config), po_tables())
    assert cfg.main.table == "po_header"
    assert cfg.main.mode == "DOCUMENT"
    assert cfg.main.identity_columns == ["saiflow_job_id"]
    assert cfg.main.tenant_column == "tenant_id"
    assert cfg.main.synced_at_column == "official_at"
    assert cfg.children[0].name == "lines"
    assert cfg.children[0].shape == "array"
    assert cfg.children[0].order_columns == ["row_no"]
    assert cfg.children[0].parent_column == "saiflow_job_id"
    assert {c.column for c in cfg.main.columns} == {
        m["column"] for m in config["steps"][0]["columns"]
    }


def test_lines_only_default_is_line_group():
    from app.integration.query_config import derive_default, validate_query_config

    config = po_config()
    config["steps"] = config["steps"][1:]
    cfg = derive_default(RuleConfig.model_validate(config), po_tables())
    assert cfg.main.mode == "LINE_GROUP"
    assert cfg.main.identity_columns == ["saiflow_job_id"]
    assert cfg.children[0].table == "po_lines"
    assert cfg.children[0].shape == "array"
    assert not any(i.severity == "error" for i in validate_query_config(cfg, po_tables()))


def test_line_group_child_must_join_the_group_identity():
    from app.integration.query_config import derive_default, validate_query_config

    config = po_config()
    config["steps"] = config["steps"][1:]
    cfg = derive_default(RuleConfig.model_validate(config), po_tables())
    cfg.children[0].parent_column = "po_no"
    cfg.children[0].tenant_column = "tenant_id"
    tables = po_tables()
    tables["po_lines"].columns["tenant_id"] = tables["po_header"].columns["tenant_id"]
    assert any(i.severity == "error" for i in validate_query_config(cfg, tables))


def test_sql_rule_has_no_default():
    from app.integration.query_config import derive_default

    config = po_config()
    config["steps"][0]["mode"] = "SQL"
    assert derive_default(RuleConfig.model_validate(config), po_tables()) is None


def test_child_link_without_tenant_or_job_column_is_rejected():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    cfg.children[0].parent_column = "po_no"
    assert "integration_child_tenant_unsafe" in {
        i.code for i in validate_query_config(cfg, po_tables())
    }


def test_manual_job_column_does_not_prove_global_identity():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    tables = po_tables()
    tables["po_header"].uniques = [("tenant_id", "saiflow_job_id")]
    issues = validate_query_config(cfg, tables)
    assert "integration_identity_not_unique" in {i.code for i in issues}
    assert "integration_child_tenant_unsafe" in {i.code for i in issues}


def test_index_warning_has_quoted_suggestion_and_existing_index_suppresses_it():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    tables = po_tables()
    issues = validate_query_config(cfg, tables)
    warning = next(
        i for i in issues if i.code == "integration_index_missing" and i.location == "main"
    )
    assert (
        'CREATE INDEX ON "po_header" ("tenant_id", "official_at", "saiflow_job_id")' in warning.fix
    )
    tables["po_header"].indexes = [("tenant_id", "official_at", "saiflow_job_id")]
    assert not any(
        i.code == "integration_index_missing" and i.location == "main"
        for i in validate_query_config(cfg, tables)
    )


def test_nullable_unique_identity_is_rejected():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    tables = po_tables()
    tables["po_header"].columns["saiflow_job_id"].nullable = True
    codes = {i.code for i in validate_query_config(cfg, tables)}
    assert {"integration_identity_not_unique", "integration_child_tenant_unsafe"} <= codes


def test_array_name_conflicts_with_main_column():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    cfg.children[0].name = "po_no"
    assert "integration_name_conflict" in {i.code for i in validate_query_config(cfg, po_tables())}


@pytest.mark.parametrize("field", ["link_column", "parent_column", "tenant_column"])
def test_missing_link_column_rejected(field):
    from app.integration.query_config import validate_query_config

    cfg = derived()
    setattr(cfg.children[0], field, "missing")
    assert "integration_column_missing" in {i.code for i in validate_query_config(cfg, po_tables())}


def test_missing_synced_at_is_not_an_error():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    cfg.main.synced_at_column = None
    assert not any(i.severity == "error" for i in validate_query_config(cfg, po_tables()))


def test_bytea_output_rejected():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    tables = po_tables()
    tables["po_header"].columns["po_no"].udt_name = "bytea"
    assert "integration_type_unsupported" in {i.code for i in validate_query_config(cfg, tables)}


def test_object_nonunique_warns_and_missing_tenant_warns():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    cfg.main.tenant_column = None
    cfg.children[0].shape = "object"
    warnings = {i.code for i in validate_query_config(cfg, po_tables()) if i.severity == "warning"}
    assert {"integration_object_not_unique", "integration_tenant_unverifiable"} <= warnings


def test_duplicate_names_and_hidden_name_collision():
    from app.integration.query_config import validate_query_config

    cfg = derived()
    cfg.main.columns[0].name = "po_no"
    cfg.main.columns[0].hidden = True
    assert "integration_name_conflict" not in {
        i.code for i in validate_query_config(cfg, po_tables())
    }
    cfg.main.columns[0].hidden = False
    assert "integration_name_conflict" in {i.code for i in validate_query_config(cfg, po_tables())}
