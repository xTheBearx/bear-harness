"""When a schedule is due. Times are those of the clock on the wall, so nine
o'clock stays nine o'clock when summer time begins or ends."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = (
    *("Jan", "Feb", "Mar", "Apr", "May", "Jun"),
    *("Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
)
LEAST = 5  # minutes between two requests
MOST = 7 * 24 * 60
ONCE, ON_DAYS, EVERY = "once", "days", "every"


@dataclass(frozen=True)
class Timing:
    """``at`` is a moment for ``once`` and a time of day for ``days``."""

    kind: str
    at: str = ""
    days: tuple[int, ...] = ()  # 0 is Monday
    minutes: int = 0

    def __post_init__(self) -> None:
        """Raises ValueError, also for what a file says."""
        if self.kind == ONCE:
            datetime.fromisoformat(self.at)
        elif self.kind == ON_DAYS:
            time.fromisoformat(self.at)
            days = tuple(sorted(set(self.days)))
            if not days or not set(days) <= set(range(7)):
                raise ValueError("Choose at least one day.")
            object.__setattr__(self, "days", days)
        elif self.kind == EVERY:
            if not LEAST <= self.minutes <= MOST:
                raise ValueError(f"Use {LEAST} minutes or more.")
        else:
            raise ValueError(f"There is no timing {self.kind}.")

    def next_after(self, now: float, last: float | None = None) -> float | None:
        """The first moment after ``now``, or None if there is none. ``last``
        is when it was due before, which keeps every 10 minutes in step."""
        if self.kind == ONCE:
            due = datetime.fromisoformat(self.at).timestamp()
            return due if due > now else None
        if self.kind == EVERY:
            step, start = self.minutes * 60, now if last is None else last
            return start + (int((now - start) // step) + 1) * step
        return self._next_day(now)

    def _next_day(self, now: float) -> float:
        today = datetime.fromtimestamp(now).date()
        at = time.fromisoformat(self.at)
        moments = (
            datetime.combine(day, at).timestamp()
            for day in (today + timedelta(n) for n in range(9))
            if day.weekday() in self.days
        )
        return next(moment for moment in moments if moment > now)

    def words(self) -> str:
        """As the user reads it."""
        if self.kind == ONCE:
            return "Once"
        if self.kind == ON_DAYS:
            return f"{self._day_words()} at {self.at}"
        if self.minutes % 60:
            return f"Every {self.minutes} minutes"
        hours = self.minutes // 60
        return f"Every {hours} hours" if hours > 1 else "Every hour"

    def _day_words(self) -> str:
        if len(self.days) == 7:
            return "Every day"
        first, last = self.days[0], self.days[-1]
        if len(self.days) > 2 and last - first == len(self.days) - 1:
            return f"{DAYS[first]} to {DAYS[last]}"
        return ", ".join(DAYS[day] for day in self.days)


def moment(at: float, now: float) -> str:
    """A moment in few words: 09:00, or Sat 3 Jan 09:00 on another day."""
    then, today = datetime.fromtimestamp(at), datetime.fromtimestamp(now)
    if then.date() == today.date():
        return f"{then:%H:%M}"
    year = "" if then.year == today.year else f" {then.year}"
    day = f"{DAYS[then.weekday()]} {then.day} {MONTHS[then.month - 1]}{year}"
    return f"{day} {then:%H:%M}"
