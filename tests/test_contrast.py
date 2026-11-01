"""Text colors in custom.css meet WCAG AA (4.5:1) against the page background.

Reads the custom properties straight from the :root and [data-theme="dark"]
blocks, so a palette change that drops a pair below 4.5:1 fails here.
"""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent / "static" / "css" / "custom.css").read_text()


def tokens(selector: str) -> dict[str, str]:
    block = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert block, selector
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block.group(1)))


def luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def ratio(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


THEMES = {"light": ":root", "dark": '[data-theme="dark"]'}
PAIRS = [
    ("text-color", "bg-color"),
    ("text-muted", "bg-color"),  # dates, excerpts, table of contents
    ("heading-color", "bg-color"),
    ("link-color", "bg-color"),
    ("text-color", "code-bg"),
]


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize(("fg", "bg"), PAIRS)
def test_text_meets_aa(theme: str, fg: str, bg: str) -> None:
    t = tokens(THEMES[theme])
    assert ratio(t[fg], t[bg]) >= 4.5, f"{theme}: {fg} {t[fg]} on {bg} {t[bg]}"
