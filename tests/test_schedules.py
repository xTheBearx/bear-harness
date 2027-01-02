"""When schedules are due, what is saved of them, and the clock."""

import json
import time
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from bear_harness.mail_store import TIMED, Message
from bear_harness.schedule_desk import GRACE, ScheduleDesk
from bear_harness.schedule_store import (
    Schedule,
    load_schedules,
    save_schedules,
    schedules_file,
)
from bear_harness.schedule_times import Timing, moment

WORK = (0, 1, 2, 3, 4)


def at(text):
    return datetime.fromisoformat(text).timestamp()


def due(timing, now, last=None):
    found = timing.next_after(at(now), last and at(last))
    return found and datetime.fromtimestamp(found).isoformat(" ", "minutes")


@pytest.fixture
def chicago(monkeypatch):
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_when_it_is_due_next():
    once = Timing("once", "2027-01-04T17:30")
    assert due(once, "2027-01-04 17:29") == "2027-01-04 17:30"
    assert due(once, "2027-01-04 17:30") is None
    work = Timing("days", "09:00", WORK)
    assert due(work, "2027-01-01 08:59") == "2027-01-01 09:00"  # a Friday
    assert due(work, "2027-01-01 09:00") == "2027-01-04 09:00"
    sunday = Timing("days", "09:00", (6,))
    assert due(sunday, "2027-01-03 09:00") == "2027-01-10 09:00"
    half = Timing("every", minutes=30)
    assert due(half, "2027-01-01 08:10") == "2027-01-01 08:40"
    # It stays in step, however late it is looked at.
    late = due(half, "2027-01-01 11:05", "2027-01-01 08:40")
    assert late == "2027-01-01 11:10"


def test_nine_stays_nine_when_summer_time_begins(chicago):
    daily = Timing("days", "09:00", tuple(range(7)))
    assert due(daily, "2027-03-13 09:00") == "2027-03-14 09:00"
    assert at("2027-03-14 09:00") - at("2027-03-13 09:00") == 23 * 3600
    # A time that this night does not have comes an hour later, once.
    night = Timing("days", "02:30", tuple(range(7)))
    assert due(night, "2027-03-13 12:00") == "2027-03-14 03:30"
    assert due(night, "2027-03-14 03:30") == "2027-03-15 02:30"
    # One that a night has twice comes once.
    assert due(night, "2027-11-07 02:30") == "2027-11-08 02:30"


def test_words_for_times():
    for timing, words in (
        (Timing("every", minutes=30), "Every 30 minutes"),
        (Timing("every", minutes=60), "Every hour"),
        (Timing("every", minutes=180), "Every 3 hours"),
        (Timing("days", "09:00", range(7)), "Every day at 09:00"),
        (Timing("days", "09:00", WORK), "Mon to Fri at 09:00"),
        (Timing("days", "09:00", (5, 0)), "Mon, Sat at 09:00"),
        (Timing("once", "2027-01-04T17:30"), "Once"),
    ):
        assert timing.words() == words
    now = at("2027-01-01 10:00")
    assert moment(at("2027-01-01 17:30"), now) == "17:30"
    assert moment(at("2027-01-04 09:00"), now) == "Mon 4 Jan 09:00"
    assert moment(at("2028-01-04 09:00"), now) == "Tue 4 Jan 2028 09:00"


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "every", "minutes": 1},
        {"kind": "days", "at": "09:00"},
        {"kind": "days", "at": "9 o'clock", "days": (1,)},
        {"kind": "days", "at": "09:00", "days": (7,)},
        {"kind": "once", "at": "soon"},
        {"kind": "never"},
    ],
)
def test_times_that_make_no_sense(values):
    with pytest.raises(ValueError):
        Timing(**values)


def test_saved_and_read_again():
    one = Schedule(
        *(7, "/p", "writer", "Do it"), Timing("days", "09:00", WORK), next=5.0
    )
    save_schedules([one, replace(one, id=8, on=False, catch_up=True)])
    found, problem = load_schedules()
    assert (found[0], problem) == (one, "")
    assert (found[1].on, found[1].catch_up) == (False, True)


def test_what_cannot_be_read_never_runs():
    schedules_file().parent.mkdir(parents=True, exist_ok=True)
    schedules_file().write_text('{"schedules": [{"id": 1}]}')
    found, problem = load_schedules()
    assert found == [] and "none of them runs" in problem
    aside = schedules_file().with_name("schedules-unreadable.json")
    assert aside.exists() and not schedules_file().exists()
    # A file without a plain yes starts nothing either.
    one = Schedule(1, "/p", "a", "x", Timing("every", minutes=5))
    save_schedules([one])
    data = json.loads(schedules_file().read_text())
    data["schedules"][0]["on"] = "yes"
    schedules_file().write_text(json.dumps(data))
    assert load_schedules()[0][0].on is False


class Clock:
    now = at("2027-01-01 08:00")

    def __call__(self):
        return self.now


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def desk(app):
    """A desk with an agent named writer, whose requests are noted."""
    host = SimpleNamespace(mail={}, scheduled_names=lambda: ["writer"])
    desk = ScheduleDesk(host, Clock())
    desk.sent, desk.said = [], []
    desk.told.connect(desk.said.append)

    def send(one):
        number = len(host.mail) + 1
        desk.sent.append(datetime.fromtimestamp(desk.clock()).strftime("%H:%M"))
        host.mail[number] = Message(
            *("", one.agent, one.text, TIMED, one.id),
            at=desk.clock(),
            id=number,
        )

    desk.due.connect(send)
    desk.open("/p")
    yield desk
    desk.stop()


