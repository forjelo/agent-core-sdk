# Runtime contract

AgentCore is intentionally platform-neutral. The repository publishes application behavior and a machine-readable runtime contract at `contract/runtime.yaml`; infrastructure repositories decide how that contract is materialized.

The SDK declares only:

- process commands, ports and health endpoints;
- which runtime state is durable versus stateless;
- runtime configuration and credential *names*;
- the remote-executor protocol and fallback behavior;
- OpenAI-compatible and Control MCP integration paths.

The SDK does **not** declare Kubernetes node labels, affinity/tolerations, ArgoCD Applications, GitOps policy, ingress, storage classes, ExternalSecrets, Vault/OpenBao objects or concrete secret sources. Those are platform deployment concerns.

## Execution split

The logical split remains:

```text
stateful runtime/control -> owns sessions, SQLite WAL, RAG and project state
stateless executor       -> receives built context and non-secret router config
```

A platform may place the executor on interruptible/Spot capacity. If the remote executor disappears, `RemoteModelAdapter` can fall back to the local router. No durable SQLite/RAG state belongs on the executor.

## Secret boundary

`contract/runtime.yaml` lists credential names because the application needs to resolve them, but never declares where they live or how they are retrieved. Production deployment should inject them through the platform's dedicated secret system/workload identity. AgentCore's local Fernet Vault remains available for standalone/local use.

`AGENTCORE_CONTROL_MCP_URL` lets the platform choose whether the Control MCP is co-located with the gateway or separately networked. Its default remains local loopback for standalone use.
