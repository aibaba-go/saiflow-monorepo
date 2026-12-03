#!/usr/bin/env bash
# Sourced by remote-deploy.sh (and by hand on a server): decides which Compose files this
# server loads from $DEPLOY_DIR/.env, and checks where PostgreSQL ended up published.
#   source /opt/saiflow/compose-files.sh && compose_args && docker compose "${COMPOSE_ARGS[@]}" ps
# With nothing configured only compose.yaml is loaded: PostgreSQL publishes no port.
# DB_BIND_IP (this server's intranet IPv4) adds compose.db-intranet.yaml, which publishes
# 5432 on that address only (FR-PLAT-005, ADR-012).

DEPLOY_DIR="${DEPLOY_DIR:-/opt/saiflow}"

# env_value KEY: the last KEY= line of .env, one pair of surrounding quotes removed, the
# way docker compose reads it (M5, as in db-roles.sh).
env_value() {
  local value
  value="$(sed -n "s/^$1=//p" "$DEPLOY_DIR/.env" | tail -n 1)"
  case "$value" in
    \"*\") value="${value#\"}"; value="${value%\"}" ;;
    \'*\') value="${value#\'}"; value="${value%\'}" ;;
  esac
  printf '%s' "$value"
}

# is_private_ipv4 ADDR: 0 for a dotted IPv4 address in 10/8, 172.16/12 or 192.168/16.
is_private_ipv4() {
  local a b c d
  [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  a=$((10#${BASH_REMATCH[1]})); b=$((10#${BASH_REMATCH[2]}))
  c=$((10#${BASH_REMATCH[3]})); d=$((10#${BASH_REMATCH[4]}))
  [ "$a" -le 255 ] && [ "$b" -le 255 ] && [ "$c" -le 255 ] && [ "$d" -le 255 ] || return 1
  [ "$a" -eq 10 ] && return 0
  [ "$a" -eq 172 ] && [ "$b" -ge 16 ] && [ "$b" -le 31 ] && return 0
  [ "$a" -eq 192 ] && [ "$b" -eq 168 ] && return 0
  return 1
}

# compose_args: fills the array COMPOSE_ARGS; fails, naming the variable, on a bad value.
compose_args() {
  local bind_ip
  COMPOSE_ARGS=(--project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yaml")
  bind_ip="$(env_value DB_BIND_IP)"
  if [ -n "$bind_ip" ]; then
    if ! is_private_ipv4 "$bind_ip"; then
      echo "compose-files: DB_BIND_IP='$bind_ip' must be this server's intranet IPv4 address (10/8, 172.16/12, 192.168/16)" >&2
      return 2
    fi
    COMPOSE_ARGS+=(-f "$DEPLOY_DIR/compose.db-intranet.yaml")
  fi
}

# check_db_published: PostgreSQL is published exactly on DB_BIND_IP:5432, or not at all
# when DB_BIND_IP is empty. Prints the actual mapping when it differs.
check_db_published() {
  local bind_ip cid actual expected
  bind_ip="$(env_value DB_BIND_IP)"
  cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q postgres)"
  if [ -z "$cid" ]; then
    echo "compose-files: postgres container not found" >&2
    return 1
  fi
  # `docker port` lists only published mappings (an unpublished port prints nothing).
  actual="$(docker port "$cid" 5432 2>/dev/null || true)"
  if [ -z "$bind_ip" ]; then
    [ -z "$actual" ] && return 0
    expected="nothing"
  else
    expected="$bind_ip:5432"
    # every mapping (IPv4 and IPv6 lines alike) must be exactly the intranet address
    [ -n "$actual" ] && ! grep -qvxF "$expected" <<<"$actual" && return 0
  fi
  echo "compose-files: postgres 5432 published on '${actual:-nothing}', expected '$expected'" >&2
  return 1
}
