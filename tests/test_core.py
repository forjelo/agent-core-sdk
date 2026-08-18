from pathlib import Path
from agentcore.context.project import ProjectContext
from agentcore.vault.store import AgentVault
from agentcore.graph.rag_graph import RagGraph


def test_project_has_real_session_and_wal(tmp_path):
    p=ProjectContext.open(tmp_path, state_dir=tmp_path/"state")
    assert p.session.id and p.session.project_id == p.project_id
    mode=p.memory._db.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower()=="wal"


def test_context_is_project_scoped(tmp_path):
    p=ProjectContext.open(tmp_path, state_dir=tmp_path/"state")
    p.inject("spec", "abc", priority=9)
    assert p.memory.context(p.project_id, p.session.id)[0]["content"]=="abc"


def test_vault_returns_ref_and_runtime_injects(tmp_path, monkeypatch):
    key=AgentVault.generate_key(); v=AgentVault(tmp_path/"vault.sqlite3", key)
    ref=v.put("TOKEN", "super-secret")
    assert not hasattr(ref, "value")
    import os
    with v.inject_env({"SDK_TEST_TOKEN":ref}): assert os.environ["SDK_TEST_TOKEN"]=="super-secret"
    assert "SDK_TEST_TOKEN" not in os.environ


def test_graph_is_directed_and_persistent(tmp_path):
    g=RagGraph(tmp_path/"g.json"); g.upsert_node("a",kind="module"); g.upsert_node("b",kind="doc"); g.link("a","b","documents"); g.save()
    g2=RagGraph(tmp_path/"g.json"); assert "b" in g2.neighbors("a")


def test_project_resumes_dedicated_session_by_default(tmp_path):
    p1=ProjectContext.open(tmp_path, state_dir=tmp_path/"state")
    p2=ProjectContext.open(tmp_path, state_dir=tmp_path/"state")
    assert p1.session.id == p2.session.id
    p3=ProjectContext.open(tmp_path, state_dir=tmp_path/"state", new_session=True)
    assert p3.session.id != p1.session.id


def test_router_runtime_summarizes_then_uses_runtime(tmp_path):
    from agentcore.router import LLMRouter, LLMResponse, ModelRoute

    class Fake:
        def __init__(self, name, model, answer):
            self.name=name; self.model=model; self.answer=answer; self.calls=[]
        def complete(self, **kwargs):
            self.calls.append(kwargs)
            return LLMResponse(self.answer, self.name, self.model, ModelRoute.RUNTIME)

    ds=Fake("deepseek","v4","capsule")
    gem=Fake("google","gemini","research")
    kimi=Fake("orca","kimi","runtime answer")
    fable=Fake("anthropic","fable","architecture")
    router=LLMRouter(summarize=ds,research=gem,runtime=kimi,architecture=fable,state_path=tmp_path/"usage.sqlite3")
    out=router.complete(system="sys",messages=[{"role":"user","content":"go"}],context={"recent_memory":[{"content":"old"}]})
    assert out=="runtime answer"
    assert len(ds.calls)==1 and len(kimi.calls)==1
    assert "capsule" in kimi.calls[0]["system"]


def test_architecture_isolation_only_request_and_capsule(tmp_path):
    from agentcore.router import LLMRouter, LLMResponse, ModelRoute

    class Fake:
        def __init__(self, name, model, answer):
            self.name=name; self.model=model; self.answer=answer; self.calls=[]
        def complete(self, **kwargs):
            self.calls.append(kwargs)
            return LLMResponse(self.answer, self.name, self.model, ModelRoute.RUNTIME)

    ds=Fake("deepseek","v4","SAFE-CAPSULE")
    gem=Fake("google","gemini","research")
    kimi=Fake("orca","kimi","runtime")
    fable=Fake("anthropic","fable","arch")
    router=LLMRouter(summarize=ds,research=gem,runtime=kimi,architecture=fable,state_path=tmp_path/"usage.sqlite3")
    ctx={"recent_memory":[{"content":"RAW-SECRET-HISTORY"}],"skills":[{"huge":"tool state"}]}
    response=router.architecture_request("BUILD-X",context=ctx)
    assert response.text=="arch"
    sent=fable.calls[0]["messages"][0]["content"]
    assert "BUILD-X" in sent and "SAFE-CAPSULE" in sent
    assert "RAW-SECRET-HISTORY" not in sent and "tool state" not in sent


