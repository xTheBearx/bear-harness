"""Agents are dragged onto their lead in the list of agents."""

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QContextMenuEvent,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from bear_harness.agent_drag import KIND, OUT, DropOut
from bear_harness.hierarchy import Rights
from bear_harness.team import load_team

from .support import EDIT, until
from .test_agent_mail import start
from .test_api_agents import add
from .test_leads_window import deciding, waits_for

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
MOVE = Qt.DropAction.MoveAction


@pytest.fixture
def w(make, api, server, project):
    """A website agent named fake, and the API agents chief and helper."""
    (project / "a.vhd").write_text("begin\n  q <= d;\nend;\n")
    w = make()
    site = w._chat
    add(w, "chief")
    add(w, "helper")
    w.use_page(site)
    w.show_agents()
    return w


def line(w, name):
    return [row.name for row in w.agents.table.rows].index(name)


def spot(w, name):
    table = w.agents.table
    if not name:  # below the rows
        return QPoint(20, table.viewport().height() - 20)
    return table.visualItemRect(table.item(line(w, name), 2)).center()


def drag(w, name):
    """Start a drag without the window system, which has none here."""
    table = w.agents.table
    table.dragged = name
    table.dragging.emit(name)
    data = QMimeData()
    data.setData(KIND, name.encode())
    return data


def over(w, data, name):
    """Move to an agent. Returns whether it takes the drop."""
    table = w.agents.table
    start = spot(w, table.dragged)  # where it cannot be dropped
    event = QDragEnterEvent(start, MOVE, data, LEFT, NONE)
    table.dragEnterEvent(event)
    assert event.isAccepted()  # or Qt sends no moves
    event = QDragMoveEvent(spot(w, name), MOVE, data, LEFT, NONE)
    table.dragMoveEvent(event)
    return event.isAccepted()


def drop(w, name, target):
    data = drag(w, name)
    if can := over(w, data, target):
        event = QDropEvent(QPointF(spot(w, target)), MOVE, data, LEFT, NONE)
        w.agents.table.dropEvent(event)
    said = w.status.text()
    w.agents.table.end_drag()
    return can, said


def order(w):
    return [row.cells()[0] for row in w.agents.table.rows]


def test_agent_goes_under_another_and_out_again(w):
    can, said = drop(w, "fake", "chief")
    assert can and w.agent_tree().above("fake") == ["chief"]
    assert said == (
        "fake reports to chief. chief may approve its edits and commands."
    )
    assert order(w) == ["chief", "└ fake", "helper"]
    assert w.arranging is None  # without the other window
    saved = {a.name: a for a in load_team()[0]}
    assert saved["fake"].lead == "chief"
    drop(w, "chief", "helper")
    assert order(w) == ["helper", "└ chief", "    └ fake"]
    can, said = drop(w, "fake", "")
    assert can and w.agent_tree().above("fake") == []
    assert said == "fake reports to you. You decide its requests."


def test_drops_that_cannot_be(w):
    drop(w, "fake", "chief")
    drop(w, "chief", "helper")
    before = w.agent_tree().places
    for name, target, why in (
        ("helper", "fake", "fake is under helper, so it cannot lead helper."),
        ("chief", "fake", "fake is under chief, so it cannot lead chief."),
        ("fake", "chief", "fake reports to chief already."),
        ("helper", "", "helper reports to you already."),
    ):
        assert drop(w, name, target) == (False, why)
        w.agents.table.dragged = name
        w.agents.table.drop_at(line(w, target) if target else OUT)
        w.agents.table.end_drag()
    assert not drop(w, "fake", "fake")[0]
    assert w.agent_tree().places == before


