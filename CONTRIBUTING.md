# Contributing

Thanks for helping improve Agent Core SDK.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

The SDK is intentionally domain-agnostic. New PM, coding, DevOps, browser strategies, or vendor-specific business logic should normally live in specialist packages, skills, MCP servers, or adapters rather than the kernel.

## Pull requests

Keep changes focused, add tests for behavior, update docs for public APIs, and avoid committing credentials, `.agentcore/` state, model caches, or generated browser storage.

## Documentation

```bash
cd website
npm install
npm start
```

Docs are authored under `/docs` and rendered by Docusaurus.
