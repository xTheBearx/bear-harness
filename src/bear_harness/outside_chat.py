"""The conversation of an outside agent.

It sends and waits like the chat on a website, so messages between agents,
roles and leads work the same. The agent edits files and runs commands with
tools of its own, and this is where they are seen and asked about.
"""

from __future__ import annotations

import asyncio

from .ask_server import AskServer
from .chat import Reply
from .chat_delivery import ONLY_ANSWER
from .outside_acp import AcpTalk
from .outside_claude import ClaudeTalk
from .outside_judge import describe, judge
from .outside_process import OutsideError
from .outside_service import OutsideSetup
from .outside_talk import COMMAND, EDIT, READ, WEB, Act, Talk
from .paste import PasteChat, PasteDriver
from .spending import spend, spending_problem
from .tools import ProjectTools

GO_ON = "Go on with what you were doing."
UNASKED = ", without asking"


def _before(act: Act, path: str, now: bytes | None) -> bytes | None:
    """One that does not ask can be done before it is looked at here."""
    for diff in act.diffs:
        if diff.path == path and now == diff.new.encode():
            return None if diff.old is None else diff.old.encode()
    return now


class OutsideDriver(PasteDriver):
    """Stands for the page that such an agent does not have."""

    owner = None  # the AgentProfile
    talk: Talk | None = None

    async def new_tab(self) -> None:
        """The user wants a new conversation."""
        await self.close()
        self.owner.outside.begin_again()

    async def close(self) -> None:
        if self.talk:
            await self.talk.close()
        self.talk = None