def test_place_to_drop_is_shown(w):
    drop(w, "fake", "chief")
    table, out = w.agents.table, w.agents.findChild(DropOut)
    assert out.isHidden()
    data = drag(w, "fake")
    assert out.isVisible()
    assert over(w, data, "helper") and table.target == (line(w, "helper"), True)
    assert not over(w, data, "chief") and table.target[1] is False
    event = QDragEnterEvent(QPoint(5, 5), MOVE, data, LEFT, NONE)
    out.dragEnterEvent(event)
    assert event.isAccepted() and table.target == (OUT, True)
    out.dropEvent(QDropEvent(QPointF(5, 5), MOVE, data, LEFT, NONE))
    table.end_drag()
    assert w.agent_tree().above("fake") == []
    assert out.isHidden() and table.target is None
    drag(w, "fake")
    assert out.isHidden()  # it reports to the user already
    table.end_drag()


def test_rights_are_those_of_the_lead(w, server, api, project):
    """A drop hands over no more than the lead may do, and a website lead
    gets no commands."""
    assert drop(w, "chief", "fake")[1].endswith(
        "fake may approve its edits. The rest comes to you."
    )
    drop(w, "chief", "")
    w.change_lead("chief", {"rights": Rights(edits=False, commands=False)})
    _can, said = drop(w, "fake", "chief")
    assert said.endswith("You still decide its requests.")
    server.replies += [EDIT, "Fine."]
    start(w, "Change it")
    site = w._chat
    waits_for(w, site, "")
    w.change_lead("chief", {"rights": Rights()})
    drop(w, "fake", "")
    api.replies += [deciding(), "I allowed it."]
    assert site.conversation.approval  # still the user's
    w.assistant.decline.emit(site.conversation.approval, "")
    until(lambda: not w.agents_busy)
    server.replies += [EDIT, "Done."]
    drop(w, "fake", "chief")
    start(w, "Again")
    until(lambda: len(w.decisions) == 2 and not w.agents_busy)
    assert [d.decider for d in w.decisions] == ["", "chief"]


def test_press_chooses_only_when_the_button_is_up(w):
    table, place = w.agents.table, spot(w, "helper")
    front = w._chat
    QTest.mousePress(table.viewport(), LEFT, NONE, place)
    assert w._chat is front  # it could be the start of a drag
    QTest.mouseRelease(table.viewport(), LEFT, NONE, place)
    assert w._chat.agent.name == "helper"


def test_drag_leaves_the_chosen_agent(w):
    table, front = w.agents.table, w._chat
    QTest.mousePress(table.viewport(), LEFT, NONE, spot(w, "helper"))
    drop(w, "helper", "chief")
    assert w._chat is front and w.agent_tree().above("helper") == ["chief"]
    assert table.rows[table.currentRow()].name == "fake"


def test_news_waits_for_the_end_of_a_drag(w):
    data = drag(w, "fake")
    shown = list(w.agents.table.rows)
    w.set_lead("helper", "chief")
    assert w.agents.table.rows == shown
    assert over(w, data, "chief")
    w.agents.table.end_drag()
    assert order(w) == ["fake", "chief", "└ helper"]


def test_other_things_are_not_taken(w):
    data = QMimeData()
    data.setText("fake")
    event = QDragEnterEvent(spot(w, "chief"), MOVE, data, LEFT, NONE)
    w.agents.table.dragEnterEvent(event)
    assert not event.isAccepted()


def leads(menu):
    sub = next(a.menu() for a in menu.actions() if a.text() == "Reports to")
    return {a.text(): a for a in sub.actions()}


def test_same_without_a_mouse(w):
    """The menu key opens the menu of the chosen agent."""
    table = w.agents.table
    table.setFocus()
    place = table.visualItemRect(table.currentItem()).center()
    reason = QContextMenuEvent.Reason.Keyboard
    where = table.viewport().mapToGlobal(place)
    QApplication.sendEvent(
        table.viewport(), QContextMenuEvent(reason, place, where)
    )
    menu = until(lambda: w.findChild(QMenu, options=_direct()))
    while "Reports to" not in [a.text() for a in menu.actions()]:
        menu = [m for m in w.findChildren(QMenu) if m.isVisible()][-1]
    choices = leads(menu)
    assert list(choices) == ["You", "chief", "helper"]
    assert choices["You"].isChecked()
    choices["chief"].trigger()
    assert w.agent_tree().above("fake") == ["chief"]
    menu.close()


def _direct():
    return Qt.FindChildOption.FindChildrenRecursively
