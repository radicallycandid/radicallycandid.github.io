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
    await page.close();
  }
  console.log(JSON.stringify(out));
  await browser.close();
})();
"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    out = tmp_path_factory.mktemp("site")
    saved = build.OUTPUT_DIR, build.ROOT_DIR
    build.OUTPUT_DIR, build.ROOT_DIR = out, out.parent  # ROOT_DIR only feeds log paths
    try:
        assert build.build()
    finally:
        build.OUTPUT_DIR, build.ROOT_DIR = saved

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
def measures(site: str) -> list[dict[str, float]]:
    assert NODE is not None
    proc = subprocess.run(
        [NODE, "-e", DRIVER, "--", site, json.dumps(WIDTHS)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    result: list[dict[str, float]] = json.loads(proc.stdout.strip().splitlines()[-1])
    return result


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_header_keeps_a_right_gutter(measures: list[dict[str, float]], index: int) -> None:
    m = measures[index]
    gutter = m["vw"] - m["toggleRight"]
    assert gutter >= max(16, 0.05 * m["vw"]), m
    assert m["navRight"] == m["toggleRight"], m


@pytest.mark.parametrize("index", range(len(WIDTHS)), ids=[str(w) for w in WIDTHS])
def test_header_band_still_reaches_the_edge(measures: list[dict[str, float]], index: int) -> None:
    m = measures[index]
    assert m["bandRight"] >= m["vw"] - 1, m
    assert m["overflow"] <= 0, m
