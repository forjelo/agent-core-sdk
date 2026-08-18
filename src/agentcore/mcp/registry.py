from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

@dataclass
class MCPServer:
    name: str
    transport: str
    config: dict[str, Any]

class MCPRegistry:
    """Transport-agnostic MCP plug registry; execution adapter remains external."""
    def __init__(self): self._servers: dict[str,MCPServer]={}
    def register(self, name: str, *, transport: str, **config): self._servers[name]=MCPServer(name,transport,config)
    def get(self, name: str) -> MCPServer: return self._servers[name]
    def all(self) -> list[MCPServer]: return list(self._servers.values())
