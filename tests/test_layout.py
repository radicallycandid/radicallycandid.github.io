"""Header layout across viewport widths, measured in headless Chromium.

Between the phone and the ToC breakpoints the body has Tufte's 12.5% left
gutter and none on the right, and the header used to run to the window's
edge, with the language and theme buttons touching it. Uses Node's
Playwright like test_embeds_resize.py and skips where it is missing.
"""

import functools
import http.server
import json
import shutil
import subprocess
import threading
from collections.abc import Iterator
from typing import Any

import pytest

import build

NODE = shutil.which("node")
WIDTHS = [600, 761, 964, 1200, 1439, 1440, 1920]


def _has_playwright() -> bool:
    if NODE is None:
        return False
    probe = subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True)
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(not _has_playwright(), reason="node playwright not installed")

DRIVER = r"""
const { chromium } = require('playwright');
const [base, widths] = process.argv.slice(1).filter(a => a !== '--');
(async () => {
  const browser = await chromium.launch();
  const out = [];
  for (const w of JSON.parse(widths)) {
    const page = await browser.newPage({ viewport: { width: w, height: 800 } });
    await page.goto(`${base}/en/index.html`);
    out.push(await page.evaluate(() => {
      const nav = document.querySelector('.site-nav').getBoundingClientRect();
      const toggle = document.querySelector('.theme-toggle').getBoundingClientRect();
      const bg = getComputedStyle(document.querySelector('.site-header'), '::before');
      const header = document.querySelector('.site-header').getBoundingClientRect();
      return {
        vw: innerWidth,
        navLeft: nav.left,
        navRight: nav.right,
        toggleRight: toggle.right,
        // where the sticky header's background band ends, in viewport px
        bandRight: header.right - parseFloat(bg.right),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    }));
    await page.goto(`${base}/en/posts/layout.html`);
    const m = out[out.length - 1];
    Object.assign(m, await page.evaluate(() => {
      const box = el => { const r = el.getBoundingClientRect(); return [r.left, r.right, r.width]; };
      return {
        textRight: Math.max(...[...document.querySelectorAll('article section > p')].map(p => box(p)[1])),
        notes: [...document.querySelectorAll('.sidenote, .marginnote')].map(box),
        blocks: [...document.querySelectorAll('article > h1, article section > h2, article section > ul, article hr, .graph-embed, .end-mark')]
          .map(el => [el.className || el.tagName, box(el)[1]]),
        postOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    }));
    await page.close();
  }
  console.log(JSON.stringify(out));
  await browser.close();
})();
"""


LONG = "A sentence long enough to wrap across the text column several times over. " * 6

LAYOUT_POST = f"""---
title: A Post Title Long Enough to Run Past the Text Column on Any Laptop Screen
date: 2026-01-01
excerpt: Sidenotes and margin notes.
---

{LONG}{{sn}}A sidenote with enough words in it to wrap onto a few lines.{{/sn}}

{LONG}{{mn}}A margin note, also long enough to wrap onto a few lines.{{/mn}}

{LONG}

## A section heading long enough to run past the text column on a laptop screen

- A list item that is long enough to wrap onto a second line of the column.
- Another item.

---

<div class="graph-embed"></div>

{LONG}
"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    out = tmp_path_factory.mktemp("site")
    posts = tmp_path_factory.mktemp("posts")
    (posts / "en").mkdir()
    (posts / "en" / "layout.md").write_text(LAYOUT_POST)
    saved = build.OUTPUT_DIR, build.ROOT_DIR, build.POSTS_DIR
    # ROOT_DIR only feeds log paths; the real templates, static and pages are used
    build.OUTPUT_DIR, build.ROOT_DIR, build.POSTS_DIR = out, out.parent, posts
    try:
        assert build.build()
    finally:
        build.OUTPUT_DIR, build.ROOT_DIR, build.POSTS_DIR = saved

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

    httpd = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(out))
    )
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture(scope="module")
def measures(site: str) -> list[dict[str, Any]]:
    assert NODE is not None
    proc = subprocess.run(
        [NODE, "-e", DRIVER, "--", site, json.dumps(WIDTHS)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    result: list[dict[str, Any]] = json.loads(proc.stdout.strip().splitlines()[-1])
    return result


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_header_keeps_a_right_gutter(measures: list[dict[str, Any]], index: int) -> None:
    m = measures[index]
    gutter = m["vw"] - m["toggleRight"]
    assert gutter >= max(16, 0.05 * m["vw"]), m
    assert m["navRight"] == m["toggleRight"], m


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_header_band_still_reaches_the_edge(measures: list[dict[str, Any]], index: int) -> None:
    m = measures[index]
    assert m["bandRight"] >= m["vw"] - 1, m
    assert m["overflow"] <= 0, m


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_sidenotes_fit_beside_the_text(measures: list[dict[str, Any]], index: int) -> None:
    """Notes sit in the margin, clear of the text and inside the window."""
    m = measures[index]
    assert m["postOverflow"] <= 0, m
    notes = [n for n in m["notes"] if n[2] > 0]  # on phones they are hidden until tapped
    if m["vw"] <= 760:
        return
    assert len(notes) == 2, m
    for left, right, width in notes:
        assert left >= m["textRight"] + 8, m
        assert right <= m["vw"] - 16, m
        assert width >= 150, m


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_blocks_stay_in_the_text_column(measures: list[dict[str, Any]], index: int) -> None:
    """Headings, lists, rules, embeds and the end mark don't run into the notes' margin."""
    m = measures[index]
    assert len(m["blocks"]) == 6, m
    for name, right in m["blocks"]:
        assert right <= m["textRight"] + 3, (name, m)  # the embed adds a 1px border
