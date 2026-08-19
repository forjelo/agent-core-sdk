from __future__ import annotations

import argparse
from datetime import datetime
from getpass import getpass
import importlib.util
import json
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from typing import Any

from agentcore import __version__
from agentcore.agents import (
    AgentProfile, PromptHistory, create_agent, list_agents, resolve_agent_name,
    set_project_default_agent,
)
from agentcore.application import load_application
from agentcore.config import load_config, package_name, slugify
from agentcore.context.project import ProjectContext
from agentcore.mcp.config import load_mcp_servers, save_mcp_servers
from agentcore.runtime.tasks import TaskStore
from agentcore.rag.engine import RagEngine
from agentcore.skills.registry import SkillRegistry
from agentcore.vault.store import AgentVault
from agentcore.home import HomeRegistry, agentcore_home
from agentcore.control import AgentControlPlane, serve_control_mcp
from agentcore.gateway import ensure_gateway_key, serve_gateway
from agentcore.ui import ui_down, ui_status, ui_up
from agentcore.executor import serve_executor


def _yes_no(prompt: str, default: bool = True, *, non_interactive: bool = False) -> bool:
    if non_interactive:
        return default
    suffix = " [Y/n] " if default else " [y/N] "
    value = input(prompt + suffix).strip().lower()
    if not value:
        return default
    return value in {"y", "yes", "s", "sim"}


def _write(path: Path, content: str, *, force: bool = False) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not force:
        return False
    path.write_text(content, encoding="utf-8")
    return True


def _toml(project_name: str, keyring_id: str, *, rag: bool, playwright: bool, mcp: bool) -> str:
    return f'''# Agent Core SDK project configuration\n\n[project]\nname = "{project_name}"\ndefault_agent = "{project_name}"\nstate_dir = ".agentcore"\n\n[vault]\nkeyring_id = "{keyring_id}"\n\n[features]\nrag = {str(rag).lower()}\nplaywright = {str(playwright).lower()}\nmcp = {str(mcp).lower()}\n\n[router]\nsummarize = "deepseek"\nresearch = "gemini"\nruntime = "kimi"\narchitecture = "fable"\n\n[providers.deepseek]\nkind = "openai_compatible"\nname = "deepseek"\nmodel = "deepseek-v4-flash"\nbase_url = "https://api.deepseek.com"\nsecret = "DEEPSEEK_API_KEY"\n\n[providers.gemini]\nkind = "gemini"\nmodel = "gemini-3.6-flash"\nsecret = "GEMINI_API_KEY"\ngoogle_search = false\n\n[providers.kimi]\nkind = "openai_compatible"\nname = "orcarouter"\nmodel = "kimi/kimi-k3"\nbase_url = "https://api.orcarouter.ai/v1"\nsecret = "ORCAROUTER_API_KEY"\n\n[providers.fable]\nkind = "anthropic"\nmodel = "claude-fable-5"\nsecret = "ANTHROPIC_API_KEY"\n\n[policies.summarize]\nmax_output_tokens = 4000\n\n[policies.research]\nmax_output_tokens = 8000\ndaily_reset_timezone = "America/Los_Angeles"\n\n[policies.runtime]\nmax_output_tokens = 16000\n\n[policies.architecture]\nmax_calls_per_day = 3\nmax_output_tokens = 16000\n\n[rag]\nmodel = "sentence-transformers/all-MiniLM-L6-v2"\ntop_k = 8\ngraph_depth = 1\n\n[memory]\nrecent_limit = 30\ncontext_limit = 100\n\n[mcp]\nregistry = "mcp/servers.toml"\n'''


def _legacy_prompt(root: Path) -> str | None:
    cfg_path = root / "agentcore.toml"
    if not cfg_path.exists():
        return None
    try:
        cfg = load_config(root)
    except Exception:
        return None
    rel = cfg.get("prompts", {}).get("system")
    if not rel:
        return None
    path = root / rel
    return path.read_text(encoding="utf-8") if path.exists() else None


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    default_name = root.name if args.path in {".", "./"} else Path(args.path).name
    project_name = slugify(args.name or default_name or "agent")
    if not args.non_interactive and args.name is None:
        entered = input(f"Agent name [{project_name}]: " ).strip()
        if entered:
            project_name = slugify(entered)
    keyring_id = args.keyring_id or project_name

    rag = _yes_no("Enable RAG/Graph?", True, non_interactive=args.non_interactive)
    playwright = _yes_no("Enable Playwright?", True, non_interactive=args.non_interactive)
    mcp = _yes_no("Enable MCP?", True, non_interactive=args.non_interactive)

    state = root / ".agentcore"
    state.mkdir(exist_ok=True)
    vault_db = state / "vault.sqlite3"
    existing_vault = vault_db.exists()
    legacy_prompt = _legacy_prompt(root)

    created: list[Path] = []
    skipped: list[Path] = []
    files = {
        root / "agentcore.toml": _toml(project_name, keyring_id, rag=rag, playwright=playwright, mcp=mcp),
        root / "skills/.gitkeep": "",
        root / "mcp/servers.toml": "# Shared MCP server definitions. Agents opt into these by name.\n",
        root / "README.md": f"# {project_name}\n\nScaffolded with Agent Core SDK.\n\n```bash\nagentcore doctor\nagentcore run \"Hello\"\n```\n",
    }
    pkg = package_name(project_name)
    files[root / f"src/{pkg}/__init__.py"] = ""
    files[root / f"src/{pkg}/agent.py"] = 'from agentcore import load_application\n\n\ndef get_agent(root=".", agent=None):\n    return load_application(root, agent_name=agent).kernel\n'

    for path, content in files.items():
        if _write(path, content, force=args.force):
            created.append(path.relative_to(root))
        else:
            skipped.append(path.relative_to(root))

    profile_existed = (root / "agents" / project_name / "agent.toml").exists()
    create_agent(
        root,
        project_name,
        display_name=args.display_name or project_name,
        system_prompt_text=legacy_prompt,
        force=args.force,
    )
    # v0.7 migration: preserve old system.md, but make AGENT.md the active identity.
    _migrate_profile_identity(root, project_name)
    if not profile_existed:
        created.extend([
            Path("agents") / project_name / "agent.toml",
            Path("agents") / project_name / "AGENT.md",
            Path("agents") / project_name / "prompts/v001.md",
            Path("agents") / project_name / "prompts/index.json",
        ])
    try:
        set_project_default_agent(root, project_name)
    except FileNotFoundError:
        pass

    gitignore = root / ".gitignore"
    required_ignores = [".venv/", "__pycache__/", "*.py[cod]", ".agentcore/", ".env", ".DS_Store"]
    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    lines = {line.strip() for line in existing.splitlines()}
    missing = [item for item in required_ignores if item not in lines]
    if missing:
        with gitignore.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("\n".join(missing) + "\n")
        if gitignore.relative_to(root) not in created:
            created.append(gitignore.relative_to(root))
    elif gitignore.relative_to(root) not in skipped:
        skipped.append(gitignore.relative_to(root))

    print(f"✓ Agent Core project: {root}")
    print(f"✓ Agent profile: {project_name}")
    print(f"✓ Agent identity: agents/{project_name}/AGENT.md")
    if legacy_prompt:
        print("✓ Migrated legacy system prompt into the named agent profile")
    if existing_vault:
        try:
            AgentVault(vault_db, keyring_id=keyring_id)
            print(f"✓ Existing AgentVault detected and preserved (keyring: {keyring_id})")
        except Exception:
            print("! Existing AgentVault preserved, but its key was not found with this keyring id.")
            print("  Re-run with: agentcore init . --keyring-id <the-id-used-at-vault-init>")
    else:
        print("• No Vault found yet. Run: agentcore vault init")

    for path in dict.fromkeys(created):
        print(f"+ {path}")
    if skipped:
        print(f"✓ Preserved {len(skipped)} existing file(s)")
    print("\nNext: agentcore doctor")
    return 0


