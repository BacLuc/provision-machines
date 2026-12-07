#!/usr/bin/env python3
"""Update VSHN US AI models in the opencode config.

Fetches the model list from us-ai.corp.vshn.net and updates the
us-ai provider section in the opencode.jsonc config file.

Usage:
    scripts/update-us-ai-models.py                  # Update with one model per price class
    scripts/update-us-ai-models.py --all            # Include all non-preset models
    scripts/update-us-ai-models.py --list            # List available models without updating
    scripts/update-us-ai-models.py --price-class byusage  # Only models from a specific price class
"""

import argparse
import getpass
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_BASE_URL = "https://us-ai.corp.vshn.net/api/v1"
CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "deploys",
    "development_tools",
    "ai_agent_devcontainer",
    "files",
    "opencode",
    "opencode.jsonc",
)
PROVIDER_NAME = "vshn-us-ai"

# Price class prefixes, in order of preference for the "one per class" default
PRICE_CLASSES = [
    "byusage",
    "subscription",
    "expensive",
    "openrouter",
]

# Self-created/preset model IDs that are agent wrappers, not raw models
PRESET_MODEL_IDS = {
    "coding-api",
    "fix-english-grammar",
    "fix-german-grammar",
    "linux-command-line",
    "text-summary",
    "translate-to-english",
    "translate-to-german",
    "vshn-handbook-and-kb",
    "web-research",
    "chat",
    "chat--thinking",
    "create-or-edit-confluence-page",
}

# Preferred model per price class (model_id -> display name suffix)
PREFERRED_MODELS = {
    "byusage": "byusage.nebius/deepseek-ai/DeepSeek-V3.2",
    "subscription": "subscription.glm-5.2",
    "expensive": "expensive.gemini-3-flash",
    "openrouter": "openrouter.deepseek/deepseek-chat-v3.1",
}

# Extra models to always include regardless of price class filtering
EXTRA_MODELS = {
    "-claude-haiku-v45": "Claude Haiku 4.5 (preset)",
    "-claude-sonnet-v46": "Claude Sonnet 4.6 (preset)",
    "expensive.gpt-5.3-codex": "GPT-5.3 Codex (expensive)",
    "expensive.gpt-5.5": "GPT-5.5 (expensive)",
    "subscription.kimi-k2.6": "kimi-k2.6",
    "subscription.kimi-k2.7-code": "kimi-k2.7-code",
    "subscription.kimi-k3": "kimi-k3",
    "subscription.glm-5.3-flash": "subscription.glm-5.3-flash",
    "subscription.gpt-5.6-luna": "subscription.gpt-5.6-luna",
    "subscription.longcat-2.0": "subscription.longcat-2.0",
    "subscription.qwen3.8-flash": "subscription.qwen3.8-flash",
    "byusage.moonshot/kimi-k3": "byusage.moonshot/kimi-k3",
}


def fetch_models(api_key=None, base_url=None):
    """Fetch model list from the US AI API."""
    url = (base_url or API_BASE_URL) + "/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
    except HTTPError as e:
        print(f"HTTP error fetching models: {e.code} {e.reason}", file=sys.stderr)
        sys.exit(1)
    except URLError as e:
        print(f"Network error fetching models: {e.reason}", file=sys.stderr)
        print(f"Hint: Make sure you can reach {url}", file=sys.stderr)
        sys.exit(1)

    # The API may return {"data": [...]} or just a list
    if isinstance(data, dict) and "data" in data:
        return data["data"]
    if isinstance(data, list):
        return data
    print(f"Unexpected API response format: {type(data)}", file=sys.stderr)
    sys.exit(1)


def get_display_name(model):
    """Get a human-readable display name for a model."""
    model_id = model.get("id", "")
    name = model.get("name", "")

    # Use pre-configured display name for extra models
    if model_id in EXTRA_MODELS:
        return EXTRA_MODELS[model_id]

    # Use the name from the API if it differs from the id
    if not name or name == model_id:
        name = model_id

    # Add price class hint in parentheses for clarity
    prefix = get_price_class(model_id)
    if prefix:
        short_name = name if name != model_id else model_id.split("/")[-1].split(".")[-1]
        return f"{short_name} ({prefix})"

    return name if name != model_id else model_id


def get_price_class(model_id):
    """Extract the price class prefix from a model ID."""
    for prefix in PRICE_CLASSES:
        if model_id.startswith(prefix + "."):
            return prefix
    # Check for prefix with slash (openrouter style)
    for prefix in PRICE_CLASSES:
        if model_id.startswith(prefix + "/"):
            return prefix
    return None


def is_preset(model_id, model=None):
    """Check if a model is a self-created preset/agent wrapper."""
    # Extra models are always included, never treated as presets
    if model_id in EXTRA_MODELS:
        return False
    if model_id in PRESET_MODEL_IDS:
        return True
    # Also detect presets from the API response
    if model and model.get("preset", False):
        return True
    # Models with dash prefix are presets
    if model_id.startswith("-"):
        return True
    return False


