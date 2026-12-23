"""Swappable brains. Each one takes a system prompt, a text prompt and a JSON schema, and returns a dict or raises BrainError.

No brain here has a shell or file access. The CLIs are the runner's own signed-in, unmodified binaries, run in an empty
folder with every tool turned off that the vendor allows turning off. RunHarness never reads their tokens.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx
import jsonschema

TIMEOUT = 180
# Keep API keys away from the CLIs: an exported key would silently replace the subscription login and bill it.
HIDE = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")


class BrainError(Exception):
    """kind: none, unavailable, refused, truncated, invalid, timeout"""

    def __init__(self, kind, detail=""):
        super().__init__(detail or kind)
        self.kind, self.detail = kind, detail

    @property
    def message(self):
        return {"none": "You haven't picked an AI yet", "unavailable": "Your AI didn't answer", "refused": "Your AI declined to answer this",
                "truncated": "The answer was cut off", "invalid": "The answer didn't pass my checks",
                "timeout": "Your AI took too long"}[self.kind] + (f" ({self.detail})" if self.detail else "") + "."


def _loads(text):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        raise BrainError("invalid", "it wasn't valid JSON") from None


def _run(cmd, prompt, cwd, env=None):
    env = {k: v for k, v in os.environ.items() if k not in HIDE and not k.startswith("CLAUDE_CODE_")} | (env or {})
    try:
        return subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=TIMEOUT, cwd=cwd, env=env)
    except FileNotFoundError:
        raise BrainError("unavailable", f"{cmd[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise BrainError("timeout", f"over {TIMEOUT} seconds") from None


class ClaudeCode:
    name, label = "claude", "Claude Code (your sign-in)"

    def __init__(self, model="claude-sonnet-5-6"):
        self.model = model

    def ask(self, system, prompt, schema):
        cmd = ["claude", "-p", "--output-format", "json", "--json-schema", json.dumps(schema), "--system-prompt", system,
               "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--safe-mode",
               "--no-session-persistence", "--model", self.model]
        with tempfile.TemporaryDirectory(prefix="runharness-") as empty:
            r = _run(cmd, prompt, empty)
        try:
            out = json.loads(r.stdout)
        except json.JSONDecodeError:
            raise BrainError("unavailable", _why(r.stderr or r.stdout) or "no reply. Is Claude Code signed in?") from None
        out = out[-1] if isinstance(out, list) else out
        stop = out.get("stop_reason")
        if stop == "refusal":
            raise BrainError("refused")
        if stop == "max_tokens":
            raise BrainError("truncated")
        if r.returncode or out.get("is_error") or out.get("subtype") != "success":
            raise BrainError("unavailable", _why(str(out.get("result") or out.get("subtype") or "")))
        if not isinstance(out.get("structured_output"), dict):
            raise BrainError("invalid", "no structured answer")
        return out["structured_output"]


class Codex:
    name, label = "codex", "Codex (your ChatGPT sign-in)"
    OFF = ("shell_tool", "view_image", "apps", "plugins", "hooks", "goals", "image_generation", "browser_use", "computer_use", "sleep_tool")

    def __init__(self, model=""):
        self.model = model  # empty: whatever the runner's own Codex account uses

    def ask(self, system, prompt, schema):
        with tempfile.TemporaryDirectory(prefix="runharness-") as tmp:
            t = Path(tmp)
            (t / "empty").mkdir()
            (t / "schema.json").write_text(json.dumps(schema))
            (t / "system.md").write_text(system)
            cmd = ["codex", "exec", *(["-m", self.model] if self.model else []), "--sandbox", "read-only", "--ephemeral", "--skip-git-repo-check",
                   "--ignore-user-config", "--ignore-rules", "--json", "--output-schema", str(t / "schema.json"), "-o", str(t / "last.json")]
            for f in self.OFF:
                cmd += ["--disable", f]
            for c in ("agents.enabled=false", 'web_search="disabled"', "project_doc_max_bytes=0", "skills.include_instructions=false",
                      'approval_policy="never"', f'model_instructions_file="{t / "system.md"}"'):
                cmd += ["-c", c]
            r = _run(cmd + ["-"], prompt, t / "empty")
            last = (t / "last.json").read_text() if (t / "last.json").exists() else ""
        if r.returncode:
            events = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
            err = next((str((e.get("error") or {}).get("message") or e.get("message") or "") for e in reversed(events) if e.get("type") in ("turn.failed", "error")), "")
            raise BrainError("truncated" if "max_output_tokens" in err else "unavailable", _why(err or r.stderr) or "Is Codex signed in?")
        if not last.strip():  # Codex exits 0 with an empty file when the model refuses
            raise BrainError("refused")
        return _loads(last)


def _why(text):
    """One short line of an error, without anything that looks like a secret."""
    line = next((x.strip() for x in reversed((text or "").strip().splitlines()) if x.strip()), "")
    return " ".join(w if len(w) < 40 else "…" for w in line.split())[:160]


def _post(url, headers, body):
    try:
        r = httpx.post(url, headers=headers, json=body, timeout=TIMEOUT)
    except httpx.TimeoutException:
        raise BrainError("timeout") from None
    except httpx.HTTPError as e:
        raise BrainError("unavailable", type(e).__name__) from None
    if r.status_code != 200:
        hint = {401: "the API key was not accepted", 403: "the API key has no access", 404: "model or address not found",
                429: "rate or spending limit reached"}.get(r.status_code, f"HTTP {r.status_code}")
        raise BrainError("unavailable", hint)
    return _loads(r.text)


class AnthropicAPI:
    name, label = "anthropic", "Anthropic API key"

    def __init__(self, key, model="claude-opus-5-6"):
        self.key, self.model = key, model

    def ask(self, system, prompt, schema):
        d = _post("https://api.anthropic.com/v1/messages", {"x-api-key": self.key or "", "anthropic-version": "2026-10-21"},
                  {"model": self.model, "max_tokens": 16000, "system": system, "messages": [{"role": "user", "content": prompt}],
                   "output_config": {"format": {"type": "json_schema", "schema": schema}}})
        stop = d.get("stop_reason")
        if stop == "refusal":
            raise BrainError("refused")
        if stop in ("max_tokens", "model_context_window_exceeded"):
            raise BrainError("truncated")
        if stop != "end_turn":
            raise BrainError("invalid", str(stop))
        return _loads(next((b["text"] for b in d.get("content", []) if b.get("type") == "text"), ""))


class OpenAIAPI:
    name, label = "openai", "OpenAI API key"

    def __init__(self, key, model="gpt-6.2-sol"):
        self.key, self.model = key, model

    def ask(self, system, prompt, schema):
        d = _post("https://api.openai.com/v1/responses", {"Authorization": f"Bearer {self.key}"},
                  {"model": self.model, "instructions": system, "input": prompt, "store": False,
                   "text": {"format": {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}}})
        if d.get("status") == "incomplete":
            why = (d.get("incomplete_details") or {}).get("reason")
            raise BrainError("refused" if why == "content_filter" else "truncated")
        parts = [c for o in d.get("output", []) if o.get("type") == "message" for c in o.get("content", [])]
        if any(c.get("type") == "refusal" for c in parts):
            raise BrainError("refused")
        return _loads(next((c["text"] for c in parts if c.get("type") == "output_text"), ""))


class CompatAPI:
    name, label = "compatible", "OpenAI-compatible server"

    def __init__(self, key, model="", url=""):
        self.key, self.model, self.url = key, model, url.rstrip("/")

    def ask(self, system, prompt, schema):
        if not self.url.startswith(("http://", "https://")) or not self.model:
            raise BrainError("unavailable", "set its address and model in Settings")
        d = _post(self.url + "/chat/completions", {"Authorization": f"Bearer {self.key}"} if self.key else {},
                  {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                   "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}})
        c = (d.get("choices") or [{}])[0]
        if (c.get("message") or {}).get("refusal") or c.get("finish_reason") == "content_filter":
            raise BrainError("refused")
        if c.get("finish_reason") == "length":
            raise BrainError("truncated")
        return _loads((c.get("message") or {}).get("content"))


KINDS = {b.name: b for b in (ClaudeCode, Codex, AnthropicAPI, OpenAIAPI, CompatAPI)}
installed = lambda name: bool(shutil.which(name))


def obj(**props):
    """Strict object schema: every property required and nothing extra, which all vendors accept."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


STR, NUM, BOOL = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
NSTR, NNUM, NBOOL = ({"type": [t, "null"]} for t in ("string", "number", "boolean"))
arr = lambda item: {"type": "array", "items": item}
enum = lambda *v: {"type": "string", "enum": list(v)}


def ask(brain, system, prompt, schema, check=None):
    """One call, validated. If the answer fails the schema or our own check, the brain gets one chance to fix it."""
    problem, text = None, prompt
    for _ in range(2):
        try:
            out = brain.ask(system, text, schema)
        except BrainError:
            raise
        except Exception as e:  # a broken brain must never take the runner's feedback down with it
            raise BrainError("unavailable", type(e).__name__) from None
        try:
            jsonschema.validate(out, schema)
            problem = check(out) if check else None
        except jsonschema.ValidationError as e:
            problem = f"The JSON did not match the schema: {e.message[:200]}"
        if not problem:
            return out
        text = f"{prompt}\n\nYour last answer was rejected: {problem}\nAnswer again and fix exactly that."
    raise BrainError("invalid", problem[:160])
