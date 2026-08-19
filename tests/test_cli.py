from __future__ import annotations

from pathlib import Path
import json

from agentcore.agents import AgentProfile, PromptHistory
from agentcore.cli import main
from agentcore.config import load_config
from agentcore.context.project import ProjectContext
from agentcore.mcp.config import load_mcp_servers
from agentcore.vault.store import AgentVault


def test_init_scaffolds_named_agent_project(tmp_path: Path):
    root = tmp_path / "demo-agent"
    rc = main(["init", str(root), "--non-interactive"])
    assert rc == 0
    assert (root / "agentcore.toml").exists()
    assert (root / "agents/demo-agent/AGENT.md").exists()
    assert (root / "agents/demo-agent/agent.toml").exists()
    assert (root / "agents/demo-agent/prompts/v001.md").exists()
    assert (root / "src/demo_agent/agent.py").exists()
    cfg = load_config(root)
    assert cfg["project"]["default_agent"] == "demo-agent"
    assert cfg["router"]["runtime"] == "kimi"
    assert cfg["providers"]["gemini"]["model"] == "gemini-3.6-flash"


def test_setup_is_one_command_named_scaffolder(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    assert main(["setup", "ops-agent", "--path", str(root)]) == 0
    assert (root / "agents/ops-agent/AGENT.md").exists()
    assert load_config(root)["project"]["default_agent"] == "ops-agent"


def test_init_preserves_existing_files_and_vault(tmp_path: Path, monkeypatch):
    root = tmp_path / "demo-agent"
    root.mkdir()
    (root / "README.md").write_text("keep me", encoding="utf-8")
    state = root / ".agentcore"
    state.mkdir()
    key = AgentVault.generate_key()
    monkeypatch.setattr(AgentVault, "store_key_in_keyring", staticmethod(lambda keyring_id, key: None))
    AgentVault(state / "vault.sqlite3", key=key).put("EXISTING", "secret")
    before = (state / "vault.sqlite3").read_bytes()
    rc = main(["init", str(root), "--non-interactive"])
    assert rc == 0
    assert (root / "README.md").read_text(encoding="utf-8") == "keep me"
    assert (state / "vault.sqlite3").read_bytes() == before


def test_init_migrates_legacy_system_prompt(tmp_path: Path):
    root = tmp_path / "legacy"
    root.mkdir()
    (root / "prompts/system").mkdir(parents=True)
    (root / "prompts/system/v1.md").write_text("LEGACY PROMPT\n", encoding="utf-8")
    (root / "agentcore.toml").write_text(
        '[project]\nname="legacy"\nstate_dir=".agentcore"\n\n[vault]\nkeyring_id="legacy"\n\n[prompts]\nsystem="prompts/system/v1.md"\n',
        encoding="utf-8",
    )
    assert main(["init", str(root), "--name", "legacy", "--non-interactive"]) == 0
    assert (root / "agents/legacy/AGENT.md").read_text(encoding="utf-8") == "LEGACY PROMPT\n"


def test_vault_list_refs(tmp_path: Path):
    key = AgentVault.generate_key()
    vault = AgentVault(tmp_path / "vault.sqlite3", key=key)
    vault.put("BETA", "2")
    vault.put("ALPHA", "1")
    assert [r.name for r in vault.list_refs()] == ["ALPHA", "BETA"]


def test_memory_list_sessions(tmp_path: Path):
    project = ProjectContext.open(tmp_path, new_session=True)
    project.new_child_session()
    rows = project.memory.list_sessions(project.project_id, include_children=True)
    assert len(rows) == 2
    roots = project.memory.list_sessions(project.project_id, include_children=False)
    assert len(roots) == 2


def test_cli_specialist_scaffold(tmp_path: Path):
    root = tmp_path / "demo"
    main(["init", str(root), "--non-interactive"])
    rc = main(["new", "specialist", "software-engineer", "--path", str(root)])
    assert rc == 0
    assert (root / "specialists/software_engineer/specialist.py").exists()


def test_init_extends_existing_gitignore_for_secret_state(tmp_path: Path):
    root = tmp_path / "demo"
    root.mkdir()
    (root / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    assert main(["init", str(root), "--non-interactive"]) == 0
    text = (root / ".gitignore").read_text(encoding="utf-8")
    assert "node_modules/" in text
    assert ".agentcore/" in text
    assert ".env" in text


def test_named_agents_create_use_and_config(tmp_path: Path):
    root = tmp_path / "demo"
    main(["init", str(root), "--non-interactive"])
    assert main(["agent", "create", "researcher", "--path", str(root)]) == 0
    assert main(["agent", "use", "researcher", "--path", str(root)]) == 0
    assert main(["agent", "config", "set", "temperature", "0.25", "--path", str(root)]) == 0
    assert main(["agent", "config", "set", "spawn.max_children", "3", "--path", str(root)]) == 0
    profile = AgentProfile.load(root, "researcher")
    assert profile.config["temperature"] == 0.25
    assert profile.spawn["max_children"] == 3
    assert load_config(root)["project"]["default_agent"] == "researcher"


def test_system_prompt_versioning_per_agent(tmp_path: Path):
    root = tmp_path / "demo"
    main(["init", str(root), "--non-interactive"])
    profile = AgentProfile.load(root, "demo")
    profile.system_prompt_path.write_text("# Demo\n\nSecond prompt\n", encoding="utf-8")
    assert PromptHistory(root, "demo").status()["dirty"] is True
    assert main(["prompt", "version", "--path", str(root), "-m", "second"]) == 0
    history = PromptHistory(root, "demo")
    versions = history.versions()
    assert [v["version"] for v in versions] == ["v001", "v002"]
    assert history.status()["dirty"] is False
    assert main(["prompt", "checkout", "v001", "--path", str(root)]) == 0
    assert "specialist agent" in profile.system_prompt_path.read_text(encoding="utf-8")


def test_skill_add_remove_binds_agent(tmp_path: Path):
    root = tmp_path / "demo"
    main(["init", str(root), "--non-interactive"])
    assert main(["skill", "add", "research", "--path", str(root), "--description", "Search carefully"]) == 0
    profile = AgentProfile.load(root, "demo")
    assert profile.skills == ["research"]
    assert (root / "skills/research/v001.yaml").exists()
    assert main(["skill", "remove", "research", "--path", str(root)]) == 0
    assert AgentProfile.load(root, "demo").skills == []


def test_mcp_add_remove_registers_and_binds_without_secret_values(tmp_path: Path):
    root = tmp_path / "demo"
    main(["init", str(root), "--non-interactive"])
    assert main([
        "mcp", "add", "filesystem", "--path", str(root),
        "--command", "npx", "--arg=-y", "--arg", "server-filesystem",
        "--secret-ref", "FILESYSTEM_TOKEN",
    ]) == 0
    profile = AgentProfile.load(root, "demo")
    assert profile.mcps == ["filesystem"]
    servers = load_mcp_servers(root)
    assert servers["filesystem"]["command"] == "npx"
    assert servers["filesystem"]["secret_refs"] == ["FILESYSTEM_TOKEN"]
    text = (root / "mcp/servers.toml").read_text(encoding="utf-8")
    assert "FILESYSTEM_TOKEN" in text
    assert "secret-value" not in text
    assert main(["mcp", "remove", "filesystem", "--path", str(root), "--purge"]) == 0
    assert AgentProfile.load(root, "demo").mcps == []
    assert "filesystem" not in load_mcp_servers(root)


def test_playwright_doctor_probe_isolated_in_subprocess(monkeypatch):
    import types
    import agentcore.cli as cli

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: object())
    seen = {}

    def fake_run(args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return types.SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    assert cli._probe_playwright_chromium() == "Chromium installed"
    assert seen["args"][:2] == [cli.sys.executable, "-c"]
    assert "sync_playwright" in seen["args"][2]
    assert seen["kwargs"]["stderr"] is cli.subprocess.PIPE


def test_playwright_doctor_probe_reports_missing_chromium(monkeypatch):
    import types
    import pytest
    import agentcore.cli as cli

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *args, **kwargs: types.SimpleNamespace(returncode=2, stderr=""),
    )
    with pytest.raises(RuntimeError, match="Chromium missing"):
        cli._probe_playwright_chromium()


def test_v07_setup_registers_global_profile_and_agent_md(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("AGENTCORE_HOME", str(home))
    root = tmp_path / "project"
    root.mkdir()
    assert main(["setup", "ops", "--path", str(root)]) == 0
    assert (root / "agents/ops/AGENT.md").exists()
    raw = json.loads((home / "profiles.json").read_text(encoding="utf-8"))
    assert raw["current"] == "ops"
    assert raw["profiles"]["ops"]["project"] == str(root.resolve())


def test_v07_setup_migrates_v06_system_md_without_deleting_it(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("AGENTCORE_HOME", str(home))
    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    profile = AgentProfile.load(root, "demo")
    # Simulate a v0.6 profile.
    old_agent = profile.path.read_text(encoding="utf-8").replace('system_prompt = "AGENT.md"', 'system_prompt = "system.md"')
    profile.path.write_text(old_agent, encoding="utf-8")
    (profile.directory / "system.md").write_text("OLD V06 PROMPT\n", encoding="utf-8")
    (profile.directory / "AGENT.md").unlink()
    assert main(["setup", "demo", "--path", str(root)]) == 0
    migrated = AgentProfile.load(root, "demo")
    assert migrated.system_prompt == "AGENT.md"
    assert migrated.system_prompt_path.read_text(encoding="utf-8") == "OLD V06 PROMPT\n"
    assert (migrated.directory / "system.md").exists()


def test_v07_global_profile_resolution_avoids_cwd_paths(tmp_path: Path, monkeypatch):
    import agentcore.cli as cli
    home = tmp_path / "home"
    monkeypatch.setenv("AGENTCORE_HOME", str(home))
    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    from agentcore.home import HomeRegistry
    HomeRegistry().register("work", root, "demo", use=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    resolved_root, resolved_agent = cli._resolve_runtime_target(None, profile="work")
    assert resolved_root == root.resolve()
    assert resolved_agent == "demo"


def test_v07_skill_md_autodiscovery(tmp_path: Path):
    from agentcore.skills.registry import SkillRegistry
    root = tmp_path / "skills"
    skill_dir = root / "research"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: research\nversion: v3\ndescription: Deep research\n---\n\n# Research\n\nSearch carefully.\n",
        encoding="utf-8",
    )
    registry = SkillRegistry(root)
    assert registry.list_names() == ["research"]
    skill = registry.load("research")
    assert skill.version == "v3"
    assert "Search carefully" in skill.instructions
    assert registry.search("deep")[0].name == "research"


def test_v07_skills_install_is_agent_local_and_zero_registration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AGENTCORE_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    source = tmp_path / "skill-source"
    source.mkdir()
    (source / "SKILL.md").write_text("# Inspect\n\nInspect the target.\n", encoding="utf-8")
    assert main(["skills", "install", str(source), "--name", "inspect", "--path", str(root)]) == 0
    target = root / "agents/demo/skills/inspect/SKILL.md"
    assert target.exists()
    assert AgentProfile.load(root, "demo").skills == []  # no manual binding required


def test_v07_config_and_model_commands(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AGENTCORE_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    assert main(["config", "set", "features.playwright", "false", "--path", str(root)]) == 0
    assert load_config(root)["features"]["playwright"] is False
    assert main(["model", "set", "runtime", "gemini", "--path", str(root)]) == 0
    assert load_config(root)["router"]["runtime"] == "gemini"



def test_v07_no_subcommand_opens_profile_chat_and_can_exit(tmp_path: Path, monkeypatch):
    import types
    import agentcore.cli as cli
    from agentcore.home import HomeRegistry

    monkeypatch.setenv("AGENTCORE_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    (root / "agentcore.toml").write_text('[project]\nname="demo"\ndefault_agent="demo"\n', encoding="utf-8")
    # The fake app lets this test cover CLI/profile resolution without provider calls.
    HomeRegistry().register("work", root, "demo", use=True)
    fake = types.SimpleNamespace(
        agent_name="demo",
        project=types.SimpleNamespace(session=types.SimpleNamespace(id="12345678abcdefgh")),
        kernel=types.SimpleNamespace(run=lambda prompt: "ok"),
    )
    monkeypatch.setattr(cli, "load_application", lambda *a, **k: fake)
    monkeypatch.setattr("builtins.input", lambda prompt="": "/exit")
    assert main(["-p", "work"]) == 0


def test_v08_control_inspection_redacts_memory_secrets(tmp_path: Path):
    from agentcore.control import AgentControlPlane
    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    control = AgentControlPlane(root)
    control.project.memory.append(
        control.project.project_id,
        control.project.session.id,
        "note",
        "provider token sk-orca-ABCDEFGHIJKLMNOPQRSTUV should never leave",
    )
    snapshot = control.inspect(memory_samples=1)
    dumped = json.dumps(snapshot)
    assert "sk-orca-ABCDEFGHIJKLMNOPQRSTUV" not in dumped
    assert "REDACTED_API_KEY" in dumped
    assert snapshot["security"]["secret_export"] is False
    assert snapshot["security"]["cold_secrets_addressable"] is False


def test_v08_calibration_requires_eval_and_approval_then_rolls_back(tmp_path: Path):
    import pytest
    from agentcore.control import AgentControlPlane
    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    control = AgentControlPlane(root)
    original_prompt = control.profile.system_prompt_path.read_text(encoding="utf-8")
    p = control.propose(
        title="Tighten retrieval",
        rationale="Reduce irrelevant context",
        changes=[
            {"action": "project.config.set", "key": "rag.top_k", "value": 4},
            {"action": "project.config.set", "key": "memory.recent_limit", "value": 12},
            {"action": "prompt.replace", "content": "# Demo\n\nBe concise and verify context.\n"},
        ],
    )
    with pytest.raises(ValueError, match="approved"):
        control.commit(p.id)
    report = control.evaluate(p.id)
    assert report["requires_human_approval"] is True
    with pytest.raises(ValueError, match="approved"):
        control.commit(p.id)
    control.approve(p.id, approved_by="test-operator")
    result = control.commit(p.id)
    assert load_config(root)["rag"]["top_k"] == 4
    assert load_config(root)["memory"]["recent_limit"] == 12
    assert "Be concise" in AgentProfile.load(root, "demo").system_prompt_path.read_text(encoding="utf-8")
    assert result["commit_id"].startswith("cc_")
    control.rollback(result["commit_id"], approved_by="test-operator")
    assert load_config(root)["rag"]["top_k"] == 8
    assert AgentProfile.load(root, "demo").system_prompt_path.read_text(encoding="utf-8") == original_prompt


def test_v08_calibration_refuses_inline_secrets_and_vault_mutation(tmp_path: Path):
    import pytest
    from agentcore.control import AgentControlPlane
    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    control = AgentControlPlane(root)
    with pytest.raises(ValueError):
        control.propose(
            title="bad",
            rationale="bad",
            changes=[{"action": "agent.config.set", "key": "api_key", "value": "sk-orca-ABCDEFGHIJKLMNOP"}],
        )
    with pytest.raises(ValueError):
        control.propose(
            title="bad vault",
            rationale="bad",
            changes=[{"action": "project.config.set", "key": "vault.keyring_id", "value": "other"}],
        )


def test_v08_cli_calibration_lifecycle(tmp_path: Path):
    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    changes = json.dumps([{"action": "project.config.set", "key": "rag.graph_depth", "value": 2}])
    assert main(["calibrate", "propose", "--path", str(root), "--title", "graph", "--changes", changes]) == 0
    from agentcore.control import AgentControlPlane
    control = AgentControlPlane(root)
    proposal = control.store.list(project_id=control.project.project_id, agent_name="demo")[0]
    assert main(["calibrate", "evaluate", proposal.id, "--path", str(root)]) == 0
    assert main(["calibrate", "approve", proposal.id, "--path", str(root), "--by", "human"]) == 0
    assert main(["calibrate", "commit", proposal.id, "--path", str(root)]) == 0
    assert load_config(root)["rag"]["graph_depth"] == 2


def test_v08_control_refuses_remote_unauthenticated_bind(tmp_path: Path):
    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    rc = main([
        "control", "serve", "--path", str(root),
        "--transport", "streamable-http", "--host", "0.0.0.0",
    ])
    assert rc == 1


def test_v08_control_mcp_defaults_to_no_write_tools(tmp_path: Path, monkeypatch):
    import sys
    import types
    from agentcore.control.mcp_server import build_control_mcp

    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0

    class FakeMCP:
        def __init__(self, *args, **kwargs):
            self.tools = []
        def tool(self):
            def decorate(fn):
                self.tools.append(fn.__name__)
                return fn
            return decorate

    mcp_pkg = types.ModuleType("mcp")
    server_pkg = types.ModuleType("mcp.server")
    server_pkg.__path__ = []
    server_pkg.MCPServer = FakeMCP
    monkeypatch.setitem(sys.modules, "mcp", mcp_pkg)
    monkeypatch.setitem(sys.modules, "mcp.server", server_pkg)

    server = build_control_mcp(root)
    assert "agent_inspect" in server.tools
    assert "agent_calibration_propose" in server.tools
    assert "agent_calibration_evaluate" in server.tools
    assert "agent_calibration_approve" not in server.tools
    assert "agent_calibration_commit" not in server.tools
    assert "agent_calibration_rollback" not in server.tools

    writable = build_control_mcp(root, allow_client_writes=True)
    assert "agent_calibration_approve" in writable.tools
    assert "agent_calibration_commit" in writable.tools
    assert "agent_calibration_rollback" in writable.tools


def test_v09_gateway_models_are_openai_compatible_and_authenticated(tmp_path: Path):
    from fastapi.testclient import TestClient
    from agentcore.gateway import build_gateway_app, ensure_gateway_key

    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    assert main(["agent", "create", "researcher", "--path", str(root)]) == 0
    key = ensure_gateway_key(root)
    client = TestClient(build_gateway_app(root))
    assert client.get("/v1/models").status_code == 401
    response = client.get("/v1/models", headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["data"]}
    assert {"agentcore/demo", "agentcore/researcher"} <= ids


def test_v09_external_chat_ids_map_to_distinct_durable_sessions(tmp_path: Path):
    from agentcore.gateway import ChatSessionMap
    store = ChatSessionMap(tmp_path)
    store.put("chat-a", "researcher", "session-a")
    store.put("chat-b", "researcher", "session-b")
    assert store.get("chat-a", "researcher") == "session-a"
    assert store.get("chat-b", "researcher") == "session-b"
    assert store.get("chat-a", "other") is None
    mode = store.db.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_v09_agent_lifecycle_clone_rename_delete(tmp_path: Path):
    from agentcore.agents import clone_agent, delete_agent, rename_agent
    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    clone = clone_agent(root, "demo", "copy")
    assert clone.name == "copy"
    renamed = rename_agent(root, "copy", "worker")
    assert renamed.name == "worker"
    assert (root / "agents/worker/AGENT.md").exists()
    delete_agent(root, "worker")
    assert not (root / "agents/worker").exists()


def test_v09_ui_up_preconfigures_openwebui_connection_and_headers(tmp_path: Path, monkeypatch):
    import types
    import agentcore.ui as ui
    root = tmp_path / "project"
    root.mkdir()
    (root / ".agentcore").mkdir()
    calls = []
    monkeypatch.setattr(ui.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(ui, "_pid_alive", lambda pid: False)
    pids = iter([111, 222])
    monkeypatch.setattr(ui, "_spawn", lambda *a, **k: next(pids))
    monkeypatch.setattr(ui, "_container_running", lambda: True)

    def fake_docker(*args, check=True):
        calls.append(args)
        return types.SimpleNamespace(returncode=0, stdout="container-id\n", stderr="")

    monkeypatch.setattr(ui, "_docker", fake_docker)
    result = ui.ui_up(root, allow_client_writes=True)
    run = next(args for args in calls if args and args[0] == "run")
    joined = " ".join(run)
    assert "OPENAI_API_BASE_URL=http://host.docker.internal:8787/v1" in joined
    assert "X-OpenWebUI-Chat-Id" in joined
    assert "ENABLE_FORWARD_USER_INFO_HEADERS=true" in joined
    assert result["open_webui"] is True
    state = json.loads((root / ".agentcore/ui/state.json").read_text(encoding="utf-8"))
    assert state["allow_client_writes"] is True


def test_v09_cli_exposes_visual_commands():
    import agentcore.cli as cli
    parser = cli.build_parser()
    assert parser.parse_args(["ui", "status"]).ui_cmd == "status"
    assert parser.parse_args(["serve"]).command == "serve"
    assert parser.parse_args(["gateway", "key"]).gateway_cmd == "key"


def test_v09_gateway_uses_openwebui_chat_id_for_continuity(tmp_path: Path, monkeypatch):
    import types
    from fastapi.testclient import TestClient
    import agentcore.gateway as gateway

    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    key = gateway.ensure_gateway_key(root)
    calls = []

    def fake_load(root_arg, *, agent_name=None, session_id=None, new_session=False):
        sid = session_id or "session-created"
        calls.append((agent_name, session_id, new_session, sid))
        return types.SimpleNamespace(
            project=types.SimpleNamespace(session=types.SimpleNamespace(id=sid)),
            kernel=types.SimpleNamespace(run=lambda prompt: f"reply:{prompt}"),
            router=None,
        )

    monkeypatch.setattr(gateway, "load_application", fake_load)
    client = TestClient(gateway.build_gateway_app(root))
    headers = {"Authorization": f"Bearer {key}", "X-OpenWebUI-Chat-Id": "chat-123"}
    body = {"model": "agentcore/demo", "messages": [{"role": "user", "content": "hello"}]}
    first = client.post("/v1/chat/completions", headers=headers, json=body)
    second = client.post("/v1/chat/completions", headers=headers, json=body)
    assert first.status_code == second.status_code == 200
    assert calls[0][1] is None and calls[0][2] is True
    assert calls[1][1] == "session-created" and calls[1][2] is False


def test_v09_gateway_stream_shape(tmp_path: Path, monkeypatch):
    import types
    from fastapi.testclient import TestClient
    import agentcore.gateway as gateway

    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    key = gateway.ensure_gateway_key(root)
    fake = types.SimpleNamespace(
        project=types.SimpleNamespace(session=types.SimpleNamespace(id="s1")),
        kernel=types.SimpleNamespace(run=lambda prompt: "streamed reply"),
        router=None,
    )
    monkeypatch.setattr(gateway, "load_application", lambda *a, **k: fake)
    client = TestClient(gateway.build_gateway_app(root))
    response = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "agentcore/demo", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert "data: [DONE]" in response.text
    assert "streamed reply" in response.text


def test_v092_gateway_control_mcp_target_is_platform_configurable(tmp_path: Path, monkeypatch):
    import types
    from fastapi.testclient import TestClient
    import httpx
    import agentcore.gateway as gateway

    root = tmp_path / "project"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    key = gateway.ensure_gateway_key(root)
    target = "http://control.internal:9911/mcp"
    monkeypatch.setenv("AGENTCORE_CONTROL_MCP_URL", target)
    seen = {}

    class FakeResponse:
        status_code = 200
        content = b'{}'
        headers = {"content-type": "application/json"}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc, tb):
            return False
        async def request(self, method, url, **kwargs):
            seen["method"] = method
            seen["url"] = url
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    client = TestClient(gateway.build_gateway_app(root))
    response = client.post(
        "/control/mcp",
        headers={"Authorization": f"Bearer {key}"},
        content=b"{}",
    )
    assert response.status_code == 200
    assert seen == {"method": "POST", "url": target}
