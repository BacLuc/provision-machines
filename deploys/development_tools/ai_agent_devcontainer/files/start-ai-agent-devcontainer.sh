#!/bin/bash

set -e

DEVCONTAINER_PID=""
WORKSPACE_DIR=""
COMPOSE_PROJECT_NAME=""
CONFIG_DIR=""
PORT_MAP_KEY=""
TEMP_WORKSPACE=false
cleaned_up=false

cleanup() {
  if [[ "$cleaned_up" == true ]]; then
    return
  fi
  cleaned_up=true
  if [[ -n "$DEVCONTAINER_PID" ]] && kill -0 "$DEVCONTAINER_PID" 2>/dev/null; then
    kill "$DEVCONTAINER_PID" 2>/dev/null || true
    wait "$DEVCONTAINER_PID" 2>/dev/null || true
  fi
  if [[ -n "$WORKSPACE_DIR" ]]; then
    docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" down 2>/dev/null || true
    if [[ "$TEMP_WORKSPACE" == true && -f "$PORT_MAP_FILE" ]]; then
      remove_port
    fi
  fi
}

handle_signal() {
  cleanup
  exit "$1"
}

trap 'handle_signal 130' INT
trap 'handle_signal 143' TERM

DOWN=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --workspace-dir)
      WORKSPACE_DIR="$2"
      shift 2
      ;;
    --down)
      DOWN=true
      shift
      ;;
    --no-open)
      ai_agent_devcontainer_open_url=false
      shift
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

CONFIG_DIR="$HOME/${PROVISION_MACHINES_DIR:-projects/provision-machines}/deploys/development_tools/ai_agent_devcontainer/files"

PORT_MAP_DIR="$HOME/.config/ai-agent-devcontainer"
PORT_MAP_FILE="$PORT_MAP_DIR/port_map"

export BUILDX_BAKE_ENTITLEMENTS_FS=0

find_free_port() {
  local port=4096
  local mapped_ports
  mapped_ports=$(awk '{print $2}' "$PORT_MAP_FILE" 2>/dev/null || true)
  while nc -z 127.0.0.1 "$port" 2>/dev/null || grep -qx "$port" <<< "$mapped_ports"; do
    port=$((port + 1))
    if [[ $port -gt 9999 ]]; then
      port=$((RANDOM % 60000 + 4000))
    fi
  done
  echo "$port"
}

lookup_port() {
  local dir="$1"
  if [[ -f "$PORT_MAP_FILE" ]]; then
    awk -v d="$dir" '$1 == d { print $2 }' "$PORT_MAP_FILE"
  fi
}

save_port() {
  local dir="$1"
  local port="$2"
  mkdir -p "$PORT_MAP_DIR"
  touch "$PORT_MAP_FILE"
  local existing
  existing=$(awk -v d="$dir" '$1 != d' "$PORT_MAP_FILE" 2>/dev/null || true)
  {
    printf "%s\n" "$existing"
    printf "%s %s\n" "$dir" "$port"
  } | grep -v '^$' | sort > "$PORT_MAP_FILE"
}

remove_port() {
  flock -x 9
  awk -v d="$PORT_MAP_KEY" '$1 != d' "$PORT_MAP_FILE" > "$PORT_MAP_FILE.tmp"
  mv "$PORT_MAP_FILE.tmp" "$PORT_MAP_FILE"
  flock -u 9
}

WORKSPACE_DIR=${WORKSPACE_DIR:-$(pwd)}
WORKSPACE_DIR=$(realpath "$WORKSPACE_DIR")
export WORKSPACE_DIR
WORKSPACE_BASENAME=$(basename "$WORKSPACE_DIR")
if [[ "$WORKSPACE_BASENAME" == "workspace" ]]; then
  TEMP_WORKSPACE=true
  PORT_MAP_KEY="$WORKSPACE_DIR"
else
  PORT_MAP_KEY="/workspaces/$WORKSPACE_BASENAME"
fi

WORKING_DIR="/workspaces/${WORKSPACE_BASENAME}"
export WORKING_DIR
export WORKSPACE_BASENAME

mkdir -p "$PORT_MAP_DIR"
exec 9>"$PORT_MAP_FILE.lock"
flock -x 9

if [[ -n "$OPENCODE_PORT" ]]; then
  if ! [[ "$OPENCODE_PORT" =~ ^[0-9]+$ ]] || [[ "$OPENCODE_PORT" -lt 1024 ]] || [[ "$OPENCODE_PORT" -gt 65535 ]]; then
    echo "Error: OPENCODE_PORT must be a valid port number (1024-65535)" >&2
    exit 1
  fi
else
  OPENCODE_PORT=$(lookup_port "$PORT_MAP_KEY")
  if [[ -z "$OPENCODE_PORT" ]]; then
    OPENCODE_PORT=$(find_free_port)
  fi
fi
save_port "$PORT_MAP_KEY" "$OPENCODE_PORT"
flock -u 9
export OPENCODE_PORT

