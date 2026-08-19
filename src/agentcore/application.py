from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

from agentcore.agents import AgentProfile, list_agents, resolve_agent_name
from agentcore.context.project import ProjectContext
from agentcore.mcp.config import load_mcp_servers
from agentcore.mcp.registry import MCPRegistry
from agentcore.rag.engine import RagEngine
from agentcore.router import (
    AnthropicAdapter,
    GeminiAdapter,
    LLMRouter,
    ModelRoute,
    OpenAICompatibleAdapter,
    RoutePolicy,
)
from agentcore.runtime.agent import AgentKernel
from agentcore.runtime.subagents import SpawnPolicy
from agentcore.skills.registry import SkillRegistry
from agentcore.vault.store import AgentVault
from agentcore.config import load_config
from agentcore.home import agentcore_home


@dataclass
class AgentApplication:
    root: Path
    config: dict[str, Any]
    project: ProjectContext
    vault: AgentVault
    router: LLMRouter
    kernel: AgentKernel
    mcp: MCPRegistry
    rag: RagEngine | None
    agent_name: str | None = None
    agent_profile: AgentProfile | None = None


def _policy(raw: dict[str, Any] | None) -> RoutePolicy:
    raw = raw or {}
    return RoutePolicy(
        max_calls_per_minute=raw.get("max_calls_per_minute"),
        max_calls_per_day=raw.get("max_calls_per_day"),
        max_output_tokens=raw.get("max_output_tokens"),
        daily_reset_timezone=raw.get("daily_reset_timezone", "UTC"),
    )


def _provider(config: dict[str, Any], name: str, vault: AgentVault):
    providers = config.get("providers", {})
    p = providers.get(name)
    if not p:
        raise KeyError(f"provider {name!r} missing from agentcore.toml")
    kind = p.get("kind")
    secret_name = p.get("secret")
    ref = None
    if secret_name:
        try:
            ref = vault.ref(secret_name)
        except KeyError:
            # Kubernetes/OpenBao/ExternalSecret deployments may inject provider credentials
            # directly as environment variables without copying them into AgentVault.
            ref = None

    if kind == "gemini":
        return GeminiAdapter(
            model=p.get("model", GeminiAdapter.DEFAULT_MODEL),
            api_key_env=p.get("api_key_env", secret_name or "GEMINI_API_KEY"),
            vault=vault,
            api_key_ref=ref,
            google_search=bool(p.get("google_search", False)),
            timeout=float(p.get("timeout", 120.0)),
        )
    if kind == "anthropic":
        return AnthropicAdapter(
            model=p.get("model", "claude-fable-5"),
            api_key_env=p.get("api_key_env", secret_name or "ANTHROPIC_API_KEY"),
            vault=vault,
            api_key_ref=ref,
            timeout=float(p.get("timeout", 300.0)),
        )
    if kind == "openai_compatible":
        return OpenAICompatibleAdapter(
            name=p.get("name", name),
            model=p["model"],
            base_url=p["base_url"],
            api_key_env=p.get("api_key_env", secret_name or f"{name.upper()}_API_KEY"),
            vault=vault,
            api_key_ref=ref,
            timeout=float(p.get("timeout", 120.0)),
        )
    raise ValueError(f"unsupported provider kind: {kind!r}")


def _skill_ref(value: str) -> tuple[str, str]:
    if "@" in value:
        name, version = value.rsplit("@", 1)
        return name, version
    return value, "latest"


