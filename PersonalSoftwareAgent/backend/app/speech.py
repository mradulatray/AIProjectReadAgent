"""Read text aloud with the macOS `say` command, entirely on this Mac.

Browsers offer web pages only the basic system voices. `say` can also use the natural Siri ones.
"""
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List

SAY = "/usr/bin/say"
DEFAULTS = "/usr/bin/defaults"
WORDS_PER_MINUTE = 175
VOICE_LINE = re.compile(r"^(.+?)\s+((?:en|hi)_[A-Z]{2})\s+#", re.MULTILINE)
LANGUAGE_SUFFIX = re.compile(r" \(English \(.+\)\)$")
SYSTEM_VOICE = re.compile(r'\ben[\w-]*"?,\s*\{.*?voiceId = "?([\w.-]+)', re.DOTALL)
# Used when the voice chosen in System Settings is not available.
PREFERRED = ("Aman", "Tara", "Samantha")
# Joke and robotic voices that macOS lists next to the real ones.
NOVELTY = re.compile(
    r"^(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Eddy|Flo|Fred|Good News|Grandma|Grandpa|Jester|Junior|"
    r"Kathy|Organ|Ralph|Reed|Rocko|Sandy|Shelley|Superstar|Trinoids|Whisper|Wobble|Zarvox)\b"
)


class SpeechError(Exception):
    pass


def _system_voice() -> str:
    """Name of the English voice chosen in System Settings, or an empty string."""
    try:
        proc = subprocess.run(
            [DEFAULTS, "read", "com.apple.Accessibility", "SpokenContentDefaultVoiceSelectionsByLanguage"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    match = SYSTEM_VOICE.search(proc.stdout) if proc.returncode == 0 else None
    return match.group(1).rsplit(".", 1)[-1] if match else ""


def list_voices(language: str = "en") -> List[Dict[str, str]]:
    """Voices for English (`en`) or Hindi (`hi`), the default one first."""
    try:
        proc = subprocess.run([SAY, "-v", "?"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SpeechError("The voices of this Mac could not be listed.") from exc
    # macOS can list a Siri voice twice, and as "Aman" or "Aman (English (India))". `say` accepts the short name.
    found = {
        LANGUAGE_SUFFIX.sub("", name): lang.replace("_", "-")
        for name, lang in VOICE_LINE.findall(proc.stdout) if lang.startswith(language) and not NOVELTY.match(name)
    }
    voices = [{"name": name, "lang": lang} for name, lang in found.items()]
    if not voices:
        raise SpeechError(f"No {'Hindi' if language == 'hi' else 'English'} voice is installed on this Mac.")
    wanted = [name for name in (_system_voice(), *PREFERRED) if name]

    def rank(voice: Dict[str, str]) -> int:
        return next((i for i, name in enumerate(wanted) if voice["name"].split(" (")[0] == name), len(wanted))

    return sorted(voices, key=rank)


def synthesize(text: str, voice: str, speed: float, language: str = "en") -> bytes:
    """Return `text` as WAV audio. An unknown voice falls back to the default one."""
    names = [v["name"] for v in list_voices(language)]
    name = voice if voice in names else names[0]
    # `[[...]]` holds commands for the speech engine; the text must not contain any.
    plain = text.replace("[[", " ").replace("]]", " ")
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "speech.wav"
        try:
            # The text goes through stdin, so it can never be read as an option.
            proc = subprocess.run(
                [SAY, "-v", name, "-r", str(round(WORDS_PER_MINUTE * speed)), "-o", str(out),
                 "--data-format=LEI16@24000", "-f", "-"],
                input=plain, capture_output=True, text=True, timeout=60, check=False,
            )
            audio = out.read_bytes() if proc.returncode == 0 else b""
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SpeechError("The text could not be read aloud.") from exc
    if not audio:
        raise SpeechError("The text could not be read aloud.")
    return audio
