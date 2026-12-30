# Bear Harness

Follow the [source quality rules and project map](DEVELOPMENT.md#source-quality).
Run the shared checker with `--parsers --fail-on advisory`. Keep all three
finding counts at zero. Test affected behavior along with the source checks.

Before changing the interface, read [Bear Design](https://github.com/xTheBearx/bear-design/blob/main/DESIGN.md)
and check the light and dark control samples. Use the shared controls in
`src/bear_harness/theme.py` and the named values in `src/bear_harness/tokens.json`.
Keep that file in sync with the design repository. The icon scheme is registered in
[LOGO.md](https://github.com/xTheBearx/bear-design/blob/main/LOGO.md).

Check keyboard and mouse operation, a 940-pixel window, both themes and 100% and 200%
scale. Use the Python version in `.python-version`. Run `uv sync --locked`,
`uv run --locked ruff check .`, `uv run --locked ruff format --check .` and
`uv run --locked pytest`. Commit `uv.lock` with dependency changes.
See [DEVELOPMENT.md](DEVELOPMENT.md) for optional integration tests. Use the scripted
local chats for tests. Keep third-party executables out of the tree.
