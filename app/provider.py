"""Provider contract and deterministic local simulator. No external purchases."""
from typing import Protocol
from uuid import uuid4

class Provider(Protocol):
    def provision(self, server_id: str) -> dict: ...
    def power(self, state: str, action: str) -> str: ...
    def command(self, command: str) -> str: ...

class MockProvider:
    def provision(self, server_id):
        return {"external_id": "mock-" + uuid4().hex[:12], "address": f"{server_id[:8]}.example.test:25565"}
    def power(self, state, action):
        if action == "stop":
            return "offline"
        return "online"
    def command(self, command):
        if command.strip() == "list":
            return "[VIRTUAL] Online players: 0/20"
        return "[VIRTUAL] Command accepted; no game process is running."
