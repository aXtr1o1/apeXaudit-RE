# tests/test_extract_agent_name.py
from unittest.mock import MagicMock, patch
from api.database import extract_agent_name

def _mock_openai_response(content: str):
    mock_resp = MagicMock()
    mock_resp.choices = [MagicMock(message=MagicMock(content=content))]
    return mock_resp

@patch("api.database.AZURE_KEY", "x-key")
@patch("api.database.AZURE_ENDPOINT", "https://example.openai.azure.com")
@patch("api.database.OPENAI_MODEL", "gpt-4o-mini")
@patch("api.database.OpenAI")
def test_extract_agent_name_valid_json(mock_openai_cls):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response(
        '{"Agent Name":"ravi","Client Name":"kumar"}'
    )
    mock_openai_cls.return_value = mock_client

    out = extract_agent_name("This is Ravi speaking. May I know your name?", "call.wav")
    assert out["agent_name"] == "Ravi"
    assert out["client_name"] == "Kumar"

@patch("api.database.AZURE_KEY", "x-key")
@patch("api.database.OpenAI")
def test_extract_agent_name_invalid_json_fallback(mock_openai_cls):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response("Agent: Ravi")
    mock_openai_cls.return_value = mock_client

    out = extract_agent_name("hello transcript", "call.wav")
    assert out["agent_name"].startswith("Agent_")
    assert out["client_name"].startswith("Client_")

def test_extract_agent_name_empty_transcript_fallback():
    out = extract_agent_name("", "call.wav")
    assert out["agent_name"].startswith("Agent_")
    assert out["client_name"].startswith("Client_")