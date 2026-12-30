"""Edge cases at the settings, source and simulator boundaries."""

import json

from bear_harness.hdl import HdlSettings, unfinished


def test_unknown_null_setting_does_not_discard_the_selected_compiler(
    tmp_path, monkeypatch
):
    path = tmp_path / "hdl.json"
    monkeypatch.setattr(HdlSettings, "file", staticmethod(lambda: path))
    data = {"hcomp": "selected", "future": None, "check_edits": 1}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert HdlSettings.load() == HdlSettings("selected")


def test_out_of_range_coverage_rows_do_not_hide_a_waiting_procedure():
    text = (
        "procedure verify is begin\n"
        "    assert ready;\n"
        "end procedure;\n"
        "process begin\n"
        "    verify;\n"
        "end process;"
    )
    counts = {2: 0, 5: 0}
    assert unfinished(text, True, 2, counts)
    assert unfinished(text, True, 2, counts | {0: 1, 99: 1})
