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