def filter_models(models, mode="default", price_class=None):
    """Filter models based on mode and optional price class.

    Args:
        models: List of model dicts from API
        mode: 'default' (one per price class + extras), 'all' (all non-preset),
              or 'list' (just for display)
        price_class: Optional specific price class to filter to
    """
    # Filter out preset/agent models
    available = []
    for model in models:
        model_id = model.get("id", "")
        if is_preset(model_id, model):
            continue
        available.append(model)

    # Filter by specific price class if requested
    if price_class:
        available = [m for m in available if get_price_class(m.get("id", "")) == price_class]

    if mode == "all" or mode == "list":
        return available

    # Default mode: one model per price class + extras
    result = []
    picked_ids = set()

    # First prefer the configured preferred models if they exist
    for prefix, preferred_id in PREFERRED_MODELS.items():
        if price_class and prefix != price_class:
            continue
        for model in available:
            if model.get("id") == preferred_id:
                result.append(model)
                picked_ids.add(preferred_id)
                break

    # Then fill in any price class that didn't have a preferred model available
    seen_classes = {get_price_class(m.get("id", "")) for m in result}
    for model in available:
        model_id = model.get("id", "")
        if model_id in picked_ids:
            continue
        pc = get_price_class(model_id)
        if pc and pc not in seen_classes:
            result.append(model)
            picked_ids.add(model_id)
            seen_classes.add(pc)

    # Always include extra models (Anthropic, GPT, etc.) if available
    for model in available:
        model_id = model.get("id", "")
        if model_id in EXTRA_MODELS and model_id not in picked_ids:
            result.append(model)
            picked_ids.add(model_id)

    return result


def normalize_jsonc(text):
    """Remove // line comments, /* */ block comments and trailing commas from JSONC text, preserving string contents."""
    result = []
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        if in_string:
            if text[i] == "\\" and i + 1 < n:
                result.append(text[i])
                result.append(text[i + 1])
                i += 2
                continue
            if text[i] == '"':
                in_string = False
            result.append(text[i])
            i += 1
        elif text[i : i + 2] == "//":
            while i < n and text[i] != "\n":
                i += 1
        elif text[i : i + 2] == "/*":
            i += 2
            while i < n and text[i : i + 2] != "*/":
                i += 1
            i += 2
        elif text[i] == '"':
            in_string = True
            result.append(text[i])
            i += 1
        elif text[i] == ",":
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
            result.append(text[i])
            i += 1
        else:
            result.append(text[i])
            i += 1
    return "".join(result)


def npm_name(spec):
    """Extract the npm package name from a 'name@version' spec, or None if no version."""
    at = spec.rfind("@")
    if at <= 0:
        return None
    return spec[:at]


def skip_ws_comments(text, i, end):
    while i < end:
        if text[i].isspace():
            i += 1
        elif text[i : i + 2] == "//":
            while i < end and text[i] != "\n":
                i += 1
        elif text[i : i + 2] == "/*":
            i += 2
            while i < end and text[i : i + 2] != "*/":
                i += 1
            i += 2
        else:
            break
    return i


def value_end(text, i, end):
    i = skip_ws_comments(text, i, end)
    if i >= end:
        return end
    if text[i] == '"':
        i += 1
        while i < end:
            if text[i] == "\\":
                i += 2
            elif text[i] == '"':
                return i + 1
            else:
                i += 1
    elif text[i] in "{[":
        stack = ["]" if text[i] == "[" else "}"]
        i += 1
        while i < end and stack:
            if text[i] == '"':
                i += 1
                while i < end:
                    if text[i] == "\\":
                        i += 2
                    elif text[i] == '"':
                        i += 1
                        break
                    else:
                        i += 1
                continue
            if text[i : i + 2] == "//":
                while i < end and text[i] != "\n":
                    i += 1
                continue
            if text[i : i + 2] == "/*":
                i += 2
                while i < end and text[i : i + 2] != "*/":
                    i += 1
                i += 2
                continue
            if text[i] in "{[":
                stack.append("]" if text[i] == "[" else "}")
            elif text[i] == stack[-1]:
                stack.pop()
            i += 1
        return i
    while i < end and text[i] not in ",}] \t\r\n":
        i += 1
    return i


def object_span(text, key, start=0, end=None):
    if end is None:
        end = len(text)
    match = re.search(rf'"{re.escape(key)}"\s*:\s*\{{', text[start:end])
    if not match:
        return None
    brace = start + match.end() - 1
    return brace, value_end(text, brace, end)


