"""theme.js and lang.js keep working when the browser blocks localStorage.

The scripts run in Node's vm module against a minimal fake DOM whose
localStorage getter throws SecurityError, the way Chrome behaves with
cookies blocked. Skipped when node is not installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS_DIR = Path(__file__).parent.parent / "static" / "js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")

HARNESS = r"""
const vm = require('vm');
const fs = require('fs');
const [script, mode] = process.argv.slice(1).filter(a => a !== '--');

function makeEl(tag) {
  const el = {
    tagName: tag, attrs: {}, children: [], listeners: {}, className: '', innerHTML: '',
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    fire(t) { (this.listeners[t] || []).forEach(f => f({})); },
  };
  return el;
}

const root = makeEl('html');
root.lang = 'pt';
const nav = makeEl('nav');
const toggleLink = makeEl('a');
const winListeners = {};
const storage = {
  getItem() { throw new Error('SecurityError: storage blocked'); },
  setItem() { throw new Error('SecurityError: storage blocked'); },
};
const blocked = mode === 'getter';
const window = {
  matchMedia() { return { matches: true, addEventListener() {} }; },
  addEventListener(t, f) { (winListeners[t] = winListeners[t] || []).push(f); },
};
Object.defineProperty(window, 'localStorage', {
  get() { if (blocked) throw new Error('SecurityError: storage blocked'); return storage; },
});
const document = {
  documentElement: root,
  body: makeEl('body'),
  createElement: makeEl,
  querySelector(sel) {
    if (sel === '.site-nav') return nav;
    if (sel === '.lang-toggle') return toggleLink;
    return null;
  },
};
const ctx = { window, document, __storage: () => window.localStorage };
vm.createContext(ctx);
vm.runInContext(
  "Object.defineProperty(globalThis, 'localStorage', { get() { return __storage(); } });", ctx);

const out = { error: null };
try {
  vm.runInContext(fs.readFileSync(script, 'utf8'), ctx);
  (winListeners.DOMContentLoaded || []).forEach(f => f({}));
  out.theme = root.getAttribute('data-theme');
  const button = nav.children.find(c => c.className === 'theme-toggle');
  out.button = !!button;
  if (button) { button.fire('click'); out.themeAfterClick = root.getAttribute('data-theme'); }
  toggleLink.fire('click');
} catch (e) {
  out.error = String(e);
}
console.log(JSON.stringify(out));
"""


def run(script: str, mode: str) -> dict[str, object]:
    assert NODE is not None
    proc = subprocess.run(
        [NODE, "-e", HARNESS, "--", str(JS_DIR / script), mode],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    result: dict[str, object] = json.loads(proc.stdout.strip().splitlines()[-1])
    return result


@pytest.mark.parametrize("mode", ["getter", "methods"])
def test_theme_survives_blocked_storage(mode: str) -> None:
    out = run("theme.js", mode)
    assert out["error"] is None
    assert out["theme"] == "dark"  # system preference, since nothing can be read
    assert out["button"] is True
    assert out["themeAfterClick"] == "light"


@pytest.mark.parametrize("mode", ["getter", "methods"])
def test_lang_toggle_survives_blocked_storage(mode: str) -> None:
    out = run("lang.js", mode)
    assert out["error"] is None