def load_application(
    root: str | Path = ".",
    *,
    agent_name: str | None = None,
    session_id: str | None = None,
    new_session: bool = False,
) -> AgentApplication:
    root = Path(root).resolve()
    cfg = load_config(root)
    project_cfg = cfg.get("project", {})
    state_dir = root / project_cfg.get("state_dir", ".agentcore")
    project = ProjectContext.open(root, state_dir=state_dir, session_id=session_id, new_session=new_session)

    vault_cfg = cfg.get("vault", {})
    keyring_id = vault_cfg.get("keyring_id") or project_cfg.get("name") or root.name
    env_vault_key = os.getenv("AGENTCORE_VAULT_KEY")
    vault = AgentVault(
        state_dir / "vault.sqlite3",
        key=env_vault_key.encode() if env_vault_key else None,
        keyring_id=keyring_id,
    )

    router_cfg = cfg.get("router", {})
    summarize_name = router_cfg.get("summarize", "deepseek")
    research_name = router_cfg.get("research", "gemini")
    runtime_name = router_cfg.get("runtime", "kimi")
    architecture_name = router_cfg.get("architecture", "fable")

    policies_cfg = cfg.get("policies", {})
    policies = {
        ModelRoute.SUMMARIZE: _policy(policies_cfg.get("summarize")),
        ModelRoute.RESEARCH: _policy(policies_cfg.get("research")),
        ModelRoute.RUNTIME: _policy(policies_cfg.get("runtime")),
        ModelRoute.ARCHITECTURE: _policy(policies_cfg.get("architecture")),
    }

    router = LLMRouter(
        summarize=_provider(cfg, summarize_name, vault),
        research=_provider(cfg, research_name, vault),
        runtime=_provider(cfg, runtime_name, vault),
        architecture=_provider(cfg, architecture_name, vault),
        state_path=state_dir / "llm-usage.sqlite3",
        policies=policies,
    )

    profile: AgentProfile | None = None
    selected_agent: str | None = None
    if list_agents(root):
        selected_agent = resolve_agent_name(root, agent_name)
        profile = AgentProfile.load(root, selected_agent)

    legacy_servers = cfg.get("mcp", {}).get("servers", {})
    server_defs = load_mcp_servers(root, legacy=legacy_servers)
    enabled_mcps = set(profile.mcps) if profile is not None else set(server_defs)
    mcp = MCPRegistry()
    for name, server in server_defs.items():
        if name not in enabled_mcps:
            continue
        config = {k: v for k, v in server.items() if k != "transport"}
        if "secret_refs" in config:
            config["secret_refs"] = [vault.ref(str(secret)) for secret in config["secret_refs"]]
        mcp.register(name, transport=server.get("transport", "stdio"), **config)

    rag = None
    if bool(cfg.get("features", {}).get("rag", True)):
        rag_cfg = cfg.get("rag", {})
        rag = RagEngine(state_dir / "rag", model_name=rag_cfg.get("model", "sentence-transformers/all-MiniLM-L6-v2"))

    skills = []
    if profile is not None:
        # v0.7: agent-local SKILL.md directories are zero-registration.
        # Shared/project and global skills remain available for explicit bindings.
        agent_skill_root = profile.directory / "skills"
        registry = SkillRegistry([agent_skill_root, root / "skills", agentcore_home() / "skills"])
        seen: set[tuple[str, str]] = set()
        for local_name in SkillRegistry(agent_skill_root).list_names():
            skill = registry.load(local_name, version="latest")
            key = (skill.name, skill.version)
            if key not in seen:
                skills.append(skill)
                seen.add(key)
        for ref in profile.skills:
            name, version = _skill_ref(ref)
            skill = registry.load(name, version=version)
            key = (skill.name, skill.version)
            if key not in seen:
                skills.append(skill)
                seen.add(key)

    if profile is not None:
        prompt_path = profile.system_prompt_path
        system_prompt = prompt_path.read_text(encoding="utf-8")
        spawn_cfg = profile.spawn
        agent_config = profile.config
    else:
        prompt_cfg = cfg.get("prompts", {})
        prompt_path = root / prompt_cfg.get("system", "prompts/system/v1.md")
        system_prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else "You are a domain specialist built on Agent Core SDK."
        spawn_cfg = cfg.get("spawn", {})
        agent_config = {}

    kernel_model = router
    executor_url = os.getenv("AGENTCORE_EXECUTOR_URL") or cfg.get("execution", {}).get("remote_url")
    if executor_url:
        from agentcore.executor import RemoteModelAdapter
        raw_routes = os.getenv("AGENTCORE_EXECUTOR_ROUTES", "runtime,summarize,research")
        allowed_routes = {ModelRoute(item.strip()) for item in raw_routes.split(",") if item.strip()}
        kernel_model = RemoteModelAdapter(
            router,
            url=executor_url,
            token=os.getenv("AGENTCORE_EXECUTOR_TOKEN"),
            config=cfg,
            allowed_routes=allowed_routes,
            fallback_local=os.getenv("AGENTCORE_EXECUTOR_FALLBACK_LOCAL", "true").lower() not in {"0", "false", "no"},
        )

    kernel = AgentKernel(
        project=project,
        model=kernel_model,
        system_prompt=system_prompt,
        rag=rag,
        skills=skills,
        mcp=mcp,
        agent_name=selected_agent,
        config=agent_config,
        spawn_policy=SpawnPolicy(
            max_depth=int(spawn_cfg.get("max_depth", 2)),
            max_children=int(spawn_cfg.get("max_children", 8)),
            max_concurrency=int(spawn_cfg.get("max_concurrency", 4)),
        ),
        rag_top_k=int(cfg.get("rag", {}).get("top_k", 8)),
        rag_graph_depth=int(cfg.get("rag", {}).get("graph_depth", 1)),
        memory_recent_limit=int(cfg.get("memory", {}).get("recent_limit", 30)),
        memory_context_limit=int(cfg.get("memory", {}).get("context_limit", 100)),
    )
    return AgentApplication(root, cfg, project, vault, router, kernel, mcp, rag, selected_agent, profile)