def line_indent(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    line = text[start:]
    return line[: len(line) - len(line.lstrip())]


def render_members(mapping, indent):
    lines = json.dumps(mapping, indent=2).splitlines()[1:-1]
    return "\n".join(indent + line for line in lines)


def update_config(models, config_path):
    """Update the opencode.jsonc config with the given models."""
    with open(config_path) as f:
        original = f.read()
    config = json.loads(normalize_jsonc(original))

    models_dict = {}
    for model in models:
        models_dict[model.get("id", "")] = {"name": get_display_name(model)}
    sorted_models = dict(sorted(models_dict.items()))

    target = config.setdefault("provider", {}).setdefault(PROVIDER_NAME, {})
    target.update({"npm": "@ai-sdk/openai-compatible", "name": "VSHN US AI", "models": sorted_models})

    provider_span = object_span(original, "provider")
    if provider_span:
        target_span = object_span(original, PROVIDER_NAME, provider_span[0], provider_span[1])
        if target_span:
            indent = line_indent(original, target_span[0])
            body = render_members(target, indent)
            original = original[: target_span[0] + 1] + "\n" + body + "\n" + indent + original[target_span[1] - 1 :]
        else:
            indent = line_indent(original, provider_span[0])
            body = render_members({PROVIDER_NAME: target}, indent)
            original = original[: provider_span[0] + 1] + "\n" + body + "," + original[provider_span[0] + 1 :]
    else:
        body = render_members({"provider": {PROVIDER_NAME: target}}, "")
        close = original.rfind("}")
        separator = "\n" if original[:close].rstrip().endswith(",") else ",\n"
        original = original[:close] + separator + body + "\n" + original[close:]

    try:
        patched = json.loads(normalize_jsonc(original))
    except json.JSONDecodeError as e:
        print(f"Refusing to write {config_path}: patched config does not parse: {e}", file=sys.stderr)
        sys.exit(1)
    if patched.get("provider", {}).get(PROVIDER_NAME, {}).get("models") != sorted_models:
        print(f"Refusing to write {config_path}: patched config does not contain the intended models", file=sys.stderr)
        sys.exit(1)

    with open(config_path, "w") as f:
        f.write(original)

    print(f"Updated {len(sorted_models)} models in {config_path}")


def list_models(models):
    """Prettyprint the available models grouped by price class."""
    by_class = {}
    presets = []

    for model in models:
        model_id = model.get("id", "")
        name = model.get("name", model_id)
        pc = get_price_class(model_id)
        if is_preset(model_id, model):
            presets.append(model)
        elif pc:
            by_class.setdefault(pc, []).append((model_id, name))
        else:
            by_class.setdefault("other", []).append((model_id, name))

    for prefix in PRICE_CLASSES:
        if prefix in by_class:
            print(f"\n  {prefix.upper()}:")
            for mid, name in sorted(by_class[prefix]):
                print(f"    {mid:50s}  →  {name}")

    if "other" in by_class:
        print("\n  OTHER:")
        for mid, name in sorted(by_class["other"]):
            print(f"    {mid:50s}  →  {name}")

    if presets:
        print("\n  PRESETS (excluded by default):")
        for model in presets:
            mid = model.get("id", "")
            name = model.get("name", mid)
            print(f"    {mid:50s}  →  {name}")


def main():
    parser = argparse.ArgumentParser(description="Update VSHN US AI models in opencode config")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Include all non-preset models (not just one per price class)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List available models without updating config",
    )
    parser.add_argument(
        "--price-class",
        choices=PRICE_CLASSES,
        help="Only include models from a specific price class",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("US_AI_API_KEY"),
        help="API key for authentication (or set US_AI_API_KEY env var)",
    )
    parser.add_argument(
        "--api-base-url",
        default=API_BASE_URL,
        help=f"API base URL (default: {API_BASE_URL})",
    )
    parser.add_argument(
        "--config-path",
        default=CONFIG_PATH,
        help=f"Path to opencode.jsonc (default: {CONFIG_PATH})",
    )

    args = parser.parse_args()

    # Resolve API key: CLI flag > env var > prompt
    api_key = args.api_key or os.environ.get("US_AI_API_KEY")
    if not api_key:
        api_key = getpass.getpass("US AI API key: ")

    # Fetch models from API
    models = fetch_models(api_key=api_key, base_url=args.api_base_url)

    # Determine mode
    if args.list:
        mode = "list"
    elif args.all:
        mode = "all"
    else:
        mode = "default"

    # Filter models
    filtered = filter_models(models, mode=mode, price_class=args.price_class)

    if args.list:
        list_models(models)
        print(f"\n  {len(filtered)} model(s) would be included in '{mode}' mode")
        return

    # Show what will be updated
    print("Models to include:")
    for model in filtered:
        model_id = model.get("id", "")
        print(f"  {model_id}  →  {get_display_name(model)}")

    # Update config
    update_config(
        filtered,
        config_path=args.config_path,
    )


if __name__ == "__main__":
    main()