if [[ -z "${OPENCODE_SERVER_PASSWORD:-}" ]]; then
  mkdir -p "$PORT_MAP_DIR"
  [[ -s "$PORT_MAP_DIR/password" ]] || openssl rand -hex 16 > "$PORT_MAP_DIR/password"
  chmod 600 "$PORT_MAP_DIR/password"
  OPENCODE_SERVER_PASSWORD=$(<"$PORT_MAP_DIR/password")
fi
export OPENCODE_SERVER_PASSWORD

SANITIZED_PATH=$(echo "$WORKING_DIR" | tr '/' '_' | sed 's/^_//' | sed 's/_$//')
COMPOSE_PROJECT_NAME="ai_devcontainer_${SANITIZED_PATH}"
if [[ "$WORKSPACE_BASENAME" == "workspace" ]]; then
  WORKSPACE_PROJECT_SUFFIX=$(printf '%s' "$WORKSPACE_DIR" | sha256sum | cut -c1-8)
  COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME}_${WORKSPACE_PROJECT_SUFFIX}"
fi
export COMPOSE_PROJECT_NAME

if [[ -x "$CONFIG_DIR/check-ai-agent-devcontainer.sh" ]]; then
  "$CONFIG_DIR/check-ai-agent-devcontainer.sh"
fi

export GIT_AUTHOR_NAME=$(git config user.name)
export GIT_AUTHOR_EMAIL=$(git config user.email)

mkdir -p /tmp/noworktree
if [[ -f $WORKSPACE_DIR/.git ]]; then
  if grep -q "../" $WORKSPACE_DIR/.git ; then
    WORKTREE_DIR=$(git rev-parse --git-dir)
    WORKTREE_GIT_DIR=$(basename $(realpath $WORKTREE_DIR/../../../))
    RELATIVE_WORKTREE_SOURCE=$(realpath --relative-to=. $WORKTREE_DIR)
    if echo "$RELATIVE_WORKTREE_SOURCE" | grep -q "../"; then
      export GIT_WORKTREE_SOURCE=$(realpath $WORKTREE_DIR/../../../)
      export GIT_WORKTREE_TARGET="/workspaces/$WORKTREE_GIT_DIR"
    fi
    if echo "$RELATIVE_WORKTREE_SOURCE" | grep -q "../../"; then
      export GIT_WORKTREE_TARGET="/$WORKTREE_GIT_DIR"
    fi
  fi
fi

if [[ "$DOWN" == true ]]; then
  docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" down
  if [[ "$TEMP_WORKSPACE" == true && -f "$PORT_MAP_FILE" ]]; then
    remove_port
  fi
  cleaned_up=true
  exit 0
fi

devcontainer up --workspace-folder "$WORKSPACE_DIR" --config "$CONFIG_DIR/devcontainer.json" &
DEVCONTAINER_PID=$!
DEVCONTAINER_WAIT_PID=$DEVCONTAINER_PID

base_url="http://localhost:${OPENCODE_PORT}"
echo "Waiting for ${base_url} to respond..."
deadline=$((SECONDS + ${DEVCONTAINER_START_TIMEOUT:-120}))
until [[ -n "$(docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" ps --status running --services devcontainer 2>/dev/null)" ]] && curl -s -f -u "opencode:${OPENCODE_SERVER_PASSWORD}" "${base_url}/api/config" > /dev/null; do
  if (( SECONDS >= deadline )); then
    echo "Timed out waiting for devcontainer service in Compose project ${COMPOSE_PROJECT_NAME} at ${base_url}" >&2
    docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" ps -a >&2 || true
    docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" logs --no-color --tail=100 devcontainer >&2 || true
    cleanup
    exit 1
  fi
  if ! kill -0 "$DEVCONTAINER_WAIT_PID" 2>/dev/null; then
    if wait "$DEVCONTAINER_WAIT_PID"; then
      DEVCONTAINER_PID=""
    else
      echo "devcontainer up exited before ${COMPOSE_PROJECT_NAME}/devcontainer became ready" >&2
      docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" ps -a >&2 || true
      docker compose -p "$COMPOSE_PROJECT_NAME" -f "$CONFIG_DIR/compose.yml" logs --no-color --tail=100 devcontainer >&2 || true
      cleanup
      exit 1
    fi
  fi
  sleep 1
done

response=$(curl -s -f -X POST -u "opencode:${OPENCODE_SERVER_PASSWORD}" "${base_url}/api/pair")
code=$(printf %s "$response" | sed 's/.*"code":"\([^"]*\)".*/\1/')
if [[ -z "$code" ]]; then
  echo "Error: could not extract pairing code from: $response" >&2
  echo "Fallback: use the password from ~/.config/ai-agent-devcontainer/password to log in at ${base_url}" >&2
  cleanup
  exit 1
fi
opencode_url="${base_url}/auth/connect/${code}"

printf %s "$opencode_url" | (xclip -selection clipboard 2>/dev/null || wl-copy 2>/dev/null || pbcopy 2>/dev/null || true)

if [[ "${ai_agent_devcontainer_open_url:-true}" = "true" ]]; then
  open "$opencode_url" || true
fi

echo "$opencode_url"
