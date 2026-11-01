"""The D3 embeds redraw when their frame changes size.

Drives each embed in headless Chromium through Node's Playwright: load at
900x500, resize to a phone (390x700), then check that the SVG fills the new
viewport and, for the force graph, that every node is inside it. Playwright is
not a dependency of this repo, so the test skips itself where it is missing
(CI included). Run it locally before pushing a change to an embed.
"""

import functools
import http.server
import json
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
EMBEDS = sorted(p.name for p in (ROOT / "static" / "embeds").glob("*.html"))
NODE = shutil.which("node")


def _has_playwright() -> bool:
    if NODE is None:
        return False
    probe = subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True)
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(not _has_playwright(), reason="node playwright not installed")

DRIVER = r"""
const { chromium } = require('playwright');
const [base, name] = process.argv.slice(1).filter(a => a !== '--');
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 900, height: 500 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/static/embeds/${name}?embed&lang=en`);
  await page.waitForTimeout(1500);
  await page.setViewportSize({ width: 390, height: 700 });
  await page.waitForTimeout(2000);
  const out = await page.evaluate(() => {
    const svg = document.querySelector('body > svg').getBoundingClientRect();
    const nodes = Array.from(document.querySelectorAll('g.node')).map(n => {
      const r = n.getBoundingClientRect();
      return [r.left, r.top, r.right, r.bottom];
    });
    return { vw: innerWidth, vh: innerHeight, svgW: svg.width, svgH: svg.height, nodes };
  });
  out.errors = errors;
  console.log(JSON.stringify(out));
  await browser.close();
})();
"""


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(ROOT))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.mark.parametrize("name", EMBEDS)
def test_embed_follows_resize(server: str, name: str) -> None:
    assert NODE is not None
    proc = subprocess.run(
        [NODE, "-e", DRIVER, "--", server, name],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
        cwd=ROOT,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["errors"] == []
    assert out["vw"] == 390
    assert abs(out["svgW"] - out["vw"]) <= 1
    assert abs(out["svgH"] - out["vh"]) <= 1
    if name == "professions-graph.html":
        for left, top, right, bottom in out["nodes"]:
            assert left >= 0 and top >= 0, out
            assert right <= out["vw"] and bottom <= out["vh"], out
