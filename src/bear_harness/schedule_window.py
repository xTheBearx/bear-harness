"""The window for a new schedule, or to change one."""

from __future__ import annotations

from PySide6.QtCore import QDate, QDateTime, QEvent, QObject, Qt, QTime, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QDateTimeEdit,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QWidget,
)

from .frames import Framed
from .schedule_store import Schedule
from .schedule_times import (
    DAYS,
    EVERY,
    LEAST,
    MOST,
    ON_DAYS,
    ONCE,
    Timing,
    moment,
)
from .theme import (
    Combo,
    Options,
    S,
    allow,
    button,
    label,
    refresh_state,
    row,
    wrapped,
)
from .turn_ends import LONGEST

KINDS = {ONCE: "Once", ON_DAYS: "On days", EVERY: "At intervals"}
LIMITS = (
    "It goes out only while Bear Harness is open with this project. If the "
    "agent is at work, it waits. While the request before is not done, a time "
    "is skipped. Edits and commands need the same approval as always."
)


class Marks(QObject):
    """Chooses the part of a day or a time that gets the keyboard, so that
    typing replaces it."""

    def eventFilter(self, field, event) -> bool:
        if event.type() in (
            QEvent.Type.FocusIn,
            QEvent.Type.MouseButtonRelease,
        ):
            edit = field.parent() if isinstance(field, QLineEdit) else field
            QTimer.singleShot(0, edit, lambda: self._mark(edit))
        return False

    @staticmethod
    def _mark(edit: QDateTimeEdit) -> None:
        if edit.hasFocus():
            edit.setSelectedSection(edit.currentSection())


class When(QWidget):
    """A moment, days with a time, or a distance in minutes."""

    def __init__(self, changed) -> None:
        super().__init__()
        self.kind = Options(list(KINDS.values()), name="When")
        soon = QDateTime.currentDateTime().addSecs(3600)
        hour = QTime(soon.time().hour(), 0)
        self.date = QDateEdit(soon.date(), displayFormat="ddd d MMM yyyy")
        self.date.setAccessibleName("Day")
        self.date.setMinimumDate(QDate.currentDate())
        self.at, self.daily = self._clock(hour), self._clock(QTime(9, 0))
        self.ticks = [QCheckBox(day) for day in DAYS]
        self.step = QSpinBox(minimum=LEAST, maximum=MOST, value=60)
        self.step.setAccessibleName("Minutes between two requests")
        self.step.setSuffix(" minutes")
        self.pages = QStackedWidget()
        for parts in (
            (self.date, self.at),
            (self.daily, *self.ticks),
            (label("Every"), self.step),
        ):
            page = QWidget()
            page.setLayout(row(*parts, None))
            self.pages.addWidget(page)
        self._lay_out()
        self._tell(changed)

    def _tell(self, changed) -> None:
        self.kind.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.kind.currentIndexChanged.connect(lambda _index: changed())
        self.marks = Marks(self)
        for field in (self.date, self.at, self.daily):
            field.installEventFilter(self.marks)
            field.lineEdit().installEventFilter(self.marks)
            field.dateTimeChanged.connect(lambda _at: changed())
        self.step.valueChanged.connect(lambda _count: changed())
        for tick in self.ticks:
            tick.setChecked(True)
            tick.toggled.connect(lambda _on: changed())

    @staticmethod
    def _clock(at: QTime) -> QTimeEdit:
        field = QTimeEdit(at, displayFormat="HH:mm")
        field.setAccessibleName("Time")
        return field

    def _lay_out(self) -> None:
        line: QHBoxLayout = row(self.kind, self.pages)
        line.setStretch(1, 1)
        self.setLayout(line)

    def show_timing(self, timing: Timing) -> None:
        self.kind.setCurrentIndex(list(KINDS).index(timing.kind))
        if timing.kind == ONCE:
            at = QDateTime.fromString(timing.at, "yyyy-MM-ddTHH:mm")
            self.date.setMinimumDate(min(at.date(), QDate.currentDate()))
            self.date.setDate(at.date())
            self.at.setTime(at.time())
        elif timing.kind == ON_DAYS:
            self.daily.setTime(QTime.fromString(timing.at, "HH:mm"))
            for day, tick in enumerate(self.ticks):
                tick.setChecked(day in timing.days)
        else:
            self.step.setValue(timing.minutes)

    def timing(self) -> Timing:
        """Raises ValueError."""
        kind = list(KINDS)[self.kind.currentIndex()]
        if kind == EVERY:
            return Timing(kind, minutes=self.step.value())
        if kind == ON_DAYS:
            days = [n for n, tick in enumerate(self.ticks) if tick.isChecked()]
            at = self.daily.time().toString("HH:mm")
            return Timing(kind, at, tuple(days))
        day = self.date.date().toString("yyyy-MM-dd")
        return Timing(kind, f"{day}T{self.at.time().toString('HH:mm')}")


