from agentcore import ProjectContext, PlaywrightBrowser

project = ProjectContext.open(".")

# Install once before running this example:
#   pip install -e ".[browser]"
#   python -m playwright install chromium
with PlaywrightBrowser.for_project(
    project,
    persist_storage=True,
    allowed_hosts=["example.com"],
) as browser:
    observation = browser.goto("https://example.com")
    print(observation.title)
    print(observation.text[:500])
