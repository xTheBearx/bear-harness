"""Values shared by the Qt window and the browser's identification labels."""

import json
from importlib.resources import files

TOKENS = json.loads(
    files("bear_harness").joinpath("tokens.json").read_text(encoding="utf-8")
)


def overlay_style() -> dict:
    """As with other overlays, use the same colours over light and dark
    pages."""
    colors, sizes = TOKENS["colors"]["dark"], TOKENS["sizes"]
    return {
        "found": colors["pass"],
        "pick": colors["warn"],
        "text": colors["on-state"],
        "body": TOKENS["text"]["body"],
        "font": ", ".join(TOKENS["fonts"]["ui"]),
        "weight": TOKENS["fonts"]["weights"]["semibold"],
        "stroke": sizes["mark-line"],
        "radius": sizes["radius-card"],
        "padding": sizes["button-pad-y"],
        "gap": sizes["bar-button-pad"],
        "row": sizes["menu-row"],
    }
