# Security policy

## Reporting vulnerabilities

Please do not publish exploitable vulnerabilities in a public issue. Use the repository's private security advisory/reporting channel when enabled by the maintainer.

A useful report includes the affected version, impact, reproduction steps, and a minimal proof of concept when safe.

## Secrets

The SDK's `AgentVault` is designed so model-facing code can carry `SecretRef` values instead of plaintext credentials. Applications remain responsible for OS keyring security, operator key custody, MCP/tool permissions, browser policies, and provider-side access controls.
