"""API keys and tokens, kept in the operating system's keychain. They never touch the database, logs or prompts."""
import json
import time

import keyring

SERVICE = "RunHarness"


class Keychain:
    def get(self, name):
        try:
            return keyring.get_password(SERVICE, name)
        except keyring.errors.KeyringError:
            return None

    def set(self, name, value):
        keyring.set_password(SERVICE, name, value)

    def delete(self, name):
        try:
            keyring.delete_password(SERVICE, name)
        except keyring.errors.KeyringError:
            pass


class InMemory(dict):
    """For tests and the demo, which must never touch the real keychain."""

    def set(self, name, value):
        self[name] = value

    def delete(self, name):
        self.pop(name, None)


class OAuthStore:
    """Where the MCP client keeps the COROS sign-in: in the keychain, like every other secret."""

    def __init__(self, secrets):
        self.secrets = secrets

    async def get(self, key, /):
        raw = self.secrets.get(f"oauth:{key}")
        if not raw:
            return None
        d = json.loads(raw)
        return None if d["until"] and time.time() > d["until"] else d["value"]

    async def compare_and_set(self, key, expected, value, ttl, /):
        # ponytail: not atomic across processes; only the app signs in to COROS, so nothing competes for this key
        if await self.get(key) != expected:
            return False
        if value is None:
            self.secrets.delete(f"oauth:{key}")
        else:
            self.secrets.set(f"oauth:{key}", json.dumps({"value": value, "until": time.time() + ttl if ttl else None}))
        return True
