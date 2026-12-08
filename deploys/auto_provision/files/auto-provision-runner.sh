#!/bin/sh

set -eu

CHECKOUT_DIR="{{ checkout_dir }}"
BRANCH="{{ branch }}"
STATE_DIR="{{ state_dir }}"
PROVISION_HOME="/home/{{ provision_user }}"
UV_BIN="$PROVISION_HOME/bin/uv"
VENV_DIR="$STATE_DIR/venv"
SUCCESS_FILE="$STATE_DIR/last-success-week"
STOP_FILE="$STATE_DIR/stopped-today"
WEEK=$(date +%G-%V)
TODAY=$(date +%F)
export XDG_RUNTIME_DIR="/run/user/$(id -u)"

if [ "${AUTO_PROVISION_SELF:-}" != "running" ]; then
    mkdir -p "$STATE_DIR"
    cp "$0" "$STATE_DIR/runner.running"
    AUTO_PROVISION_SELF=running exec sh "$STATE_DIR/runner.running"
fi

if [ -r /etc/auto-provision/env ]; then
    . /etc/auto-provision/env
fi
export SUDO_PASSWORD="${SUDO_PASSWORD:-}"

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

if ! printf '%s\n' "$SUDO_PASSWORD" | sudo -S -p "" -v; then
    printf '%s\n' "sudo authentication failed for $(id -un): the user needs sudo rights and SUDO_PASSWORD must be its password" >&2
    exit 1
fi

if [ "${CI:-}" != "true" ]; then
    printf '%s\n' "$SUDO_PASSWORD" | sudo -S -p "" git -C "$CHECKOUT_DIR" fetch --prune origin "$BRANCH"
    sudo git -C "$CHECKOUT_DIR" checkout --force "$BRANCH"
    sudo git -C "$CHECKOUT_DIR" reset --hard "origin/$BRANCH"
fi

printf '%s\n' "$SUDO_PASSWORD" | sudo -S -p "" cleanup-script
cd "$CHECKOUT_DIR"
UV_PROJECT_ENVIRONMENT="$VENV_DIR" "$UV_BIN" run --locked scripts/run_pyinfra_local.py
printf '%s\n' "$SUDO_PASSWORD" | sudo -S -p "" update-script

printf '%s\n' "$WEEK" > "$SUCCESS_FILE"
rm -f "$STATE_DIR/running" "$STOP_FILE"