def test_route_daily_budget_is_persistent(tmp_path):
    import pytest
    from agentcore.router import LLMRouter, LLMResponse, ModelRoute, RoutePolicy, RouteBudgetExceeded

    class Fake:
        name="x"; model="m"
        def complete(self, **kwargs): return LLMResponse("ok","x","m",ModelRoute.RUNTIME)

    db=tmp_path/"usage.sqlite3"
    kwargs=dict(summarize=Fake(),research=Fake(),runtime=Fake(),architecture=Fake(),state_path=db,
                policies={ModelRoute.ARCHITECTURE:RoutePolicy(max_calls_per_day=1)})
    r1=LLMRouter(**kwargs)
    r1.architecture_request("a",context={})
    r2=LLMRouter(**kwargs)
    with pytest.raises(RouteBudgetExceeded): r2.architecture_request("b",context={})



def test_gemini_defaults_to_36_flash():
    from agentcore.router import GeminiAdapter
    assert GeminiAdapter().model == "gemini-3.6-flash"


def test_route_rpm_budget(tmp_path):
    import pytest
    from agentcore.router import LLMRouter, LLMResponse, ModelRoute, RoutePolicy, RouteBudgetExceeded

    class Fake:
        name="x"; model="m"
        def complete(self, **kwargs): return LLMResponse("ok","x","m",ModelRoute.RUNTIME)

    router=LLMRouter(
        summarize=Fake(), research=Fake(), runtime=Fake(), architecture=Fake(),
        state_path=tmp_path/"usage.sqlite3",
        policies={ModelRoute.RESEARCH: RoutePolicy(max_calls_per_minute=1)}
    )
    router.research_query("one")
    with pytest.raises(RouteBudgetExceeded):
        router.research_query("two")


def test_route_policy_can_mirror_provider_quota_from_env(monkeypatch):
    from agentcore.router import RoutePolicy
    monkeypatch.setenv("GEMINI_RPM", "12")
    monkeypatch.setenv("GEMINI_RPD", "1200")
    policy=RoutePolicy.from_env(
        "GEMINI", max_output_tokens=4096, daily_reset_timezone="America/Los_Angeles"
    )
    assert policy.max_calls_per_minute == 12
    assert policy.max_calls_per_day == 1200
    assert policy.max_output_tokens == 4096
    assert policy.daily_reset_timezone == "America/Los_Angeles"


def test_playwright_allowed_hosts_policy():
    import pytest
    from agentcore.browser import PlaywrightBrowser, BrowserPolicyError
    browser=PlaywrightBrowser(allowed_hosts=["example.com"])
    browser._check_host("https://docs.example.com/x")
    with pytest.raises(BrowserPolicyError):
        browser._check_host("https://example.org/")


def test_playwright_project_storage_is_session_scoped(tmp_path):
    from agentcore.context.project import ProjectContext
    from agentcore.browser import PlaywrightBrowser
    project=ProjectContext.open(tmp_path, state_dir=tmp_path/"state")
    browser=PlaywrightBrowser.for_project(project, persist_storage=True)
    assert project.session.id in str(browser.storage_state_path)
    assert str(browser.storage_state_path).endswith("storage-state.json")


def test_background_task_store_is_wal_and_recovers_running(tmp_path):
    from agentcore import TaskStatus, TaskStore

    store = TaskStore(tmp_path / "tasks.sqlite3")
    mode = store._db.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
    task = store.create(project_id="p", session_id="s", kind="demo", payload={"x": 2})
    claimed = store.claim_next(kinds={"demo"})
    assert claimed and claimed.id == task.id and claimed.status == TaskStatus.RUNNING
    assert store.recover_interrupted() == 1
    assert store.get(task.id).status == TaskStatus.QUEUED


