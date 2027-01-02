import subprocess
from pathlib import Path

import pytest

from app import speech

VOICES = """Albert              en_US    # Hello! My name is Albert.
Aman                en_IN    # Hello! My name is Aman.
Aman (English (India)) en_IN    # Hello! My name is Aman.
Ava (Premium)       en_US    # Hello! My name is Ava.
Eddy (English (UK)) en_GB    # Hello! My name is Eddy.
Lekha               hi_IN    # Hello
Samantha            en_US    # Hello! My name is Samantha.
"""
CHOSEN = '(\n    en,\n        {\n        boundLanguage = en;\n        voiceId = "com.apple.voice.premium.en-US.Ava";\n    }\n)'


@pytest.fixture
def mac(monkeypatch):
    state = {"chosen": "", "calls": [], "fail": False}

    def run(cmd, **kwargs):
        if cmd[0] == speech.DEFAULTS:
            return subprocess.CompletedProcess(cmd, 0 if state["chosen"] else 1, state["chosen"], "")
        if cmd[1:] == ["-v", "?"]:
            return subprocess.CompletedProcess(cmd, 0, VOICES, "")
        state["calls"].append((cmd, kwargs))
        if not state["fail"]:
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"RIFFaudio")
        return subprocess.CompletedProcess(cmd, int(state["fail"]), "", "")

    monkeypatch.setattr(speech.subprocess, "run", run)
    return state


def test_voices_are_english_without_novelty_ones(client, mac):
    assert [v["name"] for v in client.get("/api/voices").json()["voices"]] == ["Aman", "Samantha", "Ava (Premium)"]


def test_voice_chosen_in_system_settings_comes_first(client, mac):
    mac["chosen"] = CHOSEN
    assert client.get("/api/voices").json()["voices"][0]["name"] == "Ava (Premium)"


def test_speak_returns_audio_and_passes_text_safely(client, mac):
    res = client.post("/api/speak", json={"text": "-o /tmp/x [[rate 900]] hi", "voice": "Samantha", "speed": 0.8})
    assert res.status_code == 200 and res.headers["content-type"] == "audio/wav" and res.content == b"RIFFaudio"
    cmd, kwargs = mac["calls"][0]
    assert cmd[cmd.index("-v") + 1] == "Samantha" and cmd[cmd.index("-r") + 1] == "140"
    assert "[[" not in kwargs["input"] and not any("/tmp/x" in part for part in cmd)


def test_unknown_voice_uses_the_default(client, mac):
    assert client.post("/api/speak", json={"text": "hi", "voice": "--help"}).status_code == 200
    cmd = mac["calls"][0][0]
    assert cmd[cmd.index("-v") + 1] == "Aman"


def test_speak_failure_and_bad_input(client, mac):
    mac["fail"] = True
    assert client.post("/api/speak", json={"text": "hi"}).json()["error"]["code"] == "speech_failed"
    assert client.post("/api/speak", json={"text": ""}).status_code == 422
    assert client.post("/api/speak", json={"text": "hi", "speed": 9}).status_code == 422


def test_hindi_voices(client, mac):
    assert client.get("/api/voices?language=hi").json()["voices"] == [{"name": "Lekha", "lang": "hi-IN"}]
    client.post("/api/speak", json={"text": "नमस्ते", "language": "hi"})
    cmd, kwargs = mac["calls"][0]
    assert cmd[cmd.index("-v") + 1] == "Lekha" and kwargs["input"] == "नमस्ते"
