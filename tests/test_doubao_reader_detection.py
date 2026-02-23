from __future__ import annotations

from dataclasses import dataclass

import src.doubaoplus.doubao_reader as reader_mod


@dataclass
class _Rect:
    left: int
    top: int
    right: int
    bottom: int


class _ControlType:
    WindowControl = 50032
    PaneControl = 50033
    DocumentControl = 50030
    TextControl = 50020


class _FakeAuto:
    ControlType = _ControlType


class _FakeControl:
    def __init__(
        self,
        name: str,
        control_type: int,
        rect: _Rect,
        pid: int = 1000,
        children: list["_FakeControl"] | None = None,
        value: str = "",
        legacy_value: str = "",
    ) -> None:
        self.Name = name
        self.ControlType = control_type
        self.BoundingRectangle = rect
        self.ProcessId = pid
        self._children = children or []
        self._value = value
        self._legacy_value = legacy_value

    def GetChildren(self):
        return self._children

    def GetValuePattern(self):
        if not self._value:
            return None
        return type("ValuePattern", (), {"Value": self._value})()

    def GetLegacyIAccessiblePattern(self):
        if not self._legacy_value:
            return None
        return type("LegacyPattern", (), {"Value": self._legacy_value})()


def test_structure_candidate_gets_high_score(monkeypatch) -> None:
    monkeypatch.setattr(reader_mod, "auto", _FakeAuto)
    reader = reader_mod.DoubaoReader(debug=False)

    panel = _FakeControl(
        name="",
        control_type=_ControlType.PaneControl,
        rect=_Rect(1200, 1120, 2250, 1320),
        pid=4321,
        children=[
            _FakeControl("", _ControlType.DocumentControl, _Rect(1250, 1160, 2190, 1260), pid=4321),
            _FakeControl("你好，这是一段比较长的识别文本", _ControlType.TextControl, _Rect(1270, 1160, 2100, 1240), pid=4321),
            _FakeControl("清空", _ControlType.TextControl, _Rect(1650, 1260, 1710, 1290), pid=4321),
            _FakeControl("复制", _ControlType.TextControl, _Rect(1720, 1260, 1780, 1290), pid=4321),
            _FakeControl("插入", _ControlType.TextControl, _Rect(1790, 1260, 1860, 1290), pid=4321),
        ],
    )

    evaluation = reader._evaluate_candidate(panel)
    assert evaluation is not None
    assert evaluation.score >= 10
    assert evaluation.has_document is True
    assert evaluation.button_hits >= 2
    assert evaluation.has_asr_url is False


def test_asr_url_candidate_matches_without_buttons_or_long_text(monkeypatch) -> None:
    monkeypatch.setattr(reader_mod, "auto", _FakeAuto)
    reader = reader_mod.DoubaoReader(debug=False)

    panel = _FakeControl(
        name="",
        control_type=_ControlType.DocumentControl,
        rect=_Rect(1287, 1203, 1893, 1314),
        pid=4321,
        value="chrome://doubao-global-asr/home?enter_from=shortcut&viewId=313",
        children=[
            _FakeControl(".", _ControlType.TextControl, _Rect(1300, 1230, 1310, 1240), pid=4321),
        ],
    )

    evaluation = reader._evaluate_candidate(panel)
    assert evaluation is not None
    assert evaluation.has_asr_url is True
    assert evaluation.score >= 20


def test_non_panel_candidate_keeps_low_score(monkeypatch) -> None:
    monkeypatch.setattr(reader_mod, "auto", _FakeAuto)
    reader = reader_mod.DoubaoReader(debug=False)

    candidate = _FakeControl(
        name="Random Window",
        control_type=_ControlType.WindowControl,
        rect=_Rect(100, 100, 1100, 300),
        pid=8765,
        children=[
            _FakeControl("just some long text without controls", _ControlType.TextControl, _Rect(200, 150, 600, 170), pid=8765),
        ],
    )

    evaluation = reader._evaluate_candidate(candidate)
    assert evaluation is not None
    assert evaluation.score < 10
    assert evaluation.has_asr_url is False


def test_extract_best_text_prefers_text_over_asr_document(monkeypatch) -> None:
    monkeypatch.setattr(reader_mod, "auto", _FakeAuto)
    reader = reader_mod.DoubaoReader(debug=False)

    panel = _FakeControl(
        name="",
        control_type=_ControlType.PaneControl,
        rect=_Rect(1287, 1203, 1893, 1314),
        pid=4321,
        children=[
            _FakeControl(
                "chrome://doubao-global-asr/home?enter_from=shortcut&viewId=313",
                _ControlType.DocumentControl,
                _Rect(1300, 1210, 1880, 1230),
                pid=4321,
            ),
            _FakeControl(
                "明天下午两点高铁回家，回去后整理一下。",
                _ControlType.TextControl,
                _Rect(1320, 1235, 1840, 1260),
                pid=4321,
            ),
        ],
    )

    text = reader._extract_best_text(panel)
    assert "明天下午两点高铁回家" in text
    assert "doubao-global-asr" not in text


def test_extract_best_text_strips_trailing_button_labels(monkeypatch) -> None:
    monkeypatch.setattr(reader_mod, "auto", _FakeAuto)
    reader = reader_mod.DoubaoReader(debug=False)

    panel = _FakeControl(
        name="",
        control_type=_ControlType.PaneControl,
        rect=_Rect(1200, 1100, 2250, 1320),
        pid=4321,
        children=[
            _FakeControl(
                "这是一段完整的语音输入内容，最后不应该带按钮词 清空 复制 插入",
                _ControlType.TextControl,
                _Rect(1320, 1235, 1840, 1260),
                pid=4321,
            ),
        ],
    )

    text = reader._extract_best_text(panel)
    assert text.endswith("最后不应该带按钮词")
    assert "清空 复制 插入" not in text
