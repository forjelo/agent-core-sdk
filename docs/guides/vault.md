---
sidebar_position: 6
---
# Agent vault

`AgentVault` stores encrypted credential values while model-facing code works with `SecretRef` objects.

```python
from agentcore import AgentVault

key = AgentVault.generate_key()
AgentVault.store_key_in_keyring("my-agent", key)

vault = AgentVault(".agentcore/vault.sqlite3", keyring_id="my-agent")
ref = vault.put("API_TOKEN", "secret-value")
```

The Fernet recovery key should be kept outside the project database. OS keyring integration can keep the runtime key in the macOS/Linux credential store.

Resolve plaintext only at a narrow runtime boundary, for example with `vault.inject_env(...)` around the provider/tool invocation.
