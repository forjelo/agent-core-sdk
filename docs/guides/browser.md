---
sidebar_position: 7
---
# Playwright runtime

Playwright is an optional low-level capability. The kernel does not prescribe browser strategy.

```bash
pip install -e ".[browser]"
python -m playwright install chromium
```

```python
from agentcore import PlaywrightBrowser

with PlaywrightBrowser.for_project(
    project,
    persist_storage=True,
    allowed_hosts=["example.com"],
) as browser:
    observation = browser.goto("https://example.com")
    print(observation.text)
```

The runtime is DOM/text-first. Screenshots are explicit rather than automatic on every action. Browser state can be isolated and persisted per project session.
