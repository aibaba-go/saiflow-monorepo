import re


def test_rule_code_format():
    from app.integration.codes import new_rule_code

    values = {new_rule_code() for _ in range(100)}
    assert len(values) == 100
    assert all(re.fullmatch(r"R_[0-9A-HJKMNP-TV-Z]{8}", value) for value in values)


def test_appid_and_secret_are_random():
    from app.integration.codes import new_appid, new_secret

    ids = {new_appid() for _ in range(100)}
    secrets = {new_secret() for _ in range(100)}
    assert len(ids) == len(secrets) == 100
    assert all(re.fullmatch(r"app_[0-9a-f]{16}", value) for value in ids)
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", value) for value in secrets)
