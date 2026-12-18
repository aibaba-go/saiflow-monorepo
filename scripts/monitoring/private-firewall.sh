#!/bin/sh
set -eu
LOCAL=__LOCAL__
# Each entry is port:allowed-source; Docker-published ports bypass UFW, so filter in DOCKER-USER.
RULES="__RULES__"
iptables -S DOCKER-USER | grep -- '--comment saiflow-monitor' | sed 's/^-A /-D /' | while read -r rule; do
  # shellcheck disable=SC2086
  iptables $rule
done
for entry in $RULES; do
  port=${entry%%:*}
  source=${entry#*:}
  iptables -I DOCKER-USER -p tcp -m conntrack --ctdir ORIGINAL --ctorigdst "$LOCAL" --ctorigdstport "$port" \
    ! -s "$source" -m comment --comment saiflow-monitor -j DROP
done
