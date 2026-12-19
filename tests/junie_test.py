import json
from pathlib import Path


def test_junie_aisix_profile_uses_openai_chat_completions() -> None:
    profile_path = Path(__file__).parents[1] / "deploys/junie/files/aisix.json"

    profile = json.loads(profile_path.read_text())

    assert profile["id"] == "${JUNIE_AISIX_MODEL}"
    assert profile["baseUrl"] == "http://127.0.0.1:13309/v1/chat/completions"
    assert profile["apiType"] == "OpenAICompletion"
    assert profile["apiKey"] == "${JUNIE_AISIX_API_KEY}"
