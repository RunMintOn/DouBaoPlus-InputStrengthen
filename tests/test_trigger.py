from src.doubaoplus.trigger import detect_trigger, detect_trigger_with_tail_window


def test_trigger_detected_at_end() -> None:
    result = detect_trigger("今天开会内容整理一下 括号优化", "括号优化")
    assert result.triggered is True
    assert result.cleaned_text == "今天开会内容整理一下"


def test_trigger_detected_with_trailing_punctuation() -> None:
    result = detect_trigger("请帮我整理这段话，括号优化。", "括号优化")
    assert result.triggered is True
    assert result.cleaned_text == "请帮我整理这段话"


def test_trigger_detected_with_quotes_and_ellipsis() -> None:
    result = detect_trigger("请帮我整理这段话，括号优化……”", "括号优化")
    assert result.triggered is True
    assert result.cleaned_text == "请帮我整理这段话"


def test_trigger_not_detected_in_middle() -> None:
    result = detect_trigger("括号优化 这四个字在开头，不应触发", "括号优化")
    assert result.triggered is False


def test_trigger_not_detected_for_empty_text() -> None:
    result = detect_trigger("   ", "括号优化")
    assert result.triggered is False
    assert result.cleaned_text == ""


def test_trigger_not_detected_when_keyword_empty() -> None:
    raw = "保留原文，不应该触发"
    result = detect_trigger(raw, " ")
    assert result.triggered is False
    assert result.cleaned_text == raw


def test_trigger_detected_in_near_tail_window() -> None:
    raw = "回家之后整理一下文档，括号优化@@"
    result = detect_trigger_with_tail_window(raw, "括号优化", tail_window_chars=20)
    assert result.triggered is True
    assert result.cleaned_text == "回家之后整理一下文档"


def test_trigger_not_detected_when_keyword_followed_by_words() -> None:
    raw = "回家之后整理一下文档，括号优化然后发给你"
    result = detect_trigger_with_tail_window(raw, "括号优化", tail_window_chars=30)
    assert result.triggered is False
