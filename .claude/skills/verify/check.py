"""Open every page of the demo app in a real browser and fail on overflow, clipped text or console errors.

uv run --with playwright python .claude/skills/verify/check.py [--out DIR]
"""
import argparse
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
SIZES = {"phone": (390, 844), "desktop": (1440, 900)}
PAGES = {
    "marathon": ["today", "chat", "plan/week", "plan/next", "plan/season", "log", "trends", "settings", "start"],
    "new": ["welcome", "today", "start", "chat", "plan", "log", "trends", "settings"],
}

# Sideways scrolling inside a scroller and single-line ellipses are deliberate, so neither counts.
FIND = """() => {
  const out = [], W = document.documentElement.clientWidth, name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\\s+/).join('.') : '');
  const scrolls = e => ['auto', 'scroll'].includes(getComputedStyle(e).overflowX);
  const inScroller = e => { for (let p = e.parentElement; p; p = p.parentElement) if (scrolls(p)) return true; return false; };
  if (document.documentElement.scrollWidth > W) out.push(`page scrolls sideways: ${document.documentElement.scrollWidth}px wide in ${W}px`);
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('svg') || !e.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e), text = [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    if (r.width < 2 || r.height < 2) continue;  // screen-reader-only text
    if ((r.right > W + 1 || r.left < -1) && !inScroller(e)) out.push(`off screen: ${name(e)} "${e.textContent.trim().slice(0, 50)}"`);
    else if (text && s.display !== 'inline' && s.textOverflow !== 'ellipsis' && !scrolls(e) && e.scrollWidth > e.clientWidth + 1) out.push(`text wider than its box: ${name(e)} "${e.textContent.trim().slice(0, 50)}"`);
    else if (text && ['hidden', 'clip'].includes(s.overflowY) && e.scrollHeight > e.clientHeight + 2) out.push(`text cut off: ${name(e)} "${e.textContent.trim().slice(0, 50)}"`);
  }
  return [...new Set(out)];
}"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def self_check(browser):
    """A checker that finds nothing proves nothing, so it first has to catch a page that is broken on purpose."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.set_content("<p style='width:600px'>wide</p><p style='width:40px;white-space:nowrap'>much too long for this</p><p style='height:10px;overflow:hidden'>cut<br>off</p>")
    found = " ".join(page.evaluate(FIND))
    page.set_content("<p>fine</p>")
    clean = page.evaluate(FIND)
    page.close()
    assert all(x in found for x in ("sideways", "off screen", "wider than its box", "cut off")) and not clean, (found, clean)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out", type=Path, default=None, help="folder for the screenshots (default: a new temporary folder)")
    out = a.parse_args().out or Path(tempfile.mkdtemp(prefix="runharness-verify-"))
    out.mkdir(parents=True, exist_ok=True)
    failed = seen = 0
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except Exception:
            browser = p.chromium.launch()  # without Chrome: uv run --with playwright playwright install chromium
        self_check(browser)
        for demo, pages in PAGES.items():
            port = free_port()
            app = subprocess.Popen([sys.executable, "-m", "runharness", "--demo", demo, "--no-browser", "--port", str(port)], cwd=ROOT, stdout=subprocess.DEVNULL)
            try:
                url = f"http://localhost:{port}"
                for _ in range(100):
                    try:
                        urllib.request.urlopen(url, timeout=1).close()
                        break
                    except OSError:
                        if app.poll() is not None:
                            sys.exit("The app stopped while starting.")
                        time.sleep(0.2)
                else:
                    sys.exit("The app didn't start in time.")
                for size, (w, h) in SIZES.items():
                    ctx = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce")
                    ctx.add_init_script("if (location.protocol === 'http:') localStorage.welcomed = '1'")
                    page, errors = ctx.new_page(), []
                    page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
                    page.on("pageerror", lambda e: errors.append(f"script error: {e}"))
                    page.on("response", lambda r: r.status >= 400 and errors.append(f"HTTP {r.status}: {r.url}"))
                    todo = list(pages)
                    if demo == "marathon":
                        page.goto(f"{url}/#log")
                        page.wait_for_selector("#view a[href^='#run/']", state="attached")
                        todo.append(page.locator("#view a[href^='#run/']").first.get_attribute("href")[1:])
                    for name in todo:
                        errors.clear()
                        page.goto("about:blank")
                        page.goto(f"{url}/#{name}", wait_until="networkidle")
                        page.wait_for_selector("#view h1, #view h2, #view textarea", state="attached")
                        page.wait_for_timeout(300)
                        label = f"{demo}-{name.split('/')[0] if name.startswith('run/') else name.replace('/', '-')}-{size}"
                        page.screenshot(path=out / f"{label}.png", full_page=True)
                        problems = page.evaluate(FIND) + errors
                        if "That didn't load" in page.inner_text("#view"):
                            problems.append("the page shows its error screen")
                        # Folded sections hide text until they are opened
                        page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
                        page.wait_for_timeout(300)
                        problems += [f"(opened) {x}" for x in page.evaluate(FIND) if x not in problems]
                        seen += 1
                        failed += bool(problems)
                        print(("FAIL " if problems else "ok   ") + label, *problems, sep="\n       " if problems else "")
                    ctx.close()
            finally:
                app.terminate()
                app.wait(10)
        browser.close()
    print(f"\n{seen - failed} of {seen} views passed. Screenshots: {out}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
