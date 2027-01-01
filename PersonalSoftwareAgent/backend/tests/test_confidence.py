from app.claude_agent import build_system_prompt, parse_confidence, strip_sources


def test_high_confidence_is_answer():
    body, conf, ask = parse_confidence("CONFIDENCE: 92\nIt is in `A.swift:3`.", 80)
    assert (body, conf, ask) == ("It is in `A.swift:3`.", 92, False)


def test_low_confidence_asks():
    body, conf, ask = parse_confidence("CONFIDENCE: 55\n- Which login?", 80)
    assert conf == 55 and ask and body == "- Which login?"


def test_missing_marker_is_plain_answer():
    assert parse_confidence("Just text", 80) == ("Just text", None, False)


def test_prompt_mentions_threshold():
    from app.repo import RepoInfo  # noqa: F401
    assert "CONFIDENCE:" in build_system_prompt.__globals__["COMMON_PROMPT"]


def test_sources_list_is_removed_from_the_answer():
    for marker in ("SOURCES:", "**SOURCES:**", "## SOURCES"):
        assert strip_sources(f"Login needs an OTP.\n\n{marker}\n\n- `a/B.swift:3`\n- `a/C.swift:4-9`\n") == "Login needs an OTP."


def test_answer_text_is_never_cut_off():
    for text in ("No list here.", "SOURCES:\n- `A.swift:3`\n\nMore answer text.", "The SOURCES: label is on the form."):
        assert strip_sources(text) == text
