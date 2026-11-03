from app.claude_agent import build_system_prompt, parse_confidence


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
