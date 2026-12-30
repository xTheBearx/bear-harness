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
The regression baseline is **zero required findings** on first-party code
and tests. Use the unchanged shared limits with no saved exceptions.
Ruff targets 80 columns. The Bear checker also measures physical line width
in strings, comments and JavaScript, and checks function and class sizes,
parameter counts, nesting, complexity, duplication and local import cycles.

Place a trusted Bear Design checkout next to this one. Use revision
`e16ef15` to reproduce the initial check. Run from the Harness root.

```sh
uv run --locked \
  --with-requirements ../bear-design/tools/requirements-parsers.txt \
  python ../bear-design/tools/check_standard.py . --parsers
```

This command uses the project's Python version with the additional parser
packages in a temporary environment. It leaves the application dependencies
unchanged. The report should list Python and JavaScript under structural
metrics. Investigate nonzero exit codes and review recommendations when
changing the affected code. See the [checking guide][checks] for details.

[standard]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CODE_QUALITY.md
[coding]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CODING.md
[checks]: https://github.com/xTheBearx/bear-design/blob/e16ef15/CHECKS.md

### Where to make changes

- [Git actions](src/bear_harness/git_actions.py) computes command availability
  for a selection, operation and editor state. Keep these rules independent
  of Qt. [The tree](src/bear_harness/git_tree.py) groups rows by status and
  [the preview](src/bear_harness/git_preview.py) handles patches. The pane
  connects them to the shared repository operations.
- [The chat loop](src/bear_harness/chat.py) tracks a reply across polls,
  continuations and retries. [The browser script](src/bear_harness/page.js)
  initializes once per frame. Keep its helpers private and exercise the real
  driver when changing the script.
- [The agent](src/bear_harness/agent.py) resolves requested files before
  applying the message budget. [Project tools](src/bear_harness/tools.py)
  validate arguments and preserve file indentation during edits.
- [HDL support](src/bear_harness/hdl.py) groups source dependencies, checks
  simulation failures before completion and reports any checks that did
  not run. Use both the scripted fixture and a real compiler when available.

### Reviewing size warnings

The checker counts physical lines. Wrapping a Qt call or a test fixture at
80 columns can push a function past the preferred 30 lines. Keep a sequence
of related arguments or assertions together when splitting it would hide
the order of events. Extract independent decisions and test them directly.

Five files exceed the 1,000-line review threshold. When extending them,
use the following boundaries.

- Keep widget lifetime and signal connections with `EditorPane` and
  `MainWindow`. Both classes are close to the 1,000-line class limit.
  Put new editing rules and site selection logic outside those widgets.
- Keep the HDL source index independent of the compiler and simulation
  runner. The index can move to its own module as it grows.
- The driver injects `page.js` into each frame as one script. Preserve
  initialization and shared state if splitting its source.
- Keep complete chat scenarios together in `tests/test_window.py`. Put
  new isolated tests beside the relevant feature tests, such as
  [reply polling](tests/test_chat_polling.py).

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
the fonts, licenses, icons, stylesheet, design tokens and browser script.

## Installing without uv

With Python 3.11 or later in an activated virtual environment, run the
following commands from a checkout.

```sh
python -m pip install .
bear-harness
```

pip resolves the package requirements in `pyproject.toml` independently of
`uv.lock`. Use the uv commands above to reproduce the tested environment.