def test_background_scheduler_executes_durable_handler(tmp_path):
    from agentcore import TaskScheduler, TaskStore

    scheduler = TaskScheduler(TaskStore(tmp_path / "tasks.sqlite3"), max_workers=1)
    scheduler.register("double", lambda payload, ctx: payload["x"] * 2)
    with scheduler:
        handle = scheduler.submit(
            "double", project_id="p", session_id="s", payload={"x": 21}
        )
        assert handle.result(timeout=2) == 42


def test_subagent_has_real_child_session_and_parent_still_resumes(tmp_path):
    from agentcore import AgentKernel, ProjectContext

    class Echo:
        def complete(self, *, system, messages, context):
            return messages[-1]["content"]

    root = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    root_session = root.session.id
    agent = AgentKernel(project=root, model=Echo(), system_prompt="sys")
    child = agent.spawn(role="researcher", objective="find x")
    assert child.project.session.id != root_session
    assert child.depth == 1
    relations = root.memory.agent_children(root.project_id, root_session)
    assert relations[0]["child_session_id"] == child.project.session.id

    reopened = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    assert reopened.session.id == root_session


def test_subagent_budget_is_isolated_and_enforced(tmp_path):
    import pytest
    from agentcore import (
        AgentBudgetExceeded,
        AgentKernel,
        ProjectContext,
        SubAgentBudget,
    )

    class Echo:
        def complete(self, *, system, messages, context):
            return "ok"

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(project=project, model=Echo(), system_prompt="sys")
    child = agent.spawn(
        role="worker",
        objective="work",
        budget=SubAgentBudget(max_requests=1, max_tokens=10_000),
    )
    assert child.run("one") == "ok"
    usage = project.memory.agent_usage(project.project_id, child.project.session.id)
    assert usage["requests"] == 1
    with pytest.raises(AgentBudgetExceeded):
        child.run("two")


def test_spawn_depth_and_children_guardrails(tmp_path):
    import pytest
    from agentcore import AgentKernel, ProjectContext, SpawnLimitExceeded, SpawnPolicy

    class Echo:
        def complete(self, **kwargs):
            return "ok"

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(
        project=project,
        model=Echo(),
        system_prompt="sys",
        spawn_policy=SpawnPolicy(max_depth=1, max_children=1, max_concurrency=1),
    )
    child = agent.spawn(role="a", objective="a")
    with pytest.raises(SpawnLimitExceeded):
        agent.spawn(role="b", objective="b")
    with pytest.raises(SpawnLimitExceeded):
        child.spawn(role="grandchild", objective="no")


def test_router_can_bind_semantic_route_for_subagent(tmp_path):
    from agentcore import LLMResponse, LLMRouter, ModelRoute

    class Fake:
        def __init__(self, name, answer):
            self.name = name
            self.model = name
            self.answer = answer
            self.calls = []

        def complete(self, **kwargs):
            self.calls.append(kwargs)
            return LLMResponse(self.answer, self.name, self.model, ModelRoute.RUNTIME)

    ds = Fake("summary", "capsule")
    gem = Fake("research", "research-answer")
    runtime = Fake("runtime", "runtime-answer")
    arch = Fake("arch", "arch-answer")
    router = LLMRouter(
        summarize=ds,
        research=gem,
        runtime=runtime,
        architecture=arch,
        state_path=tmp_path / "usage.sqlite3",
    )
    bound = router.bind_route(ModelRoute.RESEARCH)
    result = bound.complete(
        system="sys",
        messages=[{"role": "user", "content": "find it"}],
        context={"recent_memory": []},
    )
    assert result == "research-answer"
    assert len(ds.calls) == 1 and len(gem.calls) == 1 and len(runtime.calls) == 0


