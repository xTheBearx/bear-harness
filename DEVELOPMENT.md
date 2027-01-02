# Developing Bear Harness

## Set up a checkout

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
Run the following commands from the repository root.

```sh
uv sync --locked
uv run --locked bear-harness
```

The checkout selects Python 3.12 through [.python-version](.python-version).
The package supports Python 3.11 and later. uv creates `.venv`, installs the
project in editable mode, and includes the `dev` group by default. The group
contains pytest, pytest-asyncio, pytest-xdist and Ruff. The
[regular launch command](README.md#install-and-start) skips these tools.

## Source quality

Follow the [Bear source rules][standard] and [collaboration guide][coding].
Keep first-party code and tests at **zero required, recommended and advisory
findings**. Use the shared limits without exclusions or saved exceptions.
Ruff covers Python style. The shared checker also measures comments, literal
text and JavaScript, checks local imports and detects duplicated blocks.

Place a trusted Bear Design checkout next to this one. From the Harness root
run the following command. Revision `e16ef15` of Bear Design reproduces the
initial limits.

```sh
uv run --locked \
  --with-requirements ../bear-design/tools/requirements-parsers.txt \
  python ../bear-design/tools/check_standard.py . --parsers --fail-on advisory
```

Check that the report includes Python and JavaScript under structural metrics.
The extra packages stay in a temporary environment. The strict flag makes any
finding fail the command. See the [checking guide][checks] for details.

Use 80 columns and aim for at most 500 lines per file, 300 per class and 30
per function. Keep functions to four parameters, three nested blocks and a
complexity of ten or less. If a change approaches a limit, look for a separate
decision or operation with its own tests. Keep the public entry points stable.

[standard]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CODE_QUALITY.md
[coding]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CODING.md
[checks]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CHECKS.md

### Where to make changes

- [MainWindow](src/bear_harness/window.py) owns the widgets and focus order.
  Its `window_layout`, `window_tabs`, `window_sites`, `window_agents`,
  `window_chats`, `window_mail`, `window_leads`, `window_settings`,
  `window_team`, `window_memory`, `window_help` and `window_turn` modules handle signal wiring, navigation,
  chat selection, agents, the state of every chat, messages between agents,
  leads, the settings of an agent, work of several agents, agents that forgot their chat and in-flight
  requests, and the Help menu. [Command search](src/bear_harness/command_search.py)
  reads the menus each time it opens, so a new command needs no more than its
  menu and a reason for when it is grey.
  The [browser pane](src/bear_harness/browser_pane.py) arranges page controls.
  Keep covered panes rendering while skipping them during keyboard navigation.
- Every browser tab has an [agent](src/bear_harness/team.py), and those with a
  name are saved. The [Agents view](src/bear_harness/agents_view.py) lists
  them. A [page window](src/bear_harness/page_window.py) borrows the page from
  its tab and gives it back, so a page is never loaded twice. The
  [setup window](src/bear_harness/agent_setup.py) is one with steps beside it.
  It trusts a page once the message box is there. A part that is missing
  later raises `PartMissing`, and `window_pick.py` lets the user pick it and
  goes on. Raise that only where nothing was sent, or for the reply.
  Change who presses send only through `set_submit` in `window_agents.py`. It
  also reaches chats at work and keeps late news of a page from undoing it.
- An API agent stands on the same footing as a website agent. Its
  [ApiSite](src/bear_harness/api_service.py) takes the place of a `Site`, and
  its [chat](src/bear_harness/api_chat.py) sends and waits like `Chat`, so the
  agent loop, tools and approvals do not know the difference.
  [One file](src/bear_harness/api_formats.py) knows how each provider writes,
  and [another](src/bear_harness/api_client.py) the connection. Send Anthropic's
  content blocks back unchanged, also hidden ones, or it refuses the next
  request. Get keys only through [api_keys](src/bear_harness/api_keys.py), and
  never put one in a note, a file or an error. Update
  [the prices](src/bear_harness/api_prices.py) from the provider's list and
  change the date in the README with them.
- Messages between agents belong to the background thread.
  [The book](src/bear_harness/mail_book.py) knows who is there and saves every
  change in [the store](src/bear_harness/mail_store.py) before anything else
  happens. [The post](src/bear_harness/post.py) decides what is due, hands it
  over as a turn and ends it. What an agent writes waits for the end of its
  own turn, see [after_turn](src/bear_harness/after_turn.py), as it may be
  about work that is not saved yet. Notes about another lead, see
  [moves](src/bear_harness/moves.py), start no turn. They go along with the
  next request or tool result. Move an agent only through `put_under` in
  `window_leads.py`, which asks first if it is at work. The window only starts that turn, in
  `window_mail.py`, when the user does not need the files. What agents read of
  each other goes through [quoted](src/bear_harness/quoted.py), which marks
  every line that is not from the user, and it
  must never attach a file or count as an approval. A message that may have
  arrived is never sent again without the user.
  [Letters](src/bear_harness/letters.py) has who may write what and who gets
  the answer. Ask `source` and `asker` for that, as a hand-over passes the
  question on to another agent. Only the window makes messages of the kinds in
  `BY_USER`, because agents read those as the user's own words.
- A [schedule](src/bear_harness/schedule_desk.py) only writes a message of the
  kind `timed` to an agent, with its own number in `about`. What came of it is
  the state of that message, so nothing about a turn is kept twice. It must
  never count as the user being there. All times are in
  [one module](src/bear_harness/schedule_times.py) that takes the moment as an
  argument, so tests need no waiting.
- Who is in a room is not saved. A room is a lead with the agents under
  it, worked out from the hierarchy, and
  [the view](src/bear_harness/rooms_view.py) picks the messages between them.
  What the user set for it is in [the room desk](src/bear_harness/room_desk.py),
  which also tells a lead of an agent without work. Agents read the pinned
  note as the user's own words, so no tool may change it.
  Their tasks are in [the task desk](src/bear_harness/task_desk.py), and
  [the files they claim](src/bear_harness/task_files.py) only ever warn. Whatever
  ends the work of an agent has to call its `let_go`, or a task stays taken
  for ever. The window side of all this is in `window_team.py`.
- What an agent is told of itself and the others goes out once, when it
  changes, and again when [the brief](src/bear_harness/agent_brief.py) says so.
  Pass its `again` on to each note that still counts. An outside program that
  reports a summary of its conversation calls `summarized` of its chat.
- An agent with a copy has other
  [project tools](src/bear_harness/agent_copy.py), with the copy as their
  root, and nothing else in the agent knows of it.
  [The copy](src/bear_harness/project_copy.py) keeps
  [snapshots](src/bear_harness/copy_snapshots.py) in a Git store of its own,
  byte for byte, so nothing is ever written to the repository of the user. The
  base is what copy and project had in common last. Both directions use
  [the same merge](src/bear_harness/copy_merge.py), and move the base along.
  Only `bring` writes to the project, only the window calls it, and it takes
  the versions that were shown, or none. If a copy cannot be made, the request
  fails: never let the agent fall back to the project. Copies are
  [made](src/bear_harness/copy_making.py) and removed under another name, so
  a crash leaves nothing that looks whole.
  [The desk](src/bear_harness/copy_desk.py) is the way in from both threads.
- [An outside agent](src/bear_harness/outside_chat.py) is a chat like the one
  of a website, so messages, leads and hand-overs know nothing of it. Its
  files and commands are its own (`own_tools`), and it gets only the tools of
  Bear Harness that it lacks. [Claude Code](src/bear_harness/outside_claude.py)
  is the user's own unchanged program in its mode for scripts, one run for
  each message, because that is the way its terms leave open for a plan. What
  it wants to do comes to [the ask server](src/bear_harness/ask_server.py),
  which listens on loopback with a secret for each run. Rules that ask win
  over every rule that allows, which is why all its tools are in `ASKS`. Add
  new tools there. [All others](src/bear_harness/outside_acp.py) speak the
  Agent Client Protocol, version 1. Answer only `allow_once` or
  `reject_once`, never one that counts for good.
  [The judge](src/bear_harness/outside_judge.py) turns what they ask for into
  the same kinds of `Ask`, with `user` for all that it cannot read. Never read
  or ask for their sign-in, and say in `CONTROL` what cannot be stopped.
- Give every window that the program draws
  [the one frame](src/bear_harness/frames.py) of Bear Design: `Framed` for a
  window of your own, `Notice` for a question, `Prompt` to ask for one thing
  and `FileList` for files. Do not use Qt's own dialogs elsewhere; a test
  looks for that. A window asks for its size once, and never for less than its
  words need: Windows corrects that and complains in the console. Every window
  test checks it. Grey a control with `allow`, or a menu command with `can` in
  [the command state](src/bear_harness/command_state.py), and say why.
- [The help tab](src/bear_harness/help_view.py) shows `docs/HELP.md`, which is
  built into the wheel. Each `##` is a topic. Change *All keys* there with any
  key you add or change, or a test fails.
- [The diagnostics](src/bear_harness/diagnostics.py) hear only the kind of
  each note in the debug log. Keep it so, and never pass them a name, an
  address or the words of an error. [Updates](src/bear_harness/updates.py) are
  looked for on GitHub, and only when the user asks. There is no setup or
  package yet, so nothing is installed. With the first release that has one,
  add that, checked against its `SHA256SUMS`.
- Show work in the button that started it with
  [a work button](src/bear_harness/work_button.py). It turns ◐, says how the
  work ended for two seconds and keeps its width. Name groups in a dialog with
  `group_heading`, and use `fit_words` for the height of a window.
- Who decides a request is worked out in
  [hierarchy](src/bear_harness/hierarchy.py), which knows nothing of windows
  or chats, from the kind that [approvals](src/bear_harness/approvals.py) gives
  it. Anything that is not clearly one of the other kinds is `user`, which no
  lead can get. Keep it that way when you add a tool: give its `Ask` a kind
  only if a lead may decide it. [The desk](src/bear_harness/lead_desk.py) takes
  each request to its lead with a new code, and looks up the rights again when
  the decision comes. Only the user changes rights, in `window_leads.py`, and
  no tool may. `tests/test_leads.py` has what must never work.
- Tests use [a stand-in](tests/fake_api.py) for all providers and a key store
  in memory. No test may ask a real provider or touch real keys.
  [Another stand-in](tests/fake_agents.py) plays the outside agents as a
  program of its own, as Claude Code or with the Agent Client Protocol. It
  behaves like the real ones did in January 2027: Codex ends its turn when
  something is declined, and Claude Code goes on.
- [EditorPane](src/bear_harness/editor.py) connects project recovery, tabs,
  search and file operations. [Opening files](src/bear_harness/editor_open.py)
  checks each pending read against the active disk snapshot.
  [Saving files](src/bear_harness/editor_save.py) handles the write queue
  and confirmation of external edits. Keep Qt document access on the UI
  thread. Use [editor views](src/bear_harness/editor_views.py) for text,
  selection and diff behavior.
- [Git actions](src/bear_harness/git_actions.py) determine availability from
  the selection and current operation. [Git jobs](src/bear_harness/git_jobs.py)
  coordinate background work. [Repository](src/bear_harness/git_api.py)
  shares history, worktree and reference operations with the MCP server.
  Keep [marker parsing](src/bear_harness/git_markers.py) independent of the
  [conflict editor](src/bear_harness/git_conflicts.py) and check stage snapshots
  before applying a resolution.
- [Backend](src/bear_harness/backend.py) keeps one
  [runner](src/bear_harness/runner.py) for each browser tab. A runner has its
  own chat, agent, turn and approvals, and turns run at the same time. It is
  the `ui` object of its chat and tools, so every signal ends with the driver
  of the chat it is about. Let only the chat in front change the view.
  Agents share [what they wrote](src/bear_harness/seen_files.py) and the
  [pause for each website](src/bear_harness/pace.py).
- [Chat](src/bear_harness/chat.py) owns polling and continuation state.
  [The browser driver](src/bear_harness/driver.py) assembles the editor,
  selector, answer and input helpers with `page.js` in one guarded scope.
  Preserve the initialization order and per-frame state. Include every script
  when testing a wheel.
- [The agent](src/bear_harness/agent.py) coordinates
  [attachment and message limits](src/bear_harness/agent_request.py) and
  [tool execution](src/bear_harness/agent_tools.py). [Project tools][tools]
  use the [argument rules](src/bear_harness/tool_catalog.py),
  [edit matching](src/bear_harness/edits.py) and
  [file search](src/bear_harness/tool_search.py).
- [HDL support](src/bear_harness/hdl.py) groups sources using the
  [index](src/bear_harness/hdl_index.py) and invokes
  [hcomp](src/bear_harness/hdl_compiler.py). Keep [transcript parsing][parse]
  separate from [simulation verdicts](src/bear_harness/hdl_verdict.py).
  Check failures and unreached assertions before reporting success.
- [Window tests](tests/window) group complete scenarios by behavior. They
  use a local chat site and a temporary HDL project. The root test fixtures
  also serve other suites. Run `uv run --locked pytest tests/window -q`
  to exercise the browser, tabs and editing workflows together.

[tools]: src/bear_harness/tools.py
[parse]: src/bear_harness/hdl_transcript.py

## Run local checks

```sh
uv lock --check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q -rs
```

The Qt tests use an offscreen window and scripted chat pages on the local
machine. They require no model account. The `-rs` flag prints the reason for
each skipped test. On a machine with enough memory for multiple Qt browsers,
add `-n 3` to run three test workers.

### Git client and MCP server

Keep a recent Git on `PATH`. The desktop and MCP server share
[Repository](src/bear_harness/git_api.py). The desktop runs Git in background jobs.
The [stdio server](src/bear_harness/git_mcp.py) binds one project root per process.
Use a disposable repository to exercise writes. The following commands run the
Git tests and show the server's launch options.

```sh
uv run --locked pytest -q -rs -k git
uv run --locked bear-harness-mcp --help
```

The tests create temporary working trees and a bare local remote. They exercise
actual Git and Qt, a local MCP subprocess and an in-memory MCP client. Network
destination checks use a simulated transport. No GitHub account is needed.
Repeat the Qt checks with `QT_SCALE_FACTOR=2` to check high-DPI layouts. See
[Git tools for MCP clients](docs/GIT_MCP.md) for tool names and access modes.

### Optional integration tests

Set these variables in the terminal where you run the tests. Each set of
tests can run independently.

| Coverage | What to set |
| --- | --- |
| A separate browser window | Set `BEAR_HARNESS_BROWSER` to the absolute path of an installed Edge, Chrome or Chromium executable. |
| VHDL and Verilog simulations | Set `HCOMP` to the absolute path of the `hcomp` executable from [hdl-compile](https://github.com/xTheBearx/hdl-compile). |
| Local Gradio and Streamlit chats | Set `BEAR_HARNESS_FRAMEWORKS=1` and include the `integration` group in the run command. |

The `integration` group installs Gradio, Streamlit and HTTPX proxy support.
It is optional because the two chat fixtures bring in large dependencies.
Both fixtures read a temporary test project and check the reply on loopback.
To include them in the suite, use the command for your terminal.

**PowerShell**

```powershell
$env:BEAR_HARNESS_FRAMEWORKS = "1"
uv run --locked --group integration pytest -q -rs
```

**Bash or zsh**

```sh
BEAR_HARNESS_FRAMEWORKS=1 uv run --locked --group integration pytest -q -rs
```

Keep third-party executables out of the repository. Features that use external
tools should find them on `PATH` or use a path specified by the user.

## Change dependencies

[pyproject.toml](pyproject.toml) declares the supported versions and groups.
[uv.lock](uv.lock) records the resolved packages for all groups. The `--locked`
flag makes a stale lockfile an error. After changing a requirement, run `uv lock`
and review the diff. To update one package within its allowed range, run
`uv lock --upgrade-package pyside6`, for example. Reserve `uv lock --upgrade`
for a deliberate refresh of all dependencies.

Run `uv sync --locked` and the local checks after updating. Commit the lockfile
alongside its corresponding dependency changes. Keep `.venv` out of Git.

## Build the packages

```sh
uv lock --check
uv build
```

Hatchling builds the source archive and wheel in `dist/`. The wheel includes
the fonts, licenses, icons, stylesheet, design tokens, browser script and the
help text.

## Installing without uv

With Python 3.11 or later in an activated virtual environment, run the
following commands from a checkout.

```sh
python -m pip install .
bear-harness
```

pip resolves the package requirements in `pyproject.toml` independently of
`uv.lock`. Use the uv commands above to reproduce the tested environment.
