import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_rule_code() -> str:
    return "R_" + "".join(secrets.choice(ALPHABET) for _ in range(8))


def new_appid() -> str:
    return "app_" + secrets.token_hex(8)


def new_secret() -> str:
    return secrets.token_urlsafe(32)