class OutsideChat(PasteChat):
    own_tools = True

    def __init__(self, site, driver: OutsideDriver, ui) -> None:
        super().__init__(site, driver, ui)
        self.files: ProjectTools | None = None  # of the folder it works in
        self._work: asyncio.Task | None = None  # the message it works on
        self._parts: list[str] = []  # what it said for it
        self._acts: dict[str, Act] = {}
        self._before: dict[str, bytes | None] = {}  # files before an edit
        self._turn = asyncio.Lock()  # one request for an approval at a time
        self._asking: set[asyncio.Task] = set()

    @property
    def setup(self) -> OutsideSetup:
        return self.driver.owner.outside

    @property
    def talk(self) -> Talk:
        if not self.driver.talk:
            if self.setup.kind == "claude":
                server: AskServer = self.ui.backend.asks
                self.driver.talk = ClaudeTalk(self, server)
            else:
                self.driver.talk = AcpTalk(self)
        return self.driver.talk

    async def sketch(self) -> str:
        return "An outside agent has no page."

    # --- messages -------------------------------------------------------------

    async def get_ready(self, files: ProjectTools) -> None:
        """Start it in this folder. It goes on with its conversation if it
        still knows it there."""
        self.files = files
        try:
            if not self.setup.plan and (problem := spending_problem()):
                raise OutsideError(problem)
        except OSError as e:
            raise OutsideError(f"The cost could not be saved: {e}") from e
        self.talk.to = self
        knows = await self.talk.open(files.root)
        if self.introduced and not knows:
            self.ui.activity("It starts a new conversation in this folder", "")
        elif knows and not self.introduced:
            self.ui.activity("It goes on with its own earlier chat", "")
        self.introduced = knows
        self.ui.backend.session_kept.emit(self.driver)

    async def send(self, text: str) -> None:
        """Returns once the message has arrived. Raises LostChat if it has to
        be told everything again."""
        arrived = asyncio.get_running_loop().create_future()

        def sent() -> None:
            if not arrived.done():
                arrived.set_result(None)

        self._parts, self._acts = [], {}
        self.note(f"message of {len(text)} characters", text)
        self._work = asyncio.create_task(self.talk.say(text, sent))
        try:
            await asyncio.wait(
                {arrived, self._work}, return_when=asyncio.FIRST_COMPLETED
            )
        except asyncio.CancelledError:
            await self._stop()
            raise
        if not arrived.done():
            work, self._work = self._work, None
            self.introduced = False
            work.result()  # raises why it did not arrive

    async def wait_reply(self) -> Reply:
        if not self._work:
            await self.get_ready(self.files)
            await self.send(GO_ON)
        try:
            await asyncio.shield(self._work)
        except asyncio.CancelledError:
            await self._stop()
            raise
        finally:
            self._work = None
            self._drop_asks()
            self.ui.hint("")
            self.ui.backend.session_kept.emit(self.driver)
        text = "\n\n".join(self._parts)
        self.note(f"answer of {len(text)} characters", text)
        return Reply(text, [])

    async def _stop(self) -> None:
        """Stop the program first, as it goes on by itself otherwise."""
        self._drop_asks()
        await self.talk.stop()
        if self._work:
            await asyncio.wait({self._work}, timeout=3)
            self._work.cancel()

    def _drop_asks(self) -> None:
        """Nobody waits for these decisions any more."""
        for task in list(self._asking):
            task.cancel()

    async def later(self) -> None:
        """Nothing comes without being asked for."""

    def accept_current(self) -> None:
        pass

    def take(self, text: str) -> None:
        pass

    # --- what it says and does ------------------------------------------------

    def words(self, text: str) -> None:
        """What it says between two steps shows at once. Its last words, and
        calls of the tools it has here, are the reply."""
        if self._parts and "@@tool" not in self._parts[-1]:
            self.ui.say(self._parts.pop())
        self._parts.append(text)

    def waits(self, text: str) -> None:
        self.ui.hint(text)

    def summarized(self) -> None:
        self.summaries += 1
        self.ui.activity("It summarized its conversation", "")

    def began(self, act: Act) -> None:
        known = self._acts.setdefault(act.id, act)
        if act.kind == EDIT:
            self._look(act)
        if known is act and act.kind == COMMAND:
            self.ui.hint(f"{describe(act, self.files)}…")

    def _paths(self, act: Act) -> list[str]:
        return list(dict.fromkeys(act.paths + [d.path for d in act.diffs]))

    def _look(self, act: Act) -> None:
        """Keep what is in the files before the edit."""
        for path in self._paths(act):
            try:
                full = (self.files.root / path).resolve()
                now = full.read_bytes() if full.exists() else None
            except (OSError, ValueError):
                continue  # the edit is listed without what it changed
            self._before.setdefault(path, _before(act, path, now))

    def ended(self, number: str, ok: bool, result: str) -> None:
        act = self._acts.pop(number, None)
        if not act:
            return
        for path in self._paths(act) if act.kind == EDIT else []:
            if path in self._before:
                before = self._before.pop(path)
                self.files.noticed(path, before)
        text = describe(act, self.files)
        if not act.asked and judge(act, self.files):
            text += UNASKED
        self.ui.activity(text, result, ok)

    async def wants(self, act: Act) -> str | None:
        """Ask the user, or the lead that may decide."""
        known = self._acts.setdefault(act.id, act)
        known.asked = True
        if self.only_answer and act.kind not in (READ, WEB):
            return ONLY_ANSWER
        ask = judge(act, self.files)
        if not ask:
            return None
        task = asyncio.current_task()
        self._asking.add(task)
        try:
            async with self._turn:
                refusal = await self.ui.approve(ask)
        finally:
            self._asking.discard(task)
        if refusal is None and act.kind == EDIT:
            for path in self._paths(act):
                self._before.pop(path, None)
            self._look(act)
        return refusal

    def costs(self, total: float) -> None:
        """Count what is new. Under a plan the figures are no bill."""
        setup = self.setup
        new, setup.paid = max(total - setup.paid, 0.0), total
        if setup.plan or not new:
            return
        try:
            spend(self.driver.owner.name, new, sure=False)
        except OSError as e:
            self.ui.activity("Count the cost", str(e), ok=False)
        self.ui.spent()
