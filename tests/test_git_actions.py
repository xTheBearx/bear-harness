"""Check Git command availability by selection and operation state."""

from dataclasses import replace

import pytest

from bear_harness.git_actions import (
    GROUPS,
    ROW_ACTIONS,
    SECTIONS,
    Activity,
    Selection,
    command_states,
)

ACTIVE = Activity(
    active=True,
    busy="",
    writing=False,
    host_busy=False,
    editing=False,
    status={"is_repo": True, "head": "abc"},
)
SELECTED = Selection(
    keys=[("worktree", "file")],
    mode="changes",
    offset=0,
    has_message=True,
    amend=False,
)


def enabled(activity, selection=SELECTED):
    states = command_states(activity, selection, {"earlier": True})
    return {name for name, available in states.items() if available}


def test_every_toolbar_button_has_a_matching_menu_command():
    assert set(ROW_ACTIONS) == {s.lower() for s in SECTIONS}
    for mode, titles in ROW_ACTIONS.items():
        assert titles.keys() <= GROUPS[mode.title()].keys()


@pytest.mark.parametrize(
    "state",
    [
        {"active": False},
        {"busy": "refresh"},
        {"writing": True},
        {"host_busy": True},
        {"editing": True},
        {"status": {}},
    ],
)
def test_no_commands_during_writes_or_when_unavailable(state):
    assert not enabled(replace(ACTIVE, **state))


def test_disabled_reason_tracks_the_operation_that_must_finish_first():
    waiting = replace(ACTIVE, host_busy=True, editing=True)
    both_busy = replace(waiting, busy="refresh")
    assert both_busy.reason() == "Wait for Git to finish."
    assert waiting.reason() == "Wait for the assistant to finish."
    draft = replace(waiting, host_busy=False)
    assert draft.reason() == "Stage or discard the edited result first."
    assert ACTIVE.reason() == ""


def test_initialization_requires_an_idle_nonrepository():
    activity = replace(ACTIVE, status={"is_repo": False})
    assert enabled(activity) == {"init", "clone"}
    assert not enabled(replace(activity, host_busy=True))
    assert not enabled(replace(activity, busy="init"))


def test_preview_allows_only_actions_without_a_git_process():
    busy = replace(ACTIVE, busy="preview")
    assert busy.browsing
    assert enabled(busy) == {"open"}
    history = replace(SELECTED, keys=[("history", "abc")], mode="history")
    assert enabled(busy, history) == {"copy_hash"}
    assert not enabled(busy, replace(history, keys=[]))
    assert not enabled(replace(busy, editing=True), history)


def test_staging_does_not_discard_untracked_files_or_mix_index_rows():
    selection = replace(SELECTED, keys=[*SELECTED.keys, ("untracked", "new")])
    assert "stage" in enabled(ACTIVE, selection)
    assert "discard" not in enabled(ACTIVE, selection)
    mixed = replace(selection, keys=[*selection.keys, ("staged", "file")])
    assert enabled(ACTIVE, mixed).isdisjoint(
        {"stage", "unstage", "discard", "open"}
    )


def test_conflict_resolution_gates_bulk_edits_and_continue():
    conflict = {"index": "U", "worktree": "U", "conflict": True}
    changed = {"index": "M", "worktree": "M", "conflict": False}
    state = dict(ACTIVE.status, entries=[conflict, changed], operation="merge")
    blocked = enabled(replace(ACTIVE, status=state))
    assert "abort" in blocked
    assert blocked.isdisjoint(
        {"stage_all", "unstage_all", "continue", "skip", "commit"}
    )
    resolved = enabled(replace(ACTIVE, status=dict(state, entries=[changed])))
    assert {"stage_all", "unstage_all", "continue"} <= resolved
    assert "commit" not in resolved
    rebase = enabled(replace(ACTIVE, status=dict(state, operation="rebase")))
    assert "skip" in rebase