def _set_toml_scalar(path: Path, dotted_key: str, value: Any) -> None:
    """Set a simple TOML scalar/list while preserving the rest of the file."""
    parts = dotted_key.split(".")
    if len(parts) < 2:
        raise ValueError("config key must be dotted, e.g. router.runtime or features.rag")
    section = ".".join(parts[:-1])
    key = parts[-1]
    rendered = json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        rendered = "true" if value else "false"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = text.splitlines()
    header = f"[{section}]"
    try:
        idx = next(i for i, line in enumerate(lines) if line.strip() == header)
    except StopIteration:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([header, f"{key} = {rendered}"])
    else:
        end = next((i for i in range(idx + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        found = False
        for i in range(idx + 1, end):
            if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
                lines[i] = f"{key} = {rendered}"
                found = True
                break
        if not found:
            lines.insert(end, f"{key} = {rendered}")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _migrate_profile_identity(root: Path, name: str) -> AgentProfile:
    profile = AgentProfile.load(root, name)
    if profile.system_prompt == "AGENT.md" and profile.system_prompt_path.exists():
        return profile
    old = profile.system_prompt_path
    target = profile.directory / "AGENT.md"
    if old.exists() and not target.exists():
        shutil.copyfile(old, target)
    elif not target.exists():
        target.write_text(
            f"# {profile.display_name}\n\nYou are an agent built on Agent Core SDK.\n",
            encoding="utf-8",
        )
    profile.system_prompt = "AGENT.md"
    profile.save()
    return profile


def cmd_setup(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    existing_cfg = None
    if (root / "agentcore.toml").exists():
        try:
            existing_cfg = load_config(root)
        except Exception:
            existing_cfg = None
    default_name = slugify(
        args.name
        or ((existing_cfg or {}).get("project", {}).get("default_agent"))
        or root.name
        or "agent"
    )
    name = default_name
    if not args.non_interactive and args.name is None:
        entered = input(f"Agent/profile name [{default_name}]: ").strip()
        if entered:
            name = slugify(entered)

    ns = argparse.Namespace(
        path=str(root),
        name=name,
        display_name=args.display_name,
        keyring_id=args.keyring_id,
        non_interactive=(args.non_interactive or args.name is not None),
        force=False,
    )
    rc = cmd_init(ns)
    if rc:
        return rc
    profile = _migrate_profile_identity(root, name)

    cfg = load_config(root)
    if not (args.non_interactive or args.name is not None):
        current_runtime = cfg.get("router", {}).get("runtime", "kimi")
        runtime = input(f"Runtime provider [{current_runtime}]: ").strip() or current_runtime
        _set_toml_scalar(root / "agentcore.toml", "router.runtime", runtime)
        current_research = cfg.get("router", {}).get("research", "gemini")
        research = input(f"Research provider [{current_research}]: ").strip() or current_research
        _set_toml_scalar(root / "agentcore.toml", "router.research", research)
        current_summarize = cfg.get("router", {}).get("summarize", "deepseek")
        summarize = input(f"Summarizer provider [{current_summarize}]: ").strip() or current_summarize
        _set_toml_scalar(root / "agentcore.toml", "router.summarize", summarize)
        current_arch = cfg.get("router", {}).get("architecture", "fable")
        architecture = input(f"Architecture provider [{current_arch}]: ").strip() or current_arch
        _set_toml_scalar(root / "agentcore.toml", "router.architecture", architecture)

    global_name = slugify(args.profile or name)
    HomeRegistry().register(global_name, root, profile.name, use=True)
    print(f"✓ Global profile: {global_name}")
    print(f"✓ Agent home: {agentcore_home()}")
    print("\nRun `agentcore` from anywhere to open this profile.")
    return 0

def _root(path: str) -> Path:
    return Path(path).expanduser().resolve()


def _config_and_state(path: str):
    root = _root(path)
    cfg = load_config(root)
    state = root / cfg.get("project", {}).get("state_dir", ".agentcore")
    keyring_id = cfg.get("vault", {}).get("keyring_id") or cfg.get("project", {}).get("name") or root.name
    return root, cfg, state, keyring_id


def cmd_vault_init(args: argparse.Namespace) -> int:
    root = _root(args.path)
    cfg_path = root / "agentcore.toml"
    if cfg_path.exists():
        _, cfg, state, keyring_id = _config_and_state(args.path)
    else:
        state = root / ".agentcore"
        keyring_id = args.keyring_id or root.name
    db = state / "vault.sqlite3"
    if db.exists() and not args.force:
        print(f"✓ Vault already exists: {db}")
        return 0
    key = AgentVault.generate_key()
    AgentVault.store_key_in_keyring(keyring_id, key)
    AgentVault(db, key=key, keyring_id=keyring_id)
    print("✓ Vault initialized")
    print(f"✓ Runtime key stored in OS keyring as: {keyring_id}")
    print("\nFERNET RECOVERY KEY — store offline, never in Git/.env/LLM:\n")
    print(key.decode())
    return 0


def _vault(path: str) -> AgentVault:
    _, _, state, keyring_id = _config_and_state(path)
    return AgentVault(state / "vault.sqlite3", keyring_id=keyring_id)


def cmd_vault_set(args: argparse.Namespace) -> int:
    vault = _vault(args.path)
    value = args.value
    if value is None:
        value = getpass(f"{args.name}: ")
    if not value:
        print("error: empty secret", file=sys.stderr)
        return 2
    vault.put(args.name, value)
    print(f"✓ Stored {args.name} as encrypted secret")
    return 0


def cmd_vault_list(args: argparse.Namespace) -> int:
    vault = _vault(args.path)
    refs = vault.list_refs()
    if not refs:
        print("No secrets stored.")
    else:
        for ref in refs:
            print(ref.name)
    return 0


def _check(label: str, fn) -> bool:
    try:
        detail = fn()
        suffix = f" — {detail}" if detail else ""
        print(f"✓ {label}{suffix}")
        return True
    except Exception as exc:
        print(f"✗ {label} — {exc}")
        return False


def _probe_playwright_chromium() -> str:
    if importlib.util.find_spec("playwright") is None:
        raise RuntimeError('not installed; pip install -e ".[browser]"')

    # The sync API owns an internal asyncio connection. On Python 3.13,
    # starting/stopping it inside `doctor` can leave a pending task during
    # interpreter shutdown. Probe Chromium in a disposable subprocess so
    # the main CLI process never inherits Playwright runtime state.
    probe = """
from pathlib import Path
from playwright.sync_api import sync_playwright

pw = sync_playwright().start()
try:
    executable = Path(pw.chromium.executable_path)
    if not executable.exists():
        raise SystemExit(2)
finally:
    pw.stop()
"""
    result = subprocess.run(
        [sys.executable, "-c", probe],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if result.returncode == 2:
        raise RuntimeError("Chromium missing; run `python -m playwright install chromium`")
    if result.returncode != 0:
        lines = (result.stderr or "Playwright probe failed").strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "Playwright probe failed")
    return "Chromium installed"


def cmd_doctor(args: argparse.Namespace) -> int:
    root, cfg, state, keyring_id = _config_and_state(args.path)
    ok = True
    ok &= _check("SDK", lambda: f"v{__version__}")
    ok &= _check("Project config", lambda: str(root / "agentcore.toml"))
    def check_agents():
        names = list_agents(root)
        if not names:
            raise RuntimeError("no named agents; run `agentcore agent create <name>`")
        selected = resolve_agent_name(root, None)
        profile = AgentProfile.load(root, selected)
        if not profile.system_prompt_path.exists():
            raise RuntimeError(f"missing system prompt for {selected}")
        status = PromptHistory(root, selected).status()
        suffix = "modified" if status["dirty"] else status["version"]
        return f"{selected} ({suffix})"
    ok &= _check("Agent profile", check_agents)

    def check_gitignore():
        path = root / ".gitignore"
        if not path.exists() or ".agentcore/" not in {line.strip() for line in path.read_text(encoding="utf-8").splitlines()}:
            raise RuntimeError(".agentcore/ is not ignored by Git")
        return ".agentcore/ protected"
    ok &= _check("Git secret boundary", check_gitignore)

    def check_memory():
        p = ProjectContext.open(root, state_dir=state)
        row = p.memory._db.execute("PRAGMA journal_mode").fetchone()
        return f"SQLite {str(row[0]).upper()}, session {p.session.id[:8]}"
    ok &= _check("Memory", check_memory)

    vault_obj: AgentVault | None = None
    try:
        vault_obj = AgentVault(state / "vault.sqlite3", keyring_id=keyring_id)
        print(f"✓ Vault — OS keyring {keyring_id}")
    except Exception as exc:
        print(f"✗ Vault — {exc}")
        ok = False

    if vault_obj:
        available = {r.name for r in vault_obj.list_refs()}
        for provider_name, provider in cfg.get("providers", {}).items():
            secret = provider.get("secret")
            if secret in available:
                print(f"✓ Provider {provider_name} — credential ref {secret}")
            else:
                print(f"✗ Provider {provider_name} — missing {secret}; run `agentcore vault set {secret}`")
                ok = False

    if cfg.get("features", {}).get("rag", True):
        ok &= _check("FAISS", lambda: importlib.util.find_spec("faiss") and "installed" or (_ for _ in ()).throw(RuntimeError("not installed")))
        ok &= _check("Sentence Transformers", lambda: importlib.util.find_spec("sentence_transformers") and "installed" or (_ for _ in ()).throw(RuntimeError("not installed")))
    if cfg.get("features", {}).get("playwright", True):
        ok &= _check("Playwright", _probe_playwright_chromium)

    if cfg.get("features", {}).get("mcp", True):
        ok &= _check("MCP", lambda: "enabled")
    print("\nAgent Core ready 😎" if ok else "\nAgent Core needs attention.")
    return 0 if ok else 1


def _resolve_runtime_target(path: str | None = None, *, agent: str | None = None, profile: str | None = None) -> tuple[Path, str | None]:
    if profile:
        selected = HomeRegistry().get(profile)
        return selected.project, agent or selected.agent
    if path:
        root = Path(path).expanduser().resolve()
        if (root / "agentcore.toml").exists():
            return root, agent
    cwd = Path.cwd().resolve()
    if (cwd / "agentcore.toml").exists():
        return cwd, agent
    selected = HomeRegistry().get(None)
    return selected.project, agent or selected.agent


def cmd_run(args: argparse.Namespace) -> int:
    root, agent_name = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    app = load_application(root, agent_name=agent_name, session_id=args.session, new_session=args.new_session)
    prompt = " ".join(args.prompt).strip() if args.prompt else ""
    if not prompt:
        prompt = input("agent> ").strip()
    if not prompt:
        return 0
    result = app.kernel.run(prompt)
    print(result)
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    root, agent_name = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    app = load_application(root, agent_name=agent_name, new_session=getattr(args, "new_session", False))
    label = app.agent_name or root.name
    print(f"Agent Core v{__version__} — {label}")
    print(f"project: {root}")
    print("/help for commands · Ctrl-D or /exit to leave\n")
    while True:
        try:
            prompt = input(f"{label}> ").strip()
        except EOFError:
            print()
            return 0
        if not prompt:
            continue
        if prompt in {"/exit", "/quit", "exit", "quit"}:
            return 0
        if prompt == "/help":
            print("/new  new session\n/profile  show active profile\n/exit  leave")
            continue
        if prompt == "/profile":
            print(f"agent={label} project={root}")
            continue
        if prompt == "/new":
            app = load_application(root, agent_name=agent_name, new_session=True)
            print(f"✓ new session {app.project.session.id[:8]}")
            continue
        try:
            print(app.kernel.run(prompt))
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
    return 0

def cmd_session_list(args: argparse.Namespace) -> int:
    root, cfg, state, _ = _config_and_state(args.path)
    project = ProjectContext.open(root, state_dir=state)
    rows = project.memory.list_sessions(project.project_id, include_children=args.children, limit=args.limit)
    for row in rows:
        marker = "*" if row["id"] == project.session.id else " "
        stamp = datetime.fromtimestamp(float(row["created_at"])).isoformat(timespec="seconds")
        print(f"{marker} {row['id']}  {stamp}")
    return 0


def cmd_memory_inspect(args: argparse.Namespace) -> int:
    root, _, state, _ = _config_and_state(args.path)
    project = ProjectContext.open(root, state_dir=state, session_id=args.session if args.session else None)
    rows = list(reversed(project.memory.recent(project.project_id, project.session.id, args.limit)))
    for row in rows:
        print(f"[{row['kind']}] {row['content']}")
    return 0


def cmd_tasks_list(args: argparse.Namespace) -> int:
    root, _, state, _ = _config_and_state(args.path)
    project = ProjectContext.open(root, state_dir=state)
    store = TaskStore(state / "tasks.sqlite3")
    rows = store.list(project_id=project.project_id, limit=args.limit)
    for row in rows:
        print(f"{row.id}  {row.status.value:<10}  {row.kind}")
    return 0


def _selected_agent(path: str, explicit: str | None = None) -> tuple[Path, str, AgentProfile]:
    root = _root(path)
    name = resolve_agent_name(root, explicit)
    return root, name, AgentProfile.load(root, name)


def _parse_value(value: str) -> Any:
    text = value.strip()
    for candidate in (text, text.lower()):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    return value


def cmd_agent_create(args: argparse.Namespace) -> int:
    root = _root(args.path)
    profile = create_agent(root, args.name, display_name=args.display_name, force=args.force)
    if args.use:
        set_project_default_agent(root, profile.name)
    print(f"✓ Agent created: {profile.name}")
    print(f"  config: {profile.path.relative_to(root)}")
    print(f"  prompt: {profile.system_prompt_path.relative_to(root)}")
    return 0


def cmd_agent_list(args: argparse.Namespace) -> int:
    root = _root(args.path)
    names = list_agents(root)
    if not names:
        print("No agents configured.")
        return 0
    try:
        default = resolve_agent_name(root, None)
    except Exception:
        default = None
    for name in names:
        marker = "*" if name == default else " "
        profile = AgentProfile.load(root, name)
        print(f"{marker} {name}  skills={len(profile.skills)} mcps={len(profile.mcps)} prompt={profile.prompt_version}")
    return 0


def cmd_agent_show(args: argparse.Namespace) -> int:
    root, name, profile = _selected_agent(args.path, args.agent or args.name)
    payload = {
        "name": profile.name,
        "display_name": profile.display_name,
        "system_prompt": str(profile.system_prompt_path.relative_to(root)),
        "prompt_version": profile.prompt_version,
        "skills": profile.skills,
        "mcps": profile.mcps,
        "spawn": profile.spawn,
        "config": profile.config,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_agent_use(args: argparse.Namespace) -> int:
    root = _root(args.path)
    profile = AgentProfile.load(root, args.name)
    set_project_default_agent(root, profile.name)
    print(f"✓ Default agent: {profile.name}")
    return 0


def cmd_agent_config_set(args: argparse.Namespace) -> int:
    _, name, profile = _selected_agent(args.path, args.agent)
    key = args.key.strip()
    value = _parse_value(args.value)
    if key in {"max_depth", "max_children", "max_concurrency"}:
        profile.spawn[key] = int(value)
    elif key.startswith("spawn."):
        spawn_key = key.split(".", 1)[1]
        if spawn_key not in {"max_depth", "max_children", "max_concurrency"}:
            raise ValueError(f"unknown spawn setting: {spawn_key}")
        profile.spawn[spawn_key] = int(value)
    elif key == "display_name":
        profile.display_name = str(value)
    else:
        profile.config[key] = value
    profile.save()
    print(f"✓ {name}: {key} = {value!r}")
    return 0


def cmd_agent_config_unset(args: argparse.Namespace) -> int:
    _, name, profile = _selected_agent(args.path, args.agent)
    key = args.key.strip()
    if key in profile.config:
        del profile.config[key]
        profile.save()
        print(f"✓ {name}: removed {key}")
    else:
        print(f"• {name}: {key} was not set")
    return 0


def cmd_prompt_path(args: argparse.Namespace) -> int:
    root, _, profile = _selected_agent(args.path, args.agent)
    print(profile.system_prompt_path.relative_to(root))
    return 0


def cmd_prompt_status(args: argparse.Namespace) -> int:
    _, name, _ = _selected_agent(args.path, args.agent)
    status = PromptHistory(args.path, name).status()
    marker = "modified" if status["dirty"] else "clean"
    print(f"{name}: {status['version']} ({marker})")
    return 0


def cmd_prompt_version(args: argparse.Namespace) -> int:
    _, name, _ = _selected_agent(args.path, args.agent)
    version, created = PromptHistory(args.path, name).version(args.message or "", force=args.force)
    print(f"✓ {name}: {'created' if created else 'unchanged'} {version}")
    return 0


def cmd_prompt_list(args: argparse.Namespace) -> int:
    _, name, _ = _selected_agent(args.path, args.agent)
    history = PromptHistory(args.path, name)
    current = AgentProfile.load(args.path, name).prompt_version
    for item in history.versions():
        marker = "*" if item["version"] == current else " "
        print(f"{marker} {item['version']}  {item.get('created_at', '')}  {item.get('message', '')}")
    return 0


def cmd_prompt_show(args: argparse.Namespace) -> int:
    _, name, _ = _selected_agent(args.path, args.agent)
    print(PromptHistory(args.path, name).show(args.version), end="")
    return 0


def cmd_prompt_checkout(args: argparse.Namespace) -> int:
    _, name, _ = _selected_agent(args.path, args.agent)
    version = PromptHistory(args.path, name).checkout(args.version)
    print(f"✓ {name}: AGENT.md restored from {version}")
    return 0


def _skill_binding(name: str, version: str | None) -> str:
    return f"{name}@{version}" if version else name


def cmd_skill_add(args: argparse.Namespace) -> int:
    root, agent_name, profile = _selected_agent(args.path, args.agent)
    name = slugify(args.name)
    registry = SkillRegistry(root / "skills")
    version = args.version or "v001"
    target_dir = root / "skills" / name
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{version}.yaml"
    if args.file:
        source = Path(args.file).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(source)
        if target.exists() and not args.force:
            raise FileExistsError(f"{target} exists; pass --force to replace")
        shutil.copyfile(source, target)
    elif not registry.exists(name, version):
        target.write_text(
            "name: " + json.dumps(name, ensure_ascii=False) + "\n"
            + "version: " + json.dumps(version, ensure_ascii=False) + "\n"
            + "description: " + json.dumps(args.description or "", ensure_ascii=False) + "\n"
            + "instructions: |\n  Add skill instructions here.\nmetadata: {}\n",
            encoding="utf-8",
        )
    binding = _skill_binding(name, args.version)
    if binding not in profile.skills:
        # Avoid simultaneously binding `name` and `name@version` unless explicitly intended.
        profile.skills = [v for v in profile.skills if v.split("@", 1)[0] != name]
        profile.skills.append(binding)
        profile.skills.sort()
        profile.save()
    print(f"✓ {agent_name}: skill + {binding}")
    print(f"  {target.relative_to(root)}")
    return 0


def cmd_skill_remove(args: argparse.Namespace) -> int:
    _, agent_name, profile = _selected_agent(args.path, args.agent)
    name = slugify(args.name)
    before = len(profile.skills)
    profile.skills = [v for v in profile.skills if v.split("@", 1)[0] != name]
    profile.save()
    print(f"✓ {agent_name}: skill - {name}" if len(profile.skills) < before else f"• {agent_name}: skill {name} was not attached")
    return 0


def cmd_skill_list(args: argparse.Namespace) -> int:
    root, agent_name, profile = _selected_agent(args.path, args.agent)
    registry = SkillRegistry(root / "skills")
    if not profile.skills:
        print(f"{agent_name}: no skills attached")
        return 0
    for ref in profile.skills:
        name, _, version = ref.partition("@")
        ok = registry.exists(name, version or "latest")
        print(f"{'✓' if ok else '✗'} {ref}")
    return 0


def cmd_skill_show(args: argparse.Namespace) -> int:
    root = _root(args.path)
    skill = SkillRegistry(root / "skills").load(slugify(args.name), args.version or "latest")
    print(json.dumps({"name": skill.name, "version": skill.version, "description": skill.description, "instructions": skill.instructions, "metadata": skill.metadata}, indent=2, ensure_ascii=False))
    return 0


def cmd_mcp_add(args: argparse.Namespace) -> int:
    root, agent_name, profile = _selected_agent(args.path, args.agent)
    cfg = load_config(root)
    servers = load_mcp_servers(root, legacy=cfg.get("mcp", {}).get("servers", {}))
    name = slugify(args.name)
    server: dict[str, Any] = {"transport": args.transport}
    if args.command:
        server["command"] = args.command
    if args.arg:
        server["args"] = list(args.arg)
    if args.url:
        server["url"] = args.url
    if args.secret_ref:
        server["secret_refs"] = list(args.secret_ref)
    if args.transport == "stdio" and not args.command:
        raise ValueError("stdio MCP requires --command")
    if args.transport != "stdio" and not args.url:
        raise ValueError(f"{args.transport} MCP requires --url")
    servers[name] = server
    save_mcp_servers(root, servers)
    if name not in profile.mcps:
        profile.mcps.append(name)
        profile.mcps.sort()
        profile.save()
    print(f"✓ {agent_name}: MCP + {name} ({args.transport})")
    return 0


def cmd_mcp_remove(args: argparse.Namespace) -> int:
    root, agent_name, profile = _selected_agent(args.path, args.agent)
    name = slugify(args.name)
    profile.mcps = [v for v in profile.mcps if v != name]
    profile.save()
    if args.purge:
        cfg = load_config(root)
        servers = load_mcp_servers(root, legacy=cfg.get("mcp", {}).get("servers", {}))
        servers.pop(name, None)
        save_mcp_servers(root, servers)
    print(f"✓ {agent_name}: MCP - {name}" + (" (definition purged)" if args.purge else ""))
    return 0


def cmd_mcp_list(args: argparse.Namespace) -> int:
    root, agent_name, profile = _selected_agent(args.path, args.agent)
    cfg = load_config(root)
    servers = load_mcp_servers(root, legacy=cfg.get("mcp", {}).get("servers", {}))
    if not profile.mcps:
        print(f"{agent_name}: no MCP servers attached")
        return 0
    for name in profile.mcps:
        server = servers.get(name)
        if server is None:
            print(f"✗ {name}  missing definition")
        else:
            print(f"✓ {name}  {server.get('transport', 'stdio')}")
    return 0

def _looks_text(path: Path) -> bool:
    if path.suffix.lower() in {".md", ".txt", ".rst", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".csv", ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".sh"}:
        return True
    try:
        sample = path.read_bytes()[:2048]
        return b"\x00" not in sample
    except OSError:
        return False


def cmd_rag_index(args: argparse.Namespace) -> int:
    root, cfg, state, _ = _config_and_state(args.project)
    source = (root / args.source).resolve() if not Path(args.source).is_absolute() else Path(args.source).resolve()
    if not source.exists():
        raise FileNotFoundError(source)
    rag_cfg = cfg.get("rag", {})
    rag = RagEngine(state / "rag", model_name=rag_cfg.get("model", "sentence-transformers/all-MiniLM-L6-v2"))
    files = [source] if source.is_file() else [p for p in source.rglob("*") if p.is_file()]
    indexed = 0
    skipped = 0
    for path in files:
        try:
            rel = path.relative_to(root)
        except ValueError:
            rel = path
        if ".agentcore" in path.parts or ".git" in path.parts or path.stat().st_size > args.max_bytes or not _looks_text(path):
            skipped += 1
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            skipped += 1
            continue
        if not text:
            skipped += 1
            continue
        # Generic overlapping character chunks: domain specialists may replace this policy.
        chunk_size = max(512, int(args.chunk_size))
        overlap = min(max(0, int(args.overlap)), chunk_size // 2)
        step = chunk_size - overlap
        for i, start in enumerate(range(0, len(text), step)):
            chunk = text[start:start + chunk_size]
            if not chunk.strip():
                continue
            doc_id = f"file:{rel}:{i}"
            rag.add(doc_id, chunk, {"source": str(rel), "chunk": i})
            indexed += 1
    rag.persist()
    print(f"✓ Indexed {indexed} chunk(s); skipped {skipped} file(s)")
    return 0


def cmd_new_specialist(args: argparse.Namespace) -> int:
    root = _root(args.path)
    name = slugify(args.name)
    pkg = package_name(name)
    target = root / "specialists" / pkg
    target.mkdir(parents=True, exist_ok=True)
    _write(target / "__init__.py", f"from .specialist import build_agent\n", force=args.force)
    _write(target / "specialist.py", '''from agentcore import load_application\n\n\ndef build_agent(root=\".\"):\n    \"\"\"Compose this specialist on top of the domain-neutral Agent Core SDK.\"\"\"\n    return load_application(root).kernel\n''', force=args.force)
    _write(target / "README.md", f"# {name}\n\nAdd specialist prompts, skills, tools and MCP integrations here.\n", force=args.force)
    print(f"✓ Specialist scaffolded: {target.relative_to(root)}")
    return 0



def _profile_from_args(args: argparse.Namespace) -> tuple[Path, str, AgentProfile]:
    root, requested_agent = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    name = resolve_agent_name(root, requested_agent)
    return root, name, AgentProfile.load(root, name)


def cmd_profile_list(args: argparse.Namespace) -> int:
    registry = HomeRegistry()
    current = registry.current_name
    profiles = registry.list()
    if not profiles:
        print("No global profiles. Run `agentcore setup`.")
        return 0
    for item in profiles:
        marker = "*" if item.name == current else " "
        print(f"{marker} {item.name}  agent={item.agent}  project={item.project}")
    return 0


def cmd_profile_add(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    if not (project / "agentcore.toml").exists():
        raise FileNotFoundError(f"{project}/agentcore.toml not found")
    agent = args.agent or resolve_agent_name(project, None)
    AgentProfile.load(project, agent)
    item = HomeRegistry().register(slugify(args.name), project, agent, use=args.use)
    print(f"✓ profile {item.name}: {item.agent} @ {item.project}")
    return 0


def cmd_profile_use(args: argparse.Namespace) -> int:
    item = HomeRegistry().use(slugify(args.name))
    print(f"✓ current profile: {item.name} ({item.agent} @ {item.project})")
    return 0


def cmd_profile_show(args: argparse.Namespace) -> int:
    item = HomeRegistry().get(args.name)
    print(json.dumps({"name": item.name, "agent": item.agent, "project": str(item.project)}, indent=2))
    return 0


def cmd_profile_remove(args: argparse.Namespace) -> int:
    existed = HomeRegistry().remove(slugify(args.name))
    print(f"✓ removed profile {args.name}" if existed else f"• profile {args.name} was not registered")
    return 0


def _config_root(args: argparse.Namespace) -> Path:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    return root


def _get_dotted(raw: Any, dotted: str) -> Any:
    value = raw
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            raise KeyError(dotted)
        value = value[part]
    return value


def cmd_config_show(args: argparse.Namespace) -> int:
    root = _config_root(args)
    print(json.dumps(load_config(root), indent=2, ensure_ascii=False))
    return 0


def cmd_config_path(args: argparse.Namespace) -> int:
    root = _config_root(args)
    print(root / "agentcore.toml")
    return 0


def cmd_config_home(args: argparse.Namespace) -> int:
    print(agentcore_home())
    return 0


def cmd_config_get(args: argparse.Namespace) -> int:
    root = _config_root(args)
    value = _get_dotted(load_config(root), args.key)
    if isinstance(value, (dict, list)):
        print(json.dumps(value, indent=2, ensure_ascii=False))
    else:
        print(value)
    return 0


def cmd_config_set(args: argparse.Namespace) -> int:
    root = _config_root(args)
    value = _parse_value(args.value)
    _set_toml_scalar(root / "agentcore.toml", args.key, value)
    print(f"✓ {args.key} = {value!r}")
    return 0


def cmd_model_show(args: argparse.Namespace) -> int:
    root = _config_root(args)
    cfg = load_config(root)
    routes = cfg.get("router", {})
    providers = cfg.get("providers", {})
    for route in ("runtime", "research", "summarize", "architecture"):
        provider = routes.get(route)
        model = providers.get(provider, {}).get("model", "?")
        print(f"{route:<13} {provider:<12} {model}")
    return 0


def cmd_model_set(args: argparse.Namespace) -> int:
    root = _config_root(args)
    cfg = load_config(root)
    if args.provider not in cfg.get("providers", {}):
        raise KeyError(f"provider {args.provider!r} is not defined")
    if args.route not in {"runtime", "research", "summarize", "architecture"}:
        raise ValueError("route must be runtime, research, summarize, or architecture")
    _set_toml_scalar(root / "agentcore.toml", f"router.{args.route}", args.provider)
    print(f"✓ {args.route} → {args.provider}")
    return 0


def _render_skill_markdown(skill) -> str:
    meta = ["---", f"name: {skill.name}", f"version: {skill.version}"]
    if skill.description:
        meta.append("description: " + json.dumps(skill.description, ensure_ascii=False))
    meta.append("---")
    return "\n".join(meta) + "\n\n" + skill.instructions.strip() + "\n"


def cmd_skills_list(args: argparse.Namespace) -> int:
    root, _, profile = _profile_from_args(args)
    roots = [
        ("agent", profile.directory / "skills"),
        ("project", root / "skills"),
        ("global", agentcore_home() / "skills"),
    ]
    found = False
    seen: set[tuple[str, str]] = set()
    for scope, directory in roots:
        registry = SkillRegistry(directory)
        for name in registry.list_names():
            skill = registry.load(name)
            key = (scope, name)
            if key in seen:
                continue
            seen.add(key)
            found = True
            print(f"{scope:<8} {name:<24} {skill.description[:72]}")
    if not found:
        print("No skills discovered. Add agents/<name>/skills/<skill>/SKILL.md or run `agentcore skills install`. ")
    return 0


def cmd_skills_search(args: argparse.Namespace) -> int:
    root, _, profile = _profile_from_args(args)
    registry = SkillRegistry([profile.directory / "skills", root / "skills", agentcore_home() / "skills"])
    results = registry.search(args.query)
    for skill in results:
        print(f"{skill.name:<24} {skill.description[:90]}")
    if not results:
        print("No matching skills.")
    return 0


def cmd_skills_install(args: argparse.Namespace) -> int:
    root, agent_name, profile = _profile_from_args(args)
    source = Path(args.source).expanduser()
    target_root = agentcore_home() / "skills" if args.global_install else profile.directory / "skills"
    target_root.mkdir(parents=True, exist_ok=True)
    if source.exists():
        source = source.resolve()
        if source.is_dir():
            skill_file = source / "SKILL.md"
            if not skill_file.exists():
                raise FileNotFoundError(f"{source}/SKILL.md not found")
            name = slugify(args.name or source.name)
            target = target_root / name
            if target.exists() and not args.force:
                raise FileExistsError(f"{target} exists; pass --force")
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
        else:
            name = slugify(args.name or (source.parent.name if source.name == "SKILL.md" else source.stem))
            target = target_root / name
            target.mkdir(parents=True, exist_ok=True)
            dest = target / "SKILL.md"
            if dest.exists() and not args.force:
                raise FileExistsError(f"{dest} exists; pass --force")
            shutil.copyfile(source, dest)
    else:
        name = slugify(args.name or args.source)
        registry = SkillRegistry([root / "skills", agentcore_home() / "skills"])
        skill = registry.load(name)
        target = target_root / name
        target.mkdir(parents=True, exist_ok=True)
        dest = target / "SKILL.md"
        if dest.exists() and not args.force:
            raise FileExistsError(f"{dest} exists; pass --force")
        dest.write_text(_render_skill_markdown(skill), encoding="utf-8")
    scope = "global" if args.global_install else f"agent:{agent_name}"
    print(f"✓ installed skill {name} ({scope})")
    return 0


def cmd_skills_remove(args: argparse.Namespace) -> int:
    _, agent_name, profile = _profile_from_args(args)
    target_root = agentcore_home() / "skills" if args.global_install else profile.directory / "skills"
    target = target_root / slugify(args.name)
    if target.exists():
        shutil.rmtree(target)
        print(f"✓ removed {args.name} from {'global' if args.global_install else agent_name}")
    else:
        print(f"• skill {args.name} was not installed there")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    print(f"Agent Core v{__version__}")
    print("Automatic network update is intentionally disabled until the public release channel is configured.")
    print("For now: install the newer package/checkout with pip or rerun install.sh from the new release.")
    return 0


def _control_from_args(args: argparse.Namespace) -> AgentControlPlane:
    root, agent_name = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    return AgentControlPlane(root, agent_name=agent_name)


def cmd_calibrate_inspect(args: argparse.Namespace) -> int:
    payload = _control_from_args(args).inspect(memory_samples=args.memory_samples)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_calibrate_list(args: argparse.Namespace) -> int:
    for item in _control_from_args(args).proposals(limit=args.limit):
        print(f"{item['id']}  {item['status']:<11}  {item['title']}")
    return 0


def cmd_calibrate_show(args: argparse.Namespace) -> int:
    print(json.dumps(_control_from_args(args).proposal(args.proposal_id), indent=2, ensure_ascii=False, default=str))
    return 0


def _load_changes_arg(args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.changes_file:
        raw = json.loads(Path(args.changes_file).expanduser().read_text(encoding="utf-8"))
    elif args.changes:
        raw = json.loads(args.changes)
    else:
        raise ValueError("pass --changes JSON or --changes-file path")
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise ValueError("changes must be a JSON array of objects")
    return raw


def cmd_calibrate_propose(args: argparse.Namespace) -> int:
    control = _control_from_args(args)
    proposal = control.propose(title=args.title, rationale=args.rationale or "", changes=_load_changes_arg(args))
    print(f"✓ proposal {proposal.id} ({proposal.status.value})")
    print(f"Next: agentcore calibrate evaluate {proposal.id}")
    return 0


def cmd_calibrate_evaluate(args: argparse.Namespace) -> int:
    report = _control_from_args(args).evaluate(args.proposal_id)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\nHuman approval required: agentcore calibrate approve {args.proposal_id}")
    return 0


def cmd_calibrate_approve(args: argparse.Namespace) -> int:
    proposal = _control_from_args(args).approve(args.proposal_id, approved_by=args.by or "local-operator")
    print(f"✓ approved {proposal.id} by {proposal.approved_by}")
    print(f"Next: agentcore calibrate commit {proposal.id}")
    return 0


def cmd_calibrate_reject(args: argparse.Namespace) -> int:
    proposal = _control_from_args(args).reject(args.proposal_id)
    print(f"✓ rejected {proposal.id}")
    return 0


def cmd_calibrate_commit(args: argparse.Namespace) -> int:
    result = _control_from_args(args).commit(args.proposal_id)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def cmd_calibrate_rollback(args: argparse.Namespace) -> int:
    result = _control_from_args(args).rollback(args.commit_id, approved_by=args.by or "local-operator")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def cmd_control_serve(args: argparse.Namespace) -> int:
    root, agent_name = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    host = args.host
    if args.transport == "streamable-http" and host not in {"127.0.0.1", "localhost", "::1"} and not args.allow_remote_unauthenticated:
        raise ValueError(
            "refusing unauthenticated non-loopback MCP bind; keep --host 127.0.0.1 or explicitly pass "
            "--allow-remote-unauthenticated behind your own authenticated proxy"
        )
    if args.allow_client_writes:
        print("! MCP client writes enabled. Only use with a host/client that guarantees user confirmation.", file=sys.stderr)
    if args.transport == "streamable-http":
        print(f"AgentCore Control MCP: http://{host}:{args.port}/mcp", file=sys.stderr)
    serve_control_mcp(
        root,
        agent_name=agent_name,
        transport=args.transport,
        host=host,
        port=args.port,
        allow_client_writes=args.allow_client_writes,
    )
    return 0


def cmd_control_info(args: argparse.Namespace) -> int:
    root, agent_name = _resolve_runtime_target(
        getattr(args, "path", None),
        agent=getattr(args, "agent", None),
        profile=getattr(args, "profile", None),
    )
    print(f"project: {root}")
    print(f"agent: {agent_name or resolve_agent_name(root, None)}")
    print("default MCP mode: observe/propose/evaluate only")
    print("local HTTP endpoint: http://127.0.0.1:8765/mcp")
    print("Claude Code example: claude mcp add --transport http agentcore http://127.0.0.1:8765/mcp")
    print("For remote ChatGPT/Claude access, publish behind authenticated HTTPS; do not expose the local unauthenticated server directly.")
    return 0



def cmd_serve(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(
        getattr(args, "path", None),
        profile=getattr(args, "profile", None),
    )
    key_path = root / ".agentcore" / "gateway.key"
    ensure_gateway_key(root)
    print(f"AgentCore Gateway: http://{args.host}:{args.port}/v1", file=sys.stderr)
    print(f"API key stored locally at: {key_path}", file=sys.stderr)
    serve_gateway(root, host=args.host, port=args.port, control_port=args.control_port)
    return 0


def cmd_executor_serve(args: argparse.Namespace) -> int:
    print(f"AgentCore Executor: http://{args.host}:{args.port}", file=sys.stderr)
    serve_executor(host=args.host, port=args.port)
    return 0


def cmd_gateway_key(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    path = root / ".agentcore" / "gateway.key"
    if args.rotate and path.exists():
        path.unlink()
    key = ensure_gateway_key(root)
    print(path if path.exists() else "AGENTCORE_GATEWAY_KEY")
    if args.show:
        print(key)
    else:
        print("Use --show only when configuring a trusted local UI/client.")
    return 0


def cmd_ui_up(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    payload = ui_up(
        root,
        web_port=args.web_port,
        gateway_port=args.gateway_port,
        control_port=args.control_port,
        pull=args.pull,
        allow_client_writes=args.allow_client_writes,
    )
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    print("\nOpen the WebUI URL above. AgentCore agents should appear in the model selector.")
    print("To administer agents by chat, add the Control MCP once in Admin Settings -> External Tools.")
    if args.allow_client_writes:
        print("! Control MCP write tools are enabled; only approve tool calls you intend to apply.")
    return 0


def cmd_ui_down(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    print(json.dumps(ui_down(root), indent=2, ensure_ascii=False))
    return 0


def cmd_ui_status(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    print(json.dumps(ui_status(root), indent=2, ensure_ascii=False))
    return 0


def cmd_ui_info(args: argparse.Namespace) -> int:
    root, _ = _resolve_runtime_target(getattr(args, "path", None), profile=getattr(args, "profile", None))
    payload = ui_status(root)
    print(f"Open WebUI: {payload['web_url']}")
    print(f"AgentCore models: {payload['gateway_url']}")
    print(f"Control MCP (from Open WebUI container): {payload['control_mcp_url_for_openwebui']}")
    print("Open WebUI: Admin Settings -> External Tools -> + -> MCP (Streamable HTTP)")
    print("For chat-driven create/rename/delete/apply, start with `agentcore ui up --allow-client-writes`.")
    return 0

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentcore", description="Agent Core — composable agent runtime and SDK")
    p.add_argument("--version", action="version", version=f"agentcore {__version__}")
    p.add_argument("-p", "--profile", help="Global profile from ~/.agentcore")
    sub = p.add_subparsers(dest="command", required=False)

    sp = sub.add_parser("setup", help="Interactive one-command setup; registers a global profile")
    sp.add_argument("name", nargs="?")
    sp.add_argument("--path", default=".")
    sp.add_argument("--display-name")
    sp.add_argument("--keyring-id")
    sp.add_argument("--profile", dest="profile", help="Friendly global profile name")
    sp.add_argument("--non-interactive", action="store_true")
    sp.set_defaults(func=cmd_setup)

    sp = sub.add_parser("init", help="Scaffold or migrate an Agent Core project")
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("--name")
    sp.add_argument("--display-name")
    sp.add_argument("--keyring-id")
    sp.add_argument("--non-interactive", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("doctor", help="Validate local Agent Core setup")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("run", help="Run one agent turn")
    sp.add_argument("prompt", nargs="*")
    sp.add_argument("--path", default=".")
    sp.add_argument("--agent")
    sp.add_argument("--session")
    sp.add_argument("--new-session", action="store_true")
    sp.set_defaults(func=cmd_run)

    agent = sub.add_parser("agent", help="Create and configure named agents").add_subparsers(dest="agent_cmd", required=True)
    sp = agent.add_parser("create", help="Create a named agent profile")
    sp.add_argument("name")
    sp.add_argument("--display-name")
    sp.add_argument("--path", default=".")
    sp.add_argument("--use", action="store_true", help="Make it the project default")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_agent_create)
    sp = agent.add_parser("list", help="List agents")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_agent_list)
    sp = agent.add_parser("show", help="Show effective agent configuration")
    sp.add_argument("name", nargs="?")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_agent_show)
    sp = agent.add_parser("use", help="Select the default agent")
    sp.add_argument("name")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_agent_use)
    config = agent.add_parser("config", help="Edit per-agent config").add_subparsers(dest="agent_config_cmd", required=True)
    sp = config.add_parser("set")
    sp.add_argument("key")
    sp.add_argument("value")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_agent_config_set)
    sp = config.add_parser("unset")
    sp.add_argument("key")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_agent_config_unset)

    prompt = sub.add_parser("prompt", help="Manage the versioned AGENT.md of an agent").add_subparsers(dest="prompt_cmd", required=True)
    sp = prompt.add_parser("path", help="Print the editable system prompt path")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_prompt_path)
    sp = prompt.add_parser("status", help="Check whether AGENT.md changed since its last version")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_prompt_status)
    sp = prompt.add_parser("version", help="Snapshot the current AGENT.md as the next version")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("-m", "--message")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_prompt_version)
    sp = prompt.add_parser("list", help="List system prompt versions")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_prompt_list)
    sp = prompt.add_parser("show", help="Print current or versioned system prompt")
    sp.add_argument("version", nargs="?", default="current")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_prompt_show)
    sp = prompt.add_parser("checkout", help="Restore AGENT.md from a prompt version")
    sp.add_argument("version")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_prompt_checkout)

    skill = sub.add_parser("skill", help="Attach, detach and inspect agent skills").add_subparsers(dest="skill_cmd", required=True)
    sp = skill.add_parser("add")
    sp.add_argument("name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("--file")
    sp.add_argument("--version")
    sp.add_argument("--description")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_skill_add)
    sp = skill.add_parser("remove")
    sp.add_argument("name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_skill_remove)
    sp = skill.add_parser("list")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_skill_list)
    sp = skill.add_parser("show")
    sp.add_argument("name")
    sp.add_argument("--version")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_skill_show)

    profile = sub.add_parser("profile", help="Manage global project/agent shortcuts").add_subparsers(dest="profile_cmd", required=True)
    sp = profile.add_parser("list")
    sp.set_defaults(func=cmd_profile_list)
    sp = profile.add_parser("add")
    sp.add_argument("name")
    sp.add_argument("--project", default=".")
    sp.add_argument("--agent")
    sp.add_argument("--use", action="store_true")
    sp.set_defaults(func=cmd_profile_add)
    sp = profile.add_parser("use")
    sp.add_argument("name")
    sp.set_defaults(func=cmd_profile_use)
    sp = profile.add_parser("show")
    sp.add_argument("name", nargs="?")
    sp.set_defaults(func=cmd_profile_show)
    sp = profile.add_parser("remove")
    sp.add_argument("name")
    sp.set_defaults(func=cmd_profile_remove)

    config = sub.add_parser("config", help="Inspect/edit project configuration").add_subparsers(dest="config_cmd", required=True)
    sp = config.add_parser("show")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_config_show)
    sp = config.add_parser("path")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_config_path)
    sp = config.add_parser("home")
    sp.set_defaults(func=cmd_config_home)
    sp = config.add_parser("get")
    sp.add_argument("key")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_config_get)
    sp = config.add_parser("set")
    sp.add_argument("key")
    sp.add_argument("value")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_config_set)

    model_parser = sub.add_parser("model", help="Show or change semantic model routes")
    model_parser.add_argument("--path")
    model_parser.set_defaults(func=cmd_model_show, path=None)
    model = model_parser.add_subparsers(dest="model_cmd", required=False)
    sp = model.add_parser("show")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_model_show)
    sp = model.add_parser("set")
    sp.add_argument("route", choices=["runtime", "research", "summarize", "architecture"])
    sp.add_argument("provider")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_model_set)

    skills = sub.add_parser("skills", help="Zero-registration SKILL.md discovery and installation").add_subparsers(dest="skills_cmd", required=True)
    sp = skills.add_parser("list")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_skills_list)
    sp = skills.add_parser("search")
    sp.add_argument("query")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_skills_search)
    sp = skills.add_parser("install", aliases=["add"])
    sp.add_argument("source", help="Local SKILL.md/directory or discovered skill name")
    sp.add_argument("--name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("--global", dest="global_install", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_skills_install)
    sp = skills.add_parser("remove")
    sp.add_argument("name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("--global", dest="global_install", action="store_true")
    sp.set_defaults(func=cmd_skills_remove)

    vault = sub.add_parser("vault", help="Manage encrypted agent credentials").add_subparsers(dest="vault_cmd", required=True)
    sp = vault.add_parser("init")
    sp.add_argument("--path", default=".")
    sp.add_argument("--keyring-id")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_vault_init)
    sp = vault.add_parser("set")
    sp.add_argument("name")
    sp.add_argument("--value", help=argparse.SUPPRESS)
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_vault_set)
    sp = vault.add_parser("list")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_vault_list)

    session = sub.add_parser("session", help="Inspect sessions").add_subparsers(dest="session_cmd", required=True)
    sp = session.add_parser("list")
    sp.add_argument("--path", default=".")
    sp.add_argument("--children", action="store_true")
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_session_list)

    memory = sub.add_parser("memory", help="Inspect memory").add_subparsers(dest="memory_cmd", required=True)
    sp = memory.add_parser("inspect")
    sp.add_argument("--path", default=".")
    sp.add_argument("--session")
    sp.add_argument("--limit", type=int, default=30)
    sp.set_defaults(func=cmd_memory_inspect)

    tasks = sub.add_parser("tasks", help="Inspect background tasks").add_subparsers(dest="tasks_cmd", required=True)
    sp = tasks.add_parser("list")
    sp.add_argument("--path", default=".")
    sp.add_argument("--limit", type=int, default=50)
    sp.set_defaults(func=cmd_tasks_list)

    mcp = sub.add_parser("mcp", help="Register and attach MCP servers").add_subparsers(dest="mcp_cmd", required=True)
    sp = mcp.add_parser("add")
    sp.add_argument("name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("--transport", choices=["stdio", "http", "sse"], default="stdio")
    sp.add_argument("--command")
    sp.add_argument("--arg", action="append", default=[])
    sp.add_argument("--url")
    sp.add_argument("--secret-ref", action="append", default=[])
    sp.set_defaults(func=cmd_mcp_add)
    sp = mcp.add_parser("remove")
    sp.add_argument("name")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.add_argument("--purge", action="store_true", help="Also delete the shared MCP definition")
    sp.set_defaults(func=cmd_mcp_remove)
    sp = mcp.add_parser("list")
    sp.add_argument("--agent")
    sp.add_argument("--path", default=".")
    sp.set_defaults(func=cmd_mcp_list)

    rag = sub.add_parser("rag", help="Manage generic project retrieval index").add_subparsers(dest="rag_cmd", required=True)
    sp = rag.add_parser("index")
    sp.add_argument("source", nargs="?", default=".")
    sp.add_argument("--project", default=".")
    sp.add_argument("--max-bytes", type=int, default=1_000_000)
    sp.add_argument("--chunk-size", type=int, default=6000)
    sp.add_argument("--overlap", type=int, default=500)
    sp.set_defaults(func=cmd_rag_index)

    calibrate = sub.add_parser("calibrate", help="Inspect, propose, evaluate, approve and rollback agent calibration").add_subparsers(dest="calibrate_cmd", required=True)
    sp = calibrate.add_parser("inspect", help="Print a redacted calibration snapshot")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.add_argument("--memory-samples", type=int, default=0)
    sp.set_defaults(func=cmd_calibrate_inspect)
    sp = calibrate.add_parser("list", help="List calibration proposals")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_calibrate_list)
    sp = calibrate.add_parser("show", help="Show one calibration proposal")
    sp.add_argument("proposal_id")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_show)
    sp = calibrate.add_parser("propose", help="Create a durable calibration proposal from JSON changes")
    sp.add_argument("--title", required=True)
    sp.add_argument("--rationale")
    sp.add_argument("--changes")
    sp.add_argument("--changes-file")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_propose)
    sp = calibrate.add_parser("evaluate", help="Dry-run a proposal and show risk/diffs")
    sp.add_argument("proposal_id")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_evaluate)
    sp = calibrate.add_parser("approve", help="Record explicit human approval")
    sp.add_argument("proposal_id")
    sp.add_argument("--by", default="local-operator")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_approve)
    sp = calibrate.add_parser("reject", help="Reject a pending/evaluated proposal")
    sp.add_argument("proposal_id")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_reject)
    sp = calibrate.add_parser("commit", help="Apply an approved proposal and save rollback snapshot")
    sp.add_argument("proposal_id")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_commit)
    sp = calibrate.add_parser("rollback", help="Restore a prior calibration commit")
    sp.add_argument("commit_id")
    sp.add_argument("--by", default="local-operator")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_calibrate_rollback)

    control = sub.add_parser("control", help="Run the administrative AgentCore Control MCP").add_subparsers(dest="control_cmd", required=True)
    sp = control.add_parser("serve", help="Serve the control plane over stdio or Streamable HTTP")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--allow-client-writes", action="store_true", help="Expose approve/commit/rollback MCP tools; requires trusted client confirmations")
    sp.add_argument("--allow-remote-unauthenticated", action="store_true", help="Dangerous: allow non-loopback bind; use only behind authenticated proxy")
    sp.set_defaults(func=cmd_control_serve)
    sp = control.add_parser("info", help="Show control MCP connection guidance")
    sp.add_argument("--path")
    sp.add_argument("--agent")
    sp.set_defaults(func=cmd_control_info)

    sp = sub.add_parser("serve", help="Serve AgentCore as an OpenAI-compatible API for visual UIs")
    sp.add_argument("--path")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8787)
    sp.add_argument("--control-port", type=int, default=8765)
    sp.set_defaults(func=cmd_serve)

    executor = sub.add_parser("executor", help="Run stateless remote execution workers").add_subparsers(dest="executor_cmd", required=True)
    sp = executor.add_parser("serve", help="Serve a stateless AgentCore execution worker")
    sp.add_argument("--host", default="0.0.0.0")
    sp.add_argument("--port", type=int, default=8790)
    sp.set_defaults(func=cmd_executor_serve)

    gateway = sub.add_parser("gateway", help="Manage the local OpenAI-compatible gateway").add_subparsers(dest="gateway_cmd", required=True)
    sp = gateway.add_parser("key", help="Create/show/rotate the local UI gateway API key")
    sp.add_argument("--path")
    sp.add_argument("--rotate", action="store_true")
    sp.add_argument("--show", action="store_true")
    sp.set_defaults(func=cmd_gateway_key)

    ui = sub.add_parser("ui", help="Run Open WebUI against AgentCore").add_subparsers(dest="ui_cmd", required=True)
    sp = ui.add_parser("up", help="Start AgentCore gateway, Control MCP and Open WebUI")
    sp.add_argument("--path")
    sp.add_argument("--web-port", type=int, default=3000)
    sp.add_argument("--gateway-port", type=int, default=8787)
    sp.add_argument("--control-port", type=int, default=8765)
    sp.add_argument("--pull", action="store_true", help="Pull the configured Open WebUI image first")
    sp.add_argument("--allow-client-writes", action="store_true", help="Allow explicitly confirmed MCP write tools for agent creation/calibration")
    sp.set_defaults(func=cmd_ui_up)
    sp = ui.add_parser("down", help="Stop the managed Open WebUI and AgentCore UI services")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_ui_down)
    sp = ui.add_parser("status", help="Show managed visual stack status")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_ui_status)
    sp = ui.add_parser("info", help="Show URLs and one-time Open WebUI Control MCP setup")
    sp.add_argument("--path")
    sp.set_defaults(func=cmd_ui_info)

    sp = sub.add_parser("update", help="Show safe update guidance for the current distribution")
    sp.set_defaults(func=cmd_update)

    new = sub.add_parser("new", help="Create composable extensions").add_subparsers(dest="new_cmd", required=True)
    sp = new.add_parser("specialist")
    sp.add_argument("name")
    sp.add_argument("--path", default=".")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_new_specialist)

    return p

def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command is None:
            return int(cmd_chat(args))
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
