"""Exercise conflict buttons, shortcuts and the Git menu."""

import shutil
import subprocess

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from bear_harness import theme
from bear_harness.git_api import Repository
from bear_harness.git_conflicts import ConflictEditor

FIRST = (
    "<<<<<<< HEAD\nleft 😀\n||||||| base\n"
    "old\n=======\nright\n>>>>>>> incoming\n"
)
SECOND = "<<<<<<<<< HEAD\nlocal\n=========\nremote\n>>>>>>>>> branch\n"
WORKING = "start 😀\u00a0here\n" + FIRST + "middle\n" + SECOND + "end"


def detail(**changes):
    return (
        dict(
            path="a project/src/test.txt",
            version="original",
            ours="start 😀\u00a0here\nleft 😀\nmiddle\nlocal\nend",
            base="start 😀\u00a0here\nold\nmiddle\nend",
            theirs="start 😀\u00a0here\nright\nmiddle\nremote\nend",
            binary=False,
            working=WORKING,
        )
        | changes
    )


@pytest.fixture
def editor():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark")
    widget = ConflictEditor()
    widget.resize(540, 400)
    widget.show()
    widget.load(detail())
    app.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    theme.apply(app)
    app.processEvents()


def _verify_conflict_navigation(editor):
    assert not editor.dirty()
    assert not editor.buttons["manual"].isEnabled()
    for key, area in editor.sources.items():
        assert area.isReadOnly() and area.extraSelections()
        assert (
            area.document().toRawText().replace("\u2029", "\n") == detail()[key]
        )

    QTest.keyClick(editor.result, Qt.Key.Key_F7)
    assert editor.position.text() == "2 of 2"
    QTest.keyClick(
        editor.result, Qt.Key.Key_F7, Qt.KeyboardModifier.ShiftModifier
    )
    assert editor.position.text() == "1 of 2"
    QTest.mouseClick(editor.buttons["next"], Qt.MouseButton.LeftButton)
    QTest.mouseClick(editor.buttons["theirs"], Qt.MouseButton.LeftButton)


def test_navigation_keyboard_mouse_and_versioned_result(editor):
    requests = []
    editor.resolve.connect(requests.append)
    _verify_conflict_navigation(editor)
    assert editor.dirty() and editor.position.text() == "1 of 1"
    assert not requests and not editor.commands["manual"].isEnabled()
    modifiers = (
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
    )
    QTest.keyClick(editor.result, Qt.Key.Key_3, modifiers)
    assert editor.commands["manual"].isEnabled()
    assert not editor.commands["next"].isEnabled()
    QTest.keyClick(editor.result, Qt.Key.Key_Return, modifiers)
    assert requests == [
        {
            "path": detail()["path"],
            "version": "original",
            "choice": "manual",
            "text": "start 😀\u00a0here\nleft 😀\nright\nmiddle\nremote\nend",
        }
    ]
    # On success the owner clears the result. On failure we can retry.
    assert editor.dirty()
    editor.load({})
    assert not editor.dirty() and all(
        not action.isEnabled() for action in editor.commands.values()
    )


def test_menu_choice_is_undoable_and_preserves_manual_edits_and_crlf(editor):
    editor.load(detail(working=WORKING.replace("\n", "\r\n")))
    requests = []
    editor.resolve.connect(requests.append)
    menu = QMenu(editor)
    editor.populate_menu(menu)
    assert all(action in menu.actions() for action in editor.commands.values())
    editor.commands["ours"].trigger()
    assert editor.dirty()
    editor.result.undo()
    assert not editor.dirty()
    end = QTextCursor.MoveOperation.End
    editor.result.moveCursor(end)
    editor.result.insertPlainText("!")
    # Clicking inside a hunk selects that one, including after an undo.
    editor.result.setTextCursor(
        QTextCursor(editor.result.document().findBlockByNumber(2))
    )
    assert editor.position.text() == "1 of 2"
    editor.commands["ours"].trigger()
    editor.commands["theirs"].trigger()
    editor.buttons["manual"].click()
    assert (
        requests[-1]["text"]
        == "start 😀\u00a0here\r\nleft 😀\r\nmiddle\r\nremote\r\nend!"
    )


@pytest.mark.parametrize(
    "marker", ["<<<<<<< HEAD", "||||||| base", "=======", ">>>>>>> branch"]
)
def test_manual_edits_with_stray_markers_cannot_be_staged(editor, marker):
    requests = []
    editor.resolve.connect(requests.append)
    editor.result.selectAll()
    editor.result.insertPlainText(f"edited\n{marker}\n")
    assert "markers" in editor.message.text()
    editor.buttons["manual"].click()
    assert not requests
    editor.result.selectAll()
    editor.result.insertPlainText("final\n")
    editor.commands["manual"].trigger()
    assert requests[-1]["text"] == "final\n"


def test_empty_side_does_not_lose_the_next_line(editor):
    editor.load(
        detail(working="a\n<<<<<<< ours\n=======\nnew\n>>>>>>> topic\nb")
    )
    editor.buttons["ours"].click()
    assert editor.result.toPlainText() == "a\nb"


