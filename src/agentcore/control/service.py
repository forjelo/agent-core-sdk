from __future__ import annotations

from dataclasses import asdict
import difflib
import json
from pathlib import Path
import re
import shutil
import tomllib
from typing import Any

from agentcore.agents import AgentProfile, PromptHistory, resolve_agent_name
from agentcore.config import load_config, slugify
from agentcore.context.project import ProjectContext
from agentcore.graph.rag_graph import RagGraph
from agentcore.home import agentcore_home
from agentcore.mcp.config import load_mcp_servers, save_mcp_servers
from agentcore.skills.registry import SkillRegistry
from agentcore.vault.store import AgentVault

from .security import assert_no_secret_material, assert_safe_config_key, redact_text, sanitize
from .store import CalibrationProposal, CalibrationStore, ProposalStatus


ALLOWED_ACTIONS = {
    "prompt.replace",
    "project.config.set",
    "agent.config.set",
    "agent.config.unset",
    "skill.install",
    "skill.remove",
    "mcp.define",
    "mcp.attach",
    "mcp.detach",
    "router.route.set",
    "provider.model.set",
}

HIGH_RISK_ACTIONS = {"prompt.replace", "mcp.define", "skill.install", "skill.remove"}
ROUTES = {"runtime", "research", "summarize", "architecture"}


def _toml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_scalar(v) for v in value) + "]"
    raise TypeError(f"unsupported config value: {type(value).__name__}")


