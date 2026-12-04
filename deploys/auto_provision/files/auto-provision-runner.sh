#!/bin/sh

set -eu

CHECKOUT_DIR="{{ checkout_dir }}"
BRANCH="{{ branch }}"
STATE_DIR="{{ state_dir }}"
PROVISION_USER="{{ provision_user }}"
PROVISION_HOME="/home/{{ provision_user }}"
UV_BIN="$PROVISION_HOME/bin/uv"
VENV_DIR="$STATE_DIR/venv"
SUCCESS_FILE="$STATE_DIR/last-success-week"
STOP_FILE="$STATE_DIR/stopped-today"
WEEK=$(date +%G-%V)
TODAY=$(date +%F)

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/lock"
flock -n 9 || exit 0

stop_today() {
    printf '%s\n' "$TODAY" > "$STOP_FILE"
    rm -f "$STATE_DIR/running"
    exit 143
}

trap stop_today TERM INT
touch "$STATE_DIR/running"
trap 'rm -f "$STATE_DIR/running"' EXIT

if [ -f "$SUCCESS_FILE" ] && [ "$(cat "$SUCCESS_FILE")" = "$WEEK" ]; then
    exit 0
fi
if [ -f "$STOP_FILE" ] && [ "$(cat "$STOP_FILE")" = "$TODAY" ]; then
    exit 0
fi

if [ ! -d "$CHECKOUT_DIR/.git" ]; then
    printf '%s\n' "Checkout not found: $CHECKOUT_DIR" >&2
    exit 1
fi

if [ "${CI:-}" != "true" ]; then
    git -C "$CHECKOUT_DIR" fetch --prune origin "$BRANCH"
    git -C "$CHECKOUT_DIR" checkout --force "$BRANCH"
    git -C "$CHECKOUT_DIR" reset --hard "origin/$BRANCH"
fi

if [ -r /etc/auto-provision/env ]; then
    . /etc/auto-provision/env
fi

cleanup-script
cd "$CHECKOUT_DIR"
sudo -u "$PROVISION_USER" --preserve-env=SUDO_PASSWORD env \
    CI="${CI:-}" \
    HOME="$PROVISION_HOME" \
    PATH="$PROVISION_HOME/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    UV_PROJECT_ENVIRONMENT="$VENV_DIR" \
    XDG_RUNTIME_DIR="/run/user/$(id -u "$PROVISION_USER")" \
    "$UV_BIN" run --locked scripts/run_pyinfra_local.py
update-script

printf '%s\n' "$WEEK" > "$SUCCESS_FILE"
rm -f "$STATE_DIR/running" "$STOP_FILE"
