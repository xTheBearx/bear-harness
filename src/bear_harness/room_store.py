"""What the user set for the room of a lead, in the database of messages."""

from __future__ import annotations

from dataclasses import astuple, dataclass

_TABLE = """
CREATE TABLE IF NOT EXISTS room (
    project TEXT, lead TEXT, note TEXT, tells INTEGER,
    PRIMARY KEY (project, lead));
"""


@dataclass(frozen=True)
class Room:
    lead: str
    note: str = ""  # of the user, for everyone in the room
    tells: bool = True  # the lead, when an agent has nothing left to do


class RoomStore:
    """Raises sqlite3.Error if something cannot be saved."""

    def __init__(self, data) -> None:
        self._data = data
        with data:
            data.executescript(_TABLE)

    def save(self, project: str, room: Room) -> None:
        with self._data:
            self._data.execute(
                "INSERT OR REPLACE INTO room (project, lead, note, tells) "
                "VALUES (?, ?, ?, ?)",
                (project, *astuple(room)),
            )

    def rooms(self, project: str) -> list[Room]:
        found = self._data.execute(
            "SELECT lead, note, tells FROM room WHERE project = ?", (project,)
        )
        return [Room(lead, note, bool(tells)) for lead, note, tells in found]

    def rename(self, old: str, new: str) -> None:
        """A lead has a new name, in all projects."""
        with self._data:
            self._data.execute(
                "UPDATE OR REPLACE room SET lead = ? WHERE lead = ?",
                (new, old),
            )

    def forget(self, lead: str) -> None:
        with self._data:
            self._data.execute("DELETE FROM room WHERE lead = ?", (lead,))
