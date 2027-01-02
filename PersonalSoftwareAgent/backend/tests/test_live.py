"""Answers shown while they are written, and screenshots."""
import base64
import json

import pytest

from app.claude_agent import DraftReader, visible_draft
from tests.test_api import SESSION
from tests.test_features import cli, stream

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
REPLY = "CONFIDENCE: 95\nLogin calls the API.\n\n- **Step** one\nSo it ends.\n\nSOURCES:\n- `Sources/A.swift:1`"


def part(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}


START = {"type": "stream_event", "event": {"type": "message_start"}}


@pytest.mark.parametrize("size", [1, 2, 3, 7, 50, 500])
def test_draft_hides_confidence_and_sources_at_any_split(size):
    reader = DraftReader()
    drafts = [reader.read(part(REPLY[i:i + size])) for i in range(0, len(REPLY), size)]
    assert "".join(d.text for d in drafts if d) == "Login calls the API.\n\n- **Step** one\nSo it ends."


@pytest.mark.parametrize("text", ["", "CONF", "CONFIDENCE: 9", "Let me look at the login code.\nThen", "CONFIDENCE: 95\nSOUR", "CONFIDENCE: 95\n## SOURCES:"])
def test_nothing_is_shown_too_early(text):
    assert visible_draft(text) == ""


def test_draft_starts_over_with_a_new_message():
    reader = DraftReader()
    assert reader.read(START) is None
    assert reader.read(part("CONFIDENCE: 90\nHello there")).text == "Hello there"
    assert reader.read({**part("x"), "parent_tool_use_id": "t"}) is None
    assert reader.read(START).reset is True
    assert reader.read(part("CONFIDENCE: 90\nNew")).text == "New"


def test_stream_sends_the_answer_in_parts(monkeypatch, tmp_path):
    result = {"type": "result", "subtype": "success", "result": REPLY, "session_id": SESSION}
    lines = [START, part(REPLY[:30]), part(REPLY[30:]), result]
    body = "assert '--include-partial-messages' in sys.argv\n" + "".join(f"print({json.dumps(x)!r})\n" for x in lines)
    _, events = stream(monkeypatch, cli(tmp_path, body))
    text = "".join(e["text"] for e in events if e["type"] == "delta")
    assert events[-1]["type"] == "done" and text == events[-1]["response"]["answer"]


def test_screenshots_reach_claude_and_are_deleted(monkeypatch, tmp_path):
    seen = tmp_path / "seen"
    result = {"type": "result", "subtype": "success", "result": "ok", "session_id": SESSION}
    body = (
        "folder = sys.argv[sys.argv.index('--add-dir') + 1]\nprompt = sys.stdin.read()\n"
        "path = os.path.join(folder, 'screenshot-1.png')\nassert path in prompt and prompt.endswith('Which screen?')\n"
        f"assert open(path, 'rb').read() == {PNG!r}\nopen({str(seen)!r}, 'w').write(folder)\nprint({json.dumps(result)!r})\n"
    )
    _, events = stream(monkeypatch, cli(tmp_path, body), {"question": "Which screen?", "images": [base64.b64encode(PNG).decode()]})
    assert events[-1]["type"] == "done"
    from pathlib import Path
    assert not Path(seen.read_text()).exists()


@pytest.mark.parametrize("payload", [
    {"question": "x", "images": ["not base64!"]},
    {"question": "x", "images": [base64.b64encode(b"<svg>").decode()]},
    {"question": "x", "images": [base64.b64encode(PNG).decode()] * 4},
    {"task": "gap_report", "inputs": {"feature": "x"}, "images": [base64.b64encode(PNG).decode()]},
])
def test_bad_screenshots_are_rejected(client, payload):
    assert client.post("/api/chat", json=payload).status_code == 422


def test_hindi_changes_only_spoken_answers(settings, fixture_repo):
    from app.claude_agent import build_command
    from app.repo import validate_repo
    repo = [validate_repo(settings, "ios")]
    assert "Devanagari" in " ".join(build_command(settings, None, repo, spoken=True, hindi=True))
    assert "Devanagari" not in " ".join(build_command(settings, None, repo, hindi=True))
