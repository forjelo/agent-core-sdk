from __future__ import annotations

from pathlib import Path


def test_runtime_contract_is_platform_neutral():
    text = Path("contract/runtime.yaml").read_text(encoding="utf-8")
    forbidden = [
        "kind: Application",
        "nodeSelector:",
        "affinity:",
        "tolerations:",
        "secretKeyRef:",
        "ExternalSecret",
        "forjelo.io/pool",
    ]
    for token in forbidden:
        assert token not in text
    assert "platformOwns:" in text
    assert "Vault/OpenBao integration and workload identity" in text


def test_no_infra_owned_manifests_remain_in_sdk_repo():
    assert not Path("deploy/argocd").exists()
    assert not Path("deploy/helm").exists()
    assert not Path("deploy/scripts/label-two-node-k3s.sh").exists()


def test_container_workflow_does_not_mutate_gitops_state():
    text = Path(".github/workflows/container.yml").read_text(encoding="utf-8")
    assert "pin-gitops" not in text
    assert "git push" not in text
    assert "contents: write" not in text
    assert "packages: write" in text