def add(desk, timing, **values):
    one = Schedule(desk.new_id(), "/p", "writer", "Do it", timing, **values)
    desk.put(one)
    return one


def pass_time(desk, until, state="read"):
    """Look each half minute. Requests end in this state at once."""
    while desk.clock.now < at(f"2027-01-01 {until}"):
        desk.clock.now += 30
        desk.look()
        for number, m in desk.host.mail.items():
            if m.open and state:
                done = replace(m, state=state, why="No network")
                desk.host.mail[number] = done
                desk.heard(done)


def test_it_goes_out_at_its_times(desk):
    add(desk, Timing("every", minutes=20))
    add(desk, Timing("once", "2027-01-01T08:30"))
    pass_time(desk, "09:10")
    assert desk.sent == ["08:20", "08:30", "08:40", "09:00"]
    every, once = desk.all
    assert every.on and not once.on and once.next is None


def test_only_one_request_waits_at_a_time(desk):
    one = add(desk, Timing("every", minutes=20))
    pass_time(desk, "09:10", state="")
    assert desk.sent == ["08:20"]
    assert one.note == "Skipped 09:00"
    assert one.why == "writer is not done with the request before."
    desk.send_now(one.id)
    assert desk.sent == ["08:20"]
    desk.host.mail[1] = replace(desk.host.mail[1], state="read")
    pass_time(desk, "09:20")
    assert desk.sent == ["08:20", "09:20"] and one.note == ""


@pytest.mark.parametrize("catch_up", [False, True])
def test_missed_while_it_was_closed(desk, catch_up):
    one = add(desk, Timing("every", minutes=20), catch_up=catch_up)
    desk.clock.now = at("2027-01-01 11:30")
    again = ScheduleDesk(desk.host, desk.clock)
    again.due.connect(lambda s: desk.sent.append(s.id))
    again.open("/p")
    again.look()
    again.look()
    found = again.get(one.id)
    # However many were missed, it goes out once or not at all.
    assert desk.sent == ([one.id] if catch_up else [])
    assert found.note == ("" if catch_up else "Missed 08:20")
    assert found.on and found.next == at("2027-01-01 11:40")
    again.stop()


def test_a_little_late_is_on_time(desk):
    add(desk, Timing("once", "2027-01-01T08:30"))
    desk.clock.now = at("2027-01-01 08:30") + GRACE
    desk.look()
    assert desk.sent == ["08:32"]


def test_paused_after_failing_again_and_again(desk):
    one = add(desk, Timing("every", minutes=20))
    pass_time(desk, "10:10", state="failed")
    assert desk.sent == ["08:20", "08:40", "09:00"]
    assert not one.on and "No network" in one.why
    assert desk.said == [
        "The schedule for writer is paused, as it failed 3 times in a row."
    ]
    desk.switch(one.id, True)
    pass_time(desk, "10:40")
    assert desk.sent[3:] == ["10:30"] and one.on


def test_another_project_sends_nothing(desk):
    one = add(desk, Timing("every", minutes=20))
    desk.open("/other")
    pass_time(desk, "09:10")
    assert desk.sent == [] and desk.here() == []
    desk.open("/p")
    desk.look()
    assert desk.sent == [] and one.note.startswith("Missed")


def test_agents_get_another_name_or_go(desk):
    one = add(desk, Timing("every", minutes=20))
    desk.rename("writer", "editor")
    assert one.agent == "editor"
    pass_time(desk, "08:30")
    assert desk.sent == []
    assert one.why == "There is no agent named editor any more."
    desk.forget("editor")
    assert not one.on and "was removed" in one.why
    assert load_schedules()[0][0].on is False
    desk.remove(one.id)
    assert load_schedules()[0] == []


def test_a_new_day_is_shown(desk):
    add(desk, Timing("once", "2027-01-03T08:30"))
    desk.look()
    shown = []
    desk.changed.connect(lambda: shown.append(desk.clock.now))
    for hour in ("2027-01-01 20:00", "2027-01-02 00:00", "2027-01-02 09:00"):
        desk.clock.now = at(hour)
        desk.look()
    assert shown == [at("2027-01-02 00:00")]


def test_pause_and_go_on(desk):
    one = add(desk, Timing("every", minutes=20))
    desk.switch(one.id, False)
    pass_time(desk, "09:05")
    assert desk.sent == []
    desk.switch(one.id, True)
    pass_time(desk, "09:30")
    assert desk.sent == ["09:25"] and one.note == ""


def test_what_cannot_be_saved_is_told(desk, monkeypatch):
    one = add(desk, Timing("every", minutes=20))

    def fail(_schedules):
        raise OSError("disk full")

    monkeypatch.setattr("bear_harness.schedule_desk.save_schedules", fail)
    with pytest.raises(OSError):
        add(desk, Timing("every", minutes=5))
    assert desk.all == [one]
    desk.switch(one.id, False)
    assert desk.said == ["The schedules could not be saved: disk full"]