def test_byte_order_mark_and_line_endings_survive_a_text_choice(editor):
    requests = []
    editor.resolve.connect(requests.append)
    editor.load(detail(working="\ufeff" + FIRST.replace("\n", "\r\n")))
    assert not editor.dirty()
    editor.buttons["ours"].click()
    editor.buttons["manual"].click()
    assert requests[-1]["text"] == "\ufeffleft 😀\r\n"


def test_repeated_hunks_focus_the_selected_occurrence_and_keep_missing_newline(
    editor,
):
    hunk = "<<<<<<< ours\nsame\n=======\nother\n>>>>>>> theirs\n"
    editor.load(
        detail(
            ours="same\nmiddle\nsame",
            theirs="other\nmiddle\nother",
            working=hunk + "middle\n" + hunk,
        )
    )
    editor.buttons["next"].click()
    assert editor.sources["ours"].extraSelections()[0].cursor.blockNumber() == 2
    editor.buttons["ours"].click()
    editor.buttons["theirs"].click()
    assert editor.result.toPlainText() == "other\nmiddle\nsame"


def _create_conflicted_index(tmp_path):
    def git(*args, data=b""):
        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            input=data,
            capture_output=True,
            check=True,
        ).stdout

    git("init", "-q")
    git("config", "core.autocrlf", "false")
    stages = []
    for stage, content in enumerate(
        (b"original\n", b"local\n", b"remote\n"), 1
    ):
        oid = git("hash-object", "-w", "--stdin", data=content).strip().decode()
        stages.append(f"100644 {oid} {stage}\tfile.txt\n")
    git("update-index", "--index-info", data="".join(stages).encode())
    path = tmp_path / "file.txt"
    path.write_bytes(b"<<<<<<< HEAD\nlocal\n=======\nremote\n>>>>>>> branch\n")
    return git, path


@pytest.mark.skipif(not shutil.which("git"), reason="Git is not installed")
def test_real_index_stages_and_resolution(editor, tmp_path):
    git, path = _create_conflicted_index(tmp_path)
    repository = Repository(tmp_path)
    editor.load(repository.run("conflict", path=path.name))
    assert editor.sources["base"].toPlainText() == "original\n"
    requests = []
    editor.resolve.connect(requests.append)
    editor.buttons["both"].click()
    editor.buttons["manual"].click()
    assert git("ls-files", "--unmerged")
    repository.run("resolve", **requests[-1])
    assert not git("ls-files", "--unmerged")
    assert git("show", ":file.txt") == path.read_bytes() == b"local\nremote\n"


def test_binary_versions_have_explicit_whole_file_choices(editor):
    requests = []
    editor.resolve.connect(requests.append)
    editor.load(
        detail(
            binary=True,
            working="",
            base="",
            ours=None,
            theirs="",
            version="image",
        )
    )
    assert not editor.result.isVisible()
    assert editor.sources["ours"].placeholderText() == "Deleted"
    assert not editor.commands["manual"].isEnabled()
    assert not editor.commands["file_ours"].isEnabled()
    for choice in ("theirs", "delete", "mark"):
        editor.commands["file_" + choice].trigger()
        assert requests[-1] == {
            "path": detail()["path"],
            "choice": choice,
            "version": "image",
        }


def test_deleted_version_allows_restore_or_delete(editor):
    requests = []
    editor.resolve.connect(requests.append)
    editor.load(detail(working=None, theirs=None))
    assert editor.result.isVisible() and not editor.dirty()
    assert "restore" in editor.message.text()
    editor.commands["manual"].trigger()
    assert requests[-1]["text"] == detail()["ours"]
    editor.commands["file_delete"].trigger()
    assert requests[-1]["choice"] == "delete"


def test_theme_switch_keeps_resolution_and_fits_narrow_pane(editor):
    editor.buttons["ours"].click()
    for mode, width in (("light", 540), ("dark", theme.S["page-fit"])):
        theme.apply(QApplication.instance(), mode)
        editor.resize(width, 400)
        QApplication.processEvents()
        assert editor.width() == width and editor.height() == 400
        assert editor.dirty() and editor.position.text() == "1 of 1"
        assert (
            editor.result.extraSelections()[0]
            .format.background()
            .color()
            .name()
            == theme.C["chosen-bg"]
        )
        for name in ("ours", "theirs", "both", "manual", "next", "previous"):
            button = editor.buttons[name]
            assert button.isVisible() and button.toolTip()
            assert button.width() >= button.sizeHint().width()


def test_conflict_navigation_buttons_have_one_live_header(editor):
    previous, following = editor.buttons["previous"], editor.buttons["next"]
    header = previous.parentWidget()
    assert header is following.parentWidget() is editor.more.parentWidget()
    assert editor.isAncestorOf(header)
    for button, expected in [(following, "2 of 2"), (previous, "1 of 2")]:
        button.click()
        QApplication.processEvents()
        assert editor.position.text() == expected


def test_incomplete_custom_marker_blocks_never_stage(editor):
    broken = SECOND.replace("=========", "=======")
    editor.load(detail(working=broken))
    assert not editor.buttons["next"].isEnabled()
    assert "markers" in editor.message.text()
    assert not editor.commands["manual"].isEnabled()
    editor.result.setPlainText(SECOND)
    editor.buttons["both"].click()
    assert editor.commands["manual"].isEnabled()
