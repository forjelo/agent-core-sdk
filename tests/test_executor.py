from __future__ import annotations

import os

from agentcore.executor import RemoteModelAdapter, sanitized_router_config
from agentcore.router import ModelRoute
from agentcore.gateway import ensure_gateway_key


class LocalRouter:
    def __init__(self):
        self.calls = []

    def complete_on(self, route, *, system, messages, context):
        self.calls.append(ModelRoute(route))
        return "local-fallback"


def test_router_config_excludes_project_and_vault():
    cfg = {
        "router": {"runtime": "kimi"},
        "providers": {"kimi": {"secret": "ORCAROUTER_API_KEY", "model": "x"}},
        "policies": {"runtime": {"max_calls_per_day": 5}},
        "vault": {"recovery": "DO-NOT-EXPORT"},
        "memory": {"context_limit": 100},
    }
    clean = sanitized_router_config(cfg)
    assert set(clean) == {"router", "providers", "policies"}
    assert "DO-NOT-EXPORT" not in repr(clean)


def test_remote_adapter_falls_back_when_spot_is_down(monkeypatch):
    import agentcore.executor as mod

    def down(*args, **kwargs):
        raise mod.httpx.ConnectError("spot gone")

    monkeypatch.setattr(mod.httpx, "post", down)
    local = LocalRouter()
    remote = RemoteModelAdapter(local, url="http://spot:8790", config={})
    out = remote.complete(system="x", messages=[{"role": "user", "content": "hi"}], context={})
    assert out == "local-fallback"
    assert local.calls == [ModelRoute.RUNTIME]


def test_architecture_route_stays_local_by_default(monkeypatch):
    import agentcore.executor as mod

    monkeypatch.setattr(mod.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("remote should not run")))
    local = LocalRouter()
    remote = RemoteModelAdapter(local, url="http://spot:8790", config={})
    out = remote.complete_on(ModelRoute.ARCHITECTURE, system="x", messages=[], context={})
    assert out == "local-fallback"
    assert local.calls == [ModelRoute.ARCHITECTURE]


def test_gateway_key_can_come_from_platform_injected_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTCORE_GATEWAY_KEY", "platform-injected-key")
    assert ensure_gateway_key(tmp_path) == "platform-injected-key"
    assert not (tmp_path / ".agentcore" / "gateway.key").exists()
