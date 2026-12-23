"""uv run runharness [--demo [new]] [--phone] [--port N] | uv run runharness mcp"""
import argparse
import asyncio
import os
import socket
import sys
import threading
import webbrowser
from datetime import date
from pathlib import Path

from . import brain, demo
from .coach import Coach
from .coros import URL, Coros
from .intervals import HubError, Intervals
from .secrets import InMemory, Keychain, OAuthStore
from .store import Store

HOME = Path(os.environ.get("RUNHARNESS_HOME") or Path.home() / ".runharness")


class CorosLink:
    """The COROS sign-in. The browser opens only when the runner presses Connect, never during a background sync."""

    def __init__(self, secrets):
        from mcp.client.oauth import BrowserAuth
        self.asked = False

        async def open_url(url):
            if not self.asked:
                raise HubError("COROS needs you to sign in again. Connect it in Settings")
            webbrowser.open(url)
        self.auth = BrowserAuth("RunHarness", store=OAuthStore(secrets), open_url=open_url)

    def state(self):
        return {"not_authorized": "off", "authorized": "on", "expired": "expired"}[asyncio.run(self.auth.for_server(URL).status()).state]

    def client(self):
        return Coros(self.auth) if self.state() != "off" else None

    def connect(self):
        self.asked = True
        try:
            asyncio.run(asyncio.wait_for(self.auth.for_server(URL).authorize(), 300))
        except Exception as e:
            raise HubError(f"COROS sign-in didn't finish ({type(e).__name__})") from None
        finally:
            self.asked = False


def pick_brain(store, secrets, is_demo):
    def make():
        cfg = store.get("brain", {})
        kind, model = cfg.get("kind", "demo" if is_demo else None), cfg.get("model")
        if kind == "demo" and is_demo:
            return demo.ScriptedBrain()
        if kind in ("claude", "codex"):
            return brain.KINDS[kind](*([model] if model else []))
        if kind in ("anthropic", "openai"):
            return brain.KINDS[kind](secrets.get(kind), *([model] if model else []))
        if kind == "compatible":
            return brain.CompatAPI(secrets.get(kind), model or "", cfg.get("url") or "")
        return None
    return make


def main():
    a = argparse.ArgumentParser(prog="runharness")
    a.add_argument("mode", nargs="?", choices=["app", "mcp"], default="app")
    a.add_argument("--demo", nargs="?", const="marathon", choices=["marathon", "new"], help="demo runner, stand-in calendar, scripted brain; nothing is kept. 'new' starts empty, as on the first day")
    a.add_argument("--phone", action="store_true", help="also listen on your network; other devices must pair first")
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--no-browser", action="store_true")
    o = a.parse_args()
    today = lambda: date.today().isoformat()

    if o.demo:
        store, secrets, coros = Store(":memory:"), InMemory(), None
        hub = demo.server(today()).client() if o.demo == "marathon" else None
        coach = Coach(store, hub=lambda: hub, brain=pick_brain(store, secrets, True))
        if hub:
            demo.fill(coach)
    else:
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        store, secrets = Store(str(HOME / "runharness.db")), Keychain()
        coros, cache = CorosLink(secrets) if o.mode == "app" else None, {}

        def hub():
            k = secrets.get("intervals")
            if k and cache.get("k") != k:
                cache.update(k=k, hub=Intervals(k))
            return cache["hub"] if k else None
        coach = Coach(store, hub=hub, coros=coros.client if coros else None, brain=pick_brain(store, secrets, False))

    if o.mode == "mcp":
        from .mcp_server import build
        return build(coach).run()

    with socket.socket() as sk:
        if sk.connect_ex(("127.0.0.1", o.port)) == 0:
            sys.exit(f"Port {o.port} is already in use, probably by a RunHarness that is still running.\nStop that one first (Ctrl+C in its window), or add --port {o.port + 1} to use another port.")

    import uvicorn

    from .app import create
    lan = None
    if o.phone:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.0.2.1", 9))  # no packet is sent; this only asks which address the network uses
            lan = f"http://{sk.getsockname()[0]}:{o.port}"
    url = f"http://localhost:{o.port}"
    print(f"RunHarness is running at {url}" + ("  (demo data, nothing is saved)" if o.demo else ""))
    if lan:
        print(f"On your phone, open {lan} and enter the code from Settings.")
    print("Press Ctrl+C to stop.")
    if not o.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(create(coach, secrets, coros, bool(o.demo), lan), host="0.0.0.0" if o.phone else "127.0.0.1", port=o.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    sys.exit(main())