def test_subagent_background_task_executes_in_child_session(tmp_path):
    from agentcore import AgentKernel, ProjectContext

    class Echo:
        def complete(self, *, system, messages, context):
            return f"session={context['session_id']}:{messages[-1]['content']}"

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(project=project, model=Echo(), system_prompt="sys")
    scheduler = agent.task_scheduler(max_workers=1)
    handle = agent.spawn_background(
        scheduler=scheduler,
        role="researcher",
        objective="investigate",
    )
    child_session = handle.snapshot().session_id
    with scheduler:
        result = handle.result(timeout=2)
    assert child_session is not None
    assert child_session in result
    assert result.endswith(":investigate")


def test_queued_subagent_task_can_be_rebound_after_runtime_restart(tmp_path):
    from agentcore import AgentKernel, ProjectContext, TaskHandle, TaskScheduler

    class Echo:
        def complete(self, *, system, messages, context):
            return f"{context['session_id']}:{messages[-1]['content']}"

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(project=project, model=Echo(), system_prompt="sys")

    scheduler1 = agent.task_scheduler(max_workers=1)
    handle1 = agent.spawn_background(
        scheduler=scheduler1,
        role="worker",
        objective="resume-me",
    )
    task_id = handle1.id
    child_session = handle1.snapshot().session_id
    # Simulate process exit before workers ever start: only SQLite state survives.

    scheduler2 = TaskScheduler.for_project(project, max_workers=1)
    agent.subagents.bind_background(scheduler2)
    handle2 = TaskHandle(scheduler2.store, task_id)
    with scheduler2:
        result = handle2.result(timeout=2)

    assert child_session is not None and child_session in result
    assert result.endswith(":resume-me")


def test_queued_agent_task_can_be_rebound_after_runtime_restart(tmp_path):
    from agentcore import AgentKernel, ProjectContext, TaskHandle, TaskScheduler

    class Echo:
        def complete(self, *, system, messages, context):
            return messages[-1]["content"]

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(project=project, model=Echo(), system_prompt="sys")

    scheduler1 = agent.task_scheduler(max_workers=1)
    handle1 = agent.run_background("resume-main", scheduler=scheduler1)

    scheduler2 = TaskScheduler.for_project(project, max_workers=1)
    agent.bind_background(scheduler2)
    handle2 = TaskHandle(scheduler2.store, handle1.id)
    with scheduler2:
        assert handle2.result(timeout=2) == "resume-main"


def test_multiple_background_agent_tasks_share_memory_safely(tmp_path):
    from agentcore import AgentKernel, ProjectContext

    class Echo:
        def complete(self, *, system, messages, context):
            return messages[-1]["content"]

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(project=project, model=Echo(), system_prompt="sys")
    scheduler = agent.task_scheduler(max_workers=4)
    with scheduler:
        handles = [agent.run_background(f"job-{i}", scheduler=scheduler) for i in range(8)]
        results = [h.result(timeout=2) for h in handles]
    assert sorted(results) == [f"job-{i}" for i in range(8)]


def test_named_agent_config_is_in_runtime_context_and_inherited(tmp_path):
    from agentcore import AgentKernel, ProjectContext

    class Echo:
        def complete(self, *, system, messages, context):
            return context["agent"]

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    agent = AgentKernel(
        project=project,
        model=Echo(),
        system_prompt="sys",
        agent_name="planner",
        config={"temperature": 0.2, "mode": "careful"},
    )
    ctx = agent.build_context("hello")
    assert ctx["agent"] == {"name": "planner", "config": {"temperature": 0.2, "mode": "careful"}}
    child = agent.spawn(role="worker", objective="work")
    assert child.agent_name == "planner"
    assert child.config == agent.config


def test_prompt_history_checkout_compares_against_active_version(tmp_path):
    from agentcore.agents import PromptHistory, create_agent

    create_agent(tmp_path, "demo")
    history = PromptHistory(tmp_path, "demo")
    prompt = tmp_path / "agents/demo/AGENT.md"
    prompt.write_text("second\n", encoding="utf-8")
    version, created = history.version("second")
    assert created and version == "v002"
    history.checkout("v001")
    assert history.status()["dirty"] is False
    assert history.status()["version"] == "v001"