class ScheduleWindow(Framed):
    """``host`` is the main window. It saves the schedule."""

    def __init__(self, host, one: Schedule, new: bool) -> None:
        super().__init__(host, "New schedule" if new else "Change schedule")
        self.host, self.one = host, one
        self.agent = Combo()
        self.agent.setAccessibleName("Agent")
        self.agent.addItems(host.scheduled_names())
        self.agent.setCurrentText(one.agent)
        self.text = QPlainTextEdit(
            objectName="detail", placeholderText="What should it do?"
        )
        self.text.setAccessibleName("Request")
        self.text.setTabChangesFocus(True)
        self.text.setPlainText(one.text)
        self.when = When(self._check)
        self.late = QCheckBox("If Bear Harness was closed then, send it late")
        self.late.setToolTip(
            "Once, when this project is open again, even if it missed "
            "several times"
        )
        self.late.setChecked(one.catch_up)
        self.next, self.about = wrapped(dim=False), wrapped()
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        words = "Add schedule" if new else "Save"
        words = words if new or one.on else "Save and start"
        self.save = button(words, self._save, primary=True)
        self._lay_out()
        if not new:
            self.when.show_timing(one.timing)
        self._check()

    def _lay_out(self) -> None:
        lines = self.lines()
        for name, field in (
            ("Agent", self.agent),
            ("Request", self.text),
            ("When", self.when),
            ("", self.late),
            ("", self.next),
        ):
            title = label(name)
            title.setFixedWidth(S["card-min"] // 2)
            title.setBuddy(field)
            line = row(title, field)
            line.setStretch(1, 1)
            if field is self.text:
                line.setAlignment(title, Qt.AlignmentFlag.AlignTop)
            lines.addLayout(line, int(field is self.text))
        for part in (self.about, wrapped(LIMITS), self.problem):
            lines.addWidget(part)
        self.problem.hide()
        self.add_buttons(None, self.save, button("Cancel", self.reject))
        self.resize(S["page-fit"] * 3 // 4, S["side-panel"])
        self.agent.currentIndexChanged.connect(lambda _index: self._check())
        self.text.textChanged.connect(self._check)
        self.text.setFocus()

    def _check(self) -> None:
        """Say when it goes out, what to know about it, or what is missing."""
        words, size = "", len(self._words())
        now = QDateTime.currentDateTime().toSecsSinceEpoch()
        try:
            timing = self.when.timing()
            due = timing.next_after(now)
            if due:
                words = f"{timing.words()}, next {moment(due, now)}"
            why = "" if due else "Choose a time that is still to come."
        except ValueError as e:
            why = str(e)
        self.next.setText(words or f"✕ {why}")
        refresh_state(self.next, "" if words else "fail")
        why = why or ("" if size else "Write what the agent should do.")
        if size > LONGEST:
            why = f"That is {size} characters. Use at most {LONGEST}."
        allow(self.save, not why, why)
        self.about.setText(self.host.about_sending(self.agent.currentText()))
        QTimer.singleShot(0, self, self.fit_words)

    def _words(self) -> str:
        return self.text.toPlainText().strip()

    def _save(self) -> None:
        one = self.one
        made = Schedule(
            one.id,
            one.project,
            self.agent.currentText(),
            self._words(),
            self.when.timing(),
            catch_up=self.late.isChecked(),
            sent=one.sent,
        )
        try:
            self.host.schedules.put(made)
        except OSError as e:
            self.problem.setText(f"✕ This could not be saved: {e}")
            self.problem.show()
            self.fit_words()
            return
        self.accept()