def set_toml_scalar(path: Path, dotted_key: str, value: Any) -> None:
    parts = dotted_key.split(".")
    if len(parts) < 2:
        raise ValueError("project config key must be dotted, e.g. rag.top_k")
    assert_safe_config_key(dotted_key)
    section, key = ".".join(parts[:-1]), parts[-1]
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = text.splitlines()
    header = f"[{section}]"
    try:
        idx = next(i for i, line in enumerate(lines) if line.strip() == header)
    except StopIteration:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([header, f"{key} = {_toml_scalar(value)}"])
    else:
        end = next((i for i in range(idx + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        found = False
        for i in range(idx + 1, end):
            if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
                lines[i] = f"{key} = {_toml_scalar(value)}"
                found = True
                break
        if not found:
            lines.insert(end, f"{key} = {_toml_scalar(value)}")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


class AgentControlPlane:
    """Administrative/calibration facade exposed to CLI and MCP clients.

    This object is intentionally not given a secret-resolution method. Inspection can report
    whether a SecretRef exists, but cannot export the associated plaintext.
    """

    def __init__(self, root: str | Path = ".", *, agent_name: str | None = None):
        self.root = Path(root).expanduser().resolve()
        self.config = load_config(self.root)
        self.agent_name = resolve_agent_name(self.root, agent_name)
        self.profile = AgentProfile.load(self.root, self.agent_name)
        state_rel = self.config.get("project", {}).get("state_dir", ".agentcore")
        self.state_dir = self.root / state_rel
        self.project = ProjectContext.open(self.root, state_dir=self.state_dir)
        self.store = CalibrationStore(self.state_dir / "control.sqlite3")

    # ------------------------------ observe ------------------------------
    def inspect(self, *, memory_samples: int = 0) -> dict[str, Any]:
        return {
            "project": self.inspect_project(),
            "agent": self.inspect_agent(),
            "prompt": self.inspect_prompt(),
            "rag": self.inspect_rag(),
            "memory": self.inspect_memory(samples=memory_samples),
            "skills": self.inspect_skills(),
            "mcps": self.inspect_mcps(),
            "providers": self.inspect_providers(),
            "security": {
                "secret_export": False,
                "cold_secrets_addressable": False,
                "vault_plaintext_tools": 0,
            },
        }

    def inspect_project(self) -> dict[str, Any]:
        return sanitize({
            "name": self.config.get("project", {}).get("name", self.root.name),
            "root": str(self.root),
            "project_id": self.project.project_id,
            "state_dir": str(self.state_dir),
        })

    def inspect_agent(self) -> dict[str, Any]:
        return sanitize({
            "name": self.profile.name,
            "display_name": self.profile.display_name,
            "prompt_version": self.profile.prompt_version,
            "spawn": self.profile.spawn,
            "config": self.profile.config,
        })

    def inspect_prompt(self) -> dict[str, Any]:
        history = PromptHistory(self.root, self.agent_name)
        status = history.status()
        text = redact_text(history.current_text(), max_chars=20000)
        return {**status, "path": str(self.profile.system_prompt_path.relative_to(self.root)), "text": text}

    def inspect_memory(self, *, samples: int = 0) -> dict[str, Any]:
        db = self.project.memory._db
        pid = self.project.project_id
        counts = {
            row[0]: int(row[1])
            for row in db.execute("SELECT kind,COUNT(*) FROM memories WHERE project_id=? GROUP BY kind", (pid,))
        }
        session_count = int(db.execute("SELECT COUNT(*) FROM sessions WHERE project_id=?", (pid,)).fetchone()[0])
        context_count = int(db.execute("SELECT COUNT(*) FROM context_items WHERE project_id=?", (pid,)).fetchone()[0])
        sample_rows: list[dict[str, Any]] = []
        if samples > 0:
            rows = self.project.memory.recent(pid, None, min(int(samples), 20))
            for row in rows:
                sample_rows.append({
                    "kind": row["kind"],
                    "content": redact_text(row["content"], max_chars=800),
                    "created_at": row["created_at"],
                })
        return {
            "journal_mode": str(db.execute("PRAGMA journal_mode").fetchone()[0]).upper(),
            "sessions": session_count,
            "memories": counts,
            "context_items": context_count,
            "policy": dict(self.config.get("memory", {})),
            "redacted_samples": sample_rows,
        }

    def inspect_rag(self) -> dict[str, Any]:
        rag_dir = self.state_dir / "rag"
        docs_path = rag_dir / "documents.json"
        docs = []
        if docs_path.exists():
            try:
                docs = json.loads(docs_path.read_text(encoding="utf-8"))
            except Exception:
                docs = []
        graph = RagGraph(rag_dir / "rag_graph.json")
        cfg = self.config.get("rag", {})
        return {
            "documents": len(docs),
            "graph_nodes": int(graph.graph.number_of_nodes()),
            "graph_edges": int(graph.graph.number_of_edges()),
            "model": cfg.get("model", "sentence-transformers/all-MiniLM-L6-v2"),
            "top_k": int(cfg.get("top_k", 8)),
            "graph_depth": int(cfg.get("graph_depth", 1)),
            "recent_memory_limit": int(self.config.get("memory", {}).get("recent_limit", 30)),
            "context_limit": int(self.config.get("memory", {}).get("context_limit", 100)),
        }

    def inspect_skills(self) -> list[dict[str, Any]]:
        roots = [
            ("agent", self.profile.directory / "skills"),
            ("project", self.root / "skills"),
            ("global", agentcore_home() / "skills"),
        ]
        result: list[dict[str, Any]] = []
        for scope, directory in roots:
            registry = SkillRegistry(directory)
            for name in registry.list_names():
                try:
                    skill = registry.load(name)
                    result.append({"scope": scope, "name": name, "version": skill.version, "description": redact_text(skill.description, max_chars=240)})
                except Exception as exc:
                    result.append({"scope": scope, "name": name, "error": str(exc)})
        return result

    def inspect_mcps(self) -> list[dict[str, Any]]:
        servers = load_mcp_servers(self.root, legacy=self.config.get("mcp", {}).get("servers", {}))
        out = []
        for name, server in sorted(servers.items()):
            safe = {k: v for k, v in server.items() if k not in {"env", "headers", "authorization"}}
            out.append({"name": name, "attached": name in self.profile.mcps, **sanitize(safe)})
        return out

    def inspect_providers(self) -> list[dict[str, Any]]:
        refs: set[str] = set()
        keyring_id = self.config.get("vault", {}).get("keyring_id") or self.config.get("project", {}).get("name") or self.root.name
        try:
            vault = AgentVault(self.state_dir / "vault.sqlite3", keyring_id=keyring_id)
            refs = {ref.name for ref in vault.list_refs()}
        except Exception:
            pass
        out = []
        for name, provider in sorted(self.config.get("providers", {}).items()):
            secret = provider.get("secret")
            out.append({
                "name": name,
                "kind": provider.get("kind"),
                "model": provider.get("model"),
                "base_url": provider.get("base_url"),
                "credential_ref": secret,
                "credential_configured": bool(secret and secret in refs),
            })
        return out

    # ------------------------------ propose/evaluate ------------------------------
    def _validate_change(self, change: dict[str, Any]) -> None:
        action = str(change.get("action", ""))
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"unsupported calibration action: {action}")
        assert_no_secret_material(change)
        if action == "project.config.set":
            key = str(change.get("key", ""))
            assert_safe_config_key(key)
            if not key or "." not in key:
                raise ValueError("project.config.set requires dotted key")
            if not key.startswith(("rag.", "memory.", "features.", "policies.")):
                raise ValueError("calibration project config is limited to rag.*, memory.*, features.* and policies.*")
        elif action == "agent.config.set":
            key = str(change.get("key", ""))
            assert_safe_config_key(key)
            if not key:
                raise ValueError("agent.config.set requires key")
        elif action == "agent.config.unset":
            assert_safe_config_key(str(change.get("key", "")))
        elif action == "router.route.set":
            if change.get("route") not in ROUTES:
                raise ValueError("invalid semantic model route")
            provider = str(change.get("provider", ""))
            if provider not in self.config.get("providers", {}):
                raise ValueError(f"provider {provider!r} is not defined")
        elif action == "provider.model.set":
            provider = str(change.get("provider", ""))
            model = str(change.get("model", ""))
            if provider not in self.config.get("providers", {}):
                raise ValueError(f"provider {provider!r} is not defined")
            if not model.strip():
                raise ValueError("provider.model.set requires model")
        elif action == "prompt.replace":
            text = str(change.get("content", ""))
            if not text.strip():
                raise ValueError("prompt.replace cannot be empty")
        elif action in {"skill.install", "skill.remove", "mcp.attach", "mcp.detach", "mcp.define"}:
            if not slugify(str(change.get("name", ""))):
                raise ValueError(f"{action} requires name")
        if action == "mcp.define":
            allowed = {"action", "name", "transport", "command", "args", "url", "secret_refs"}
            extra = set(change) - allowed
            if extra:
                raise ValueError(f"mcp.define has forbidden fields: {sorted(extra)}")
            if change.get("transport", "stdio") == "stdio" and not change.get("command"):
                raise ValueError("stdio MCP requires command")
            if change.get("transport", "stdio") != "stdio" and not change.get("url"):
                raise ValueError("HTTP MCP requires url")

    def propose(self, *, title: str, rationale: str, changes: list[dict[str, Any]]) -> CalibrationProposal:
        if not changes:
            raise ValueError("proposal requires at least one change")
        for change in changes:
            self._validate_change(change)
        return self.store.create(
            project_id=self.project.project_id,
            agent_name=self.agent_name,
            title=redact_text(title, max_chars=240),
            rationale=redact_text(rationale, max_chars=4000),
            changes=changes,
        )

    def evaluate(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.store.get(proposal_id)
        if proposal.project_id != self.project.project_id or proposal.agent_name != self.agent_name:
            raise ValueError("proposal belongs to another project/agent")
        warnings: list[str] = []
        risk = 0
        previews: list[dict[str, Any]] = []
        for change in proposal.changes:
            self._validate_change(change)
            action = change["action"]
            if action in HIGH_RISK_ACTIONS:
                risk += 2
            else:
                risk += 1
            if action == "prompt.replace":
                old = self.profile.system_prompt_path.read_text(encoding="utf-8")
                new = str(change["content"])
                diff = "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile="AGENT.md:current", tofile="AGENT.md:proposed", lineterm=""))
                previews.append({"action": action, "diff": redact_text(diff, max_chars=12000)})
            elif action == "project.config.set":
                previews.append({"action": action, "key": change["key"], "value": sanitize(change.get("value"))})
            elif action == "router.route.set":
                previews.append({"action": action, "route": change["route"], "provider": change["provider"]})
            elif action == "provider.model.set":
                previews.append({"action": action, "provider": change["provider"], "model": change["model"]})
            else:
                previews.append(sanitize(change))
        if any(c["action"] == "mcp.define" for c in proposal.changes):
            warnings.append("MCP definitions can expand the agent's external capability surface.")
        if any(c["action"] == "prompt.replace" for c in proposal.changes):
            warnings.append("System prompt changes can materially alter agent behavior.")
        level = "low" if risk <= 2 else "medium" if risk <= 5 else "high"
        report = {
            "proposal_id": proposal.id,
            "valid": True,
            "risk": level,
            "risk_score": risk,
            "requires_human_approval": True,
            "warnings": warnings,
            "preview": previews,
            "secret_export": False,
        }
        self.store.set_evaluation(proposal_id, report)
        return report

    # ------------------------------ approve/commit/rollback ------------------------------
    def approve(self, proposal_id: str, *, approved_by: str = "local-operator") -> CalibrationProposal:
        return self.store.approve(proposal_id, redact_text(approved_by, max_chars=120))

    def reject(self, proposal_id: str) -> CalibrationProposal:
        return self.store.reject(proposal_id)

    def _managed_files(self) -> list[Path]:
        paths = [self.root / "agentcore.toml", self.profile.path, self.profile.system_prompt_path, self.root / "mcp/servers.toml"]
        for base in [self.profile.directory / "skills", self.root / "skills"]:
            if base.exists():
                paths.extend(p for p in base.rglob("*") if p.is_file())
        return sorted({p.resolve() for p in paths})

    def _snapshot(self) -> dict[str, Any]:
        files: dict[str, str | None] = {}
        for path in self._managed_files():
            rel = str(path.relative_to(self.root))
            files[rel] = path.read_text(encoding="utf-8") if path.exists() else None
        return {"files": files}

    def _restore_snapshot(self, snapshot: dict[str, Any]) -> None:
        expected = dict(snapshot.get("files", {}))
        # Remove managed skill files created after the snapshot.
        for base in [self.profile.directory / "skills", self.root / "skills"]:
            if base.exists():
                for path in sorted((p for p in base.rglob("*") if p.is_file()), reverse=True):
                    rel = str(path.relative_to(self.root))
                    if rel not in expected:
                        path.unlink()
        for rel, content in expected.items():
            path = self.root / rel
            if content is None:
                if path.exists():
                    path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def _apply(self, change: dict[str, Any]) -> bool:
        action = change["action"]
        prompt_changed = False
        if action == "prompt.replace":
            self.profile.system_prompt_path.write_text(str(change["content"]).rstrip() + "\n", encoding="utf-8")
            prompt_changed = True
        elif action == "project.config.set":
            set_toml_scalar(self.root / "agentcore.toml", str(change["key"]), change.get("value"))
        elif action == "router.route.set":
            set_toml_scalar(self.root / "agentcore.toml", f"router.{change['route']}", change["provider"])
        elif action == "provider.model.set":
            set_toml_scalar(self.root / "agentcore.toml", f"providers.{change['provider']}.model", change["model"])
        elif action == "agent.config.set":
            key = str(change["key"])
            value = change.get("value")
            if key.startswith("spawn."):
                sub = key.split(".", 1)[1]
                if sub not in {"max_depth", "max_children", "max_concurrency"}:
                    raise ValueError(f"invalid spawn key {sub}")
                self.profile.spawn[sub] = int(value)
            else:
                self.profile.config[key] = value
            self.profile.save()
        elif action == "agent.config.unset":
            key = str(change["key"])
            self.profile.config.pop(key, None)
            self.profile.save()
        elif action == "skill.install":
            name = slugify(str(change["name"]))
            scope = str(change.get("scope", "agent"))
            if scope not in {"agent", "project"}:
                raise ValueError("calibration skill scope must be agent or project")
            root = self.profile.directory / "skills" if scope == "agent" else self.root / "skills"
            target = root / name / "SKILL.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(change.get("content", f"# {name}\n")).rstrip() + "\n", encoding="utf-8")
        elif action == "skill.remove":
            name = slugify(str(change["name"]))
            scope = str(change.get("scope", "agent"))
            if scope not in {"agent", "project"}:
                raise ValueError("calibration skill scope must be agent or project")
            root = self.profile.directory / "skills" if scope == "agent" else self.root / "skills"
            target = root / name
            if target.exists():
                shutil.rmtree(target)
        elif action == "mcp.define":
            servers = load_mcp_servers(self.root, legacy=self.config.get("mcp", {}).get("servers", {}))
            name = slugify(str(change["name"]))
            server = {k: change[k] for k in ("transport", "command", "args", "url", "secret_refs") if k in change and change[k] not in (None, [], "")}
            servers[name] = server
            save_mcp_servers(self.root, servers)
        elif action == "mcp.attach":
            name = slugify(str(change["name"]))
            servers = load_mcp_servers(self.root, legacy=self.config.get("mcp", {}).get("servers", {}))
            if name not in servers:
                raise KeyError(f"MCP {name!r} has no definition")
            if name not in self.profile.mcps:
                self.profile.mcps.append(name)
                self.profile.mcps.sort()
                self.profile.save()
        elif action == "mcp.detach":
            name = slugify(str(change["name"]))
            self.profile.mcps = [v for v in self.profile.mcps if v != name]
            self.profile.save()
        else:  # pragma: no cover - validated earlier
            raise ValueError(action)
        return prompt_changed

    def commit(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.store.get(proposal_id)
        if proposal.status != ProposalStatus.APPROVED:
            raise ValueError("proposal must be approved by the operator before commit")
        before = self._snapshot()
        prompt_changed = False
        try:
            for change in proposal.changes:
                self._validate_change(change)
                prompt_changed = self._apply(change) or prompt_changed
            if prompt_changed:
                PromptHistory(self.root, self.agent_name).version(f"calibration {proposal.id}", force=True)
            self.config = load_config(self.root)
            self.profile = AgentProfile.load(self.root, self.agent_name)
            after = self._snapshot()
        except Exception:
            self._restore_snapshot(before)
            raise
        commit_id = self.store.record_commit(
            proposal_id,
            project_id=self.project.project_id,
            agent_name=self.agent_name,
            before=before,
            after=after,
        )
        return {"proposal_id": proposal_id, "commit_id": commit_id, "status": "committed", "prompt_version": self.profile.prompt_version}

    def rollback(self, commit_id: str, *, approved_by: str = "local-operator") -> dict[str, Any]:
        commit = self.store.get_commit(commit_id)
        if commit["project_id"] != self.project.project_id or commit["agent_name"] != self.agent_name:
            raise ValueError("commit belongs to another project/agent")
        self._restore_snapshot(commit["before"])
        self.profile = AgentProfile.load(self.root, self.agent_name)
        # Keep rollback visible in the prompt history instead of erasing history.
        PromptHistory(self.root, self.agent_name).version(f"rollback {commit_id} by {approved_by}", force=True)
        self.store.mark_rolled_back(commit_id)
        return {"commit_id": commit_id, "status": "rolled_back", "approved_by": approved_by}

    def proposals(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return [
            {
                "id": p.id,
                "title": p.title,
                "status": p.status.value,
                "created_at": p.created_at,
                "approved_by": p.approved_by,
                "commit_id": p.commit_id,
            }
            for p in self.store.list(project_id=self.project.project_id, agent_name=self.agent_name, limit=limit)
        ]

    def proposal(self, proposal_id: str) -> dict[str, Any]:
        p = self.store.get(proposal_id)
        return sanitize(asdict(p))