def test_load_application_applies_named_agent_skills_and_mcps(tmp_path, monkeypatch):
    import sys, types
    from agentcore.application import load_application
    from agentcore.cli import main
    from agentcore.vault.store import AgentVault

    root = tmp_path / "demo"
    assert main(["init", str(root), "--non-interactive"]) == 0
    assert main(["skill", "add", "research", "--path", str(root)]) == 0
    assert main([
        "mcp", "add", "filesystem", "--path", str(root),
        "--command", "npx", "--secret-ref", "FILESYSTEM_TOKEN",
    ]) == 0

    key = AgentVault.generate_key()
    vault = AgentVault(root / ".agentcore/vault.sqlite3", key=key)
    for name in [
        "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "ORCAROUTER_API_KEY",
        "ANTHROPIC_API_KEY", "FILESYSTEM_TOKEN",
    ]:
        vault.put(name, "dummy")

    fake_keyring = types.SimpleNamespace(
        get_password=lambda service, keyring_id: key.decode(),
        set_password=lambda service, keyring_id, value: None,
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)

    app = load_application(root)
    assert app.agent_name == "demo"
    assert [skill.name for skill in app.kernel.skills] == ["research"]
    servers = app.mcp.all()
    assert [server.name for server in servers] == ["filesystem"]
    refs = servers[0].config["secret_refs"]
    assert refs[0].name == "FILESYSTEM_TOKEN"
    assert not hasattr(refs[0], "value")


def test_v07_load_application_autoloads_agent_local_skill_md(tmp_path, monkeypatch):
    import sys, types
    from agentcore.application import load_application
    from agentcore.cli import main
    from agentcore.vault.store import AgentVault

    root = tmp_path / "demo"
    assert main(["init", str(root), "--name", "demo", "--non-interactive"]) == 0
    skill_dir = root / "agents/demo/skills/inspect"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Inspect\n\nInspect carefully.\n", encoding="utf-8")

    key = AgentVault.generate_key()
    vault = AgentVault(root / ".agentcore/vault.sqlite3", key=key)
    for name in ["DEEPSEEK_API_KEY", "GEMINI_API_KEY", "ORCAROUTER_API_KEY", "ANTHROPIC_API_KEY"]:
        vault.put(name, "dummy")
    fake_keyring = types.SimpleNamespace(
        get_password=lambda service, keyring_id: key.decode(),
        set_password=lambda service, keyring_id, value: None,
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    monkeypatch.setenv("AGENTCORE_HOME", str(tmp_path / "home"))

    app = load_application(root)
    assert [skill.name for skill in app.kernel.skills] == ["inspect"]


def test_v08_kernel_calibration_knobs_drive_context(tmp_path):
    from agentcore import AgentKernel, ProjectContext

    class Echo:
        def complete(self, **kwargs):
            return "ok"

    class FakeRag:
        def __init__(self):
            self.calls = []
        def search(self, query, *, k, graph_depth):
            self.calls.append((query, k, graph_depth))
            return []

    project = ProjectContext.open(tmp_path, state_dir=tmp_path / "state")
    for i in range(8):
        project.memory.append(project.project_id, project.session.id, "note", f"m{i}")
    project.inject("spec", "x")
    rag = FakeRag()
    agent = AgentKernel(
        project=project,
        model=Echo(),
        system_prompt="sys",
        rag=rag,
        rag_top_k=3,
        rag_graph_depth=2,
        memory_recent_limit=4,
        memory_context_limit=1,
    )
    ctx = agent.build_context("hello")
    assert rag.calls == [("hello", 3, 2)]
    assert len(ctx["recent_memory"]) == 4
    assert len(ctx["injected_context"]) == 1


def test_v08_control_store_is_wal(tmp_path):
    from agentcore.control import CalibrationStore
    store = CalibrationStore(tmp_path / "control.sqlite3")
    assert store._db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
