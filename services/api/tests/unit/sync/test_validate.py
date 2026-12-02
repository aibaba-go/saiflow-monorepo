from dataclasses import replace

from tests.unit.sync.helpers import po_catalog, po_config, po_tables


def validate(config=None, tables=None):
    from app.sync.validate import validate_rule

    return validate_rule(config or po_config(), po_catalog(), tables or po_tables(), "public")


def codes(issues):
    return {(i.code, i.location) for i in issues}


def test_unknown_field_rejected_with_location():
    config = po_config()
    config["steps"][0]["columns"][2]["source"]["path"] = "header.foo"
    assert ("sync_source_missing", "steps[0].columns[2]") in codes(validate(config).errors)


def test_missing_link_column_rejected():
    config = po_config()
    config["steps"][0]["link_column"] = None
    assert ("sync_link_column_missing", "steps[0]") in codes(validate(config).errors)


def test_upsert_without_unique_gives_alter_fix():
    tables = po_tables()
    tables["po_header"] = replace(tables["po_header"], uniques=[])
    issue = next(i for i in validate(tables=tables).errors if i.code == "sync_unique_missing")
    assert issue.fix == "ALTER TABLE po_header ADD UNIQUE (saiflow_job_id)"


def test_line_upsert_needs_row_no_unique():
    tables = po_tables()
    tables["po_lines"] = replace(tables["po_lines"], uniques=[("saiflow_job_id",)])
    assert ("sync_unique_missing", "steps[1]") in codes(validate(tables=tables).errors)
    config = po_config()
    config["steps"][1]["row_no_column"] = None
    assert ("sync_row_no_column_missing", "steps[1]") in codes(validate(config).errors)


def test_unique_key_column_order_does_not_matter():
    tables = po_tables()
    tables["po_lines"] = replace(tables["po_lines"], uniques=[("row_no", "saiflow_job_id")])
    assert not validate(tables=tables).errors


def test_unsupported_type_and_duplicate_column():
    tables = po_tables()
    tables["po_header"].columns["po_no"] = replace(
        tables["po_header"].columns["po_no"], data_type="bytea"
    )
    config = po_config()
    config["steps"][0]["columns"].append(config["steps"][0]["columns"][2].copy())
    found = codes(validate(config, tables).errors)
    assert ("sync_column_type_unsupported", "steps[0].columns[2]") in found
    assert ("sync_column_duplicate", "steps[0].columns[8]") in found


def test_row_source_only_in_line_grain_and_must_exist():
    config = po_config()
    config["steps"][0]["columns"][2]["source"] = {"kind": "row", "path": "sku"}
    config["steps"][1]["columns"][3]["source"]["path"] = "missing"
    found = codes(validate(config).errors)
    assert ("sync_row_source_outside_line", "steps[0].columns[2]") in found
    assert ("sync_row_source_wrong_table", "steps[1].columns[3]") in found


def test_not_null_unmapped_is_warning_only():
    config = po_config()
    config["steps"][0]["columns"].pop(1)
    result = validate(config)
    assert not result.errors
    assert ("sync_not_null_unmapped", "steps[0]") in codes(result.warnings)
    assert result.warnings[0].severity == "warning"


def test_design_po_example_is_valid():
    assert not validate().errors


def test_shape_errors_have_precise_locations():
    config = po_config()
    config["steps"][0]["columns"][2]["on_error"] = "IGNORE"
    assert ("sync_config_shape", "steps[0].columns[2].on_error") in codes(validate(config).errors)


def test_missing_table_column_and_duplicate_step_key():
    config = po_config()
    config["steps"][1]["key"] = "header"
    config["steps"][1]["table"] = "missing"
    config["steps"][0]["columns"][2]["column"] = "missing"
    found = codes(validate(config).errors)
    assert ("sync_step_key_duplicate", "steps[1]") in found
    assert ("sync_table_missing", "steps[1]") in found
    assert ("sync_column_missing", "steps[0].columns[2]") in found


def test_line_grain_table_and_required_column_must_exist():
    config = po_config()
    config["steps"][1]["grain"]["table"] = "items.missing"
    assert ("sync_grain_table_missing", "steps[1].grain.table") in codes(validate(config).errors)
    config = po_config()
    config["steps"][1]["grain"]["require_column"] = "missing"
    assert ("sync_row_source_wrong_table", "steps[1].grain.require_column") in codes(
        validate(config).errors
    )


def test_link_mapping_must_be_untransformed_job_id():
    config = po_config()
    config["steps"][0]["columns"][0]["transforms"] = [{"op": "prefix", "text": "prefix-"}]
    assert ("sync_link_column_not_job_id", "steps[0]") in codes(validate(config).errors)
    config["steps"][0]["columns"][0] = {
        "column": "saiflow_job_id",
        "source": {"kind": "const", "value": "fixed"},
    }
    assert ("sync_link_column_not_job_id", "steps[0]") in codes(validate(config).errors)


def test_concat_checks_nested_sources():
    config = po_config()
    config["steps"][0]["columns"][4]["source"]["parts"][0]["path"] = "vendor.missing"
    assert ("sync_source_missing", "steps[0].columns[4]") in codes(validate(config).errors)


def test_invalid_sys_source_and_transform_else_fail_before_render():
    config = po_config()
    config["steps"][0]["columns"][1]["source"]["name"] = "missing"
    config["steps"][0]["columns"][6]["transforms"][0]["else"] = {"bad": "value"}
    found = codes(validate(config).errors)
    assert ("sync_source_missing", "steps[0].columns[1]") in found
    assert ("sync_config_shape", "steps[0].columns[6].transforms[0].else") in found


def test_sql_mode_requires_sql_spec():
    config = po_config()
    config["steps"][0] = {"key": "header", "table": "po_header", "mode": "SQL"}
    assert ("sync_config_shape", "steps[0].sql") in codes(validate(config).errors)
