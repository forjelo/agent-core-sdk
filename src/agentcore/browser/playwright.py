from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse


class PlaywrightUnavailable(RuntimeError):
    pass


class BrowserPolicyError(RuntimeError):
    pass


@dataclass(frozen=True)
class BrowserObservation:
    url: str
    title: str
    text: str
    links: tuple[dict[str, str], ...] = ()
    console_errors: tuple[str, ...] = ()
    page_errors: tuple[str, ...] = ()


@dataclass
class PlaywrightBrowser:
    """Project/session-friendly Playwright runtime.

    This is deliberately domain-neutral. It provides browser primitives only; specialists
    decide when and why to use them. A fresh isolated BrowserContext is created for each
    runtime instance. Optional storage state may be persisted per project session.
    """

    headless: bool = True
    browser_name: str = "chromium"
    storage_state_path: str | Path | None = None
    allowed_hosts: Iterable[str] | None = None
    viewport: tuple[int, int] = (1440, 900)
    timeout_ms: int = 30_000
    _pw: Any = field(default=None, init=False, repr=False)
    _browser: Any = field(default=None, init=False, repr=False)
    _context: Any = field(default=None, init=False, repr=False)
    _page: Any = field(default=None, init=False, repr=False)
    _console_errors: list[str] = field(default_factory=list, init=False, repr=False)
    _page_errors: list[str] = field(default_factory=list, init=False, repr=False)

    @classmethod
    def for_project(
        cls,
        project: Any,
        *,
        persist_storage: bool = False,
        **kwargs: Any,
    ) -> "PlaywrightBrowser":
        state_dir = Path(project.memory.path).parent / "browser" / project.session.id
        storage = state_dir / "storage-state.json" if persist_storage else None
        return cls(storage_state_path=storage, **kwargs)

    def _check_host(self, url: str) -> None:
        if self.allowed_hosts is None:
            return
        host = (urlparse(url).hostname or "").lower()
        allowed = {h.lower() for h in self.allowed_hosts}
        if not any(host == item or host.endswith("." + item) for item in allowed):
            raise BrowserPolicyError(f"navigation blocked by allowed_hosts policy: {host!r}")

    def start(self) -> "PlaywrightBrowser":
        if self._page is not None:
            return self
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise PlaywrightUnavailable(
                'Playwright is not installed. Install with: pip install "agent-core-sdk[browser]" '
                "and then run: python -m playwright install chromium"
            ) from exc

        self._pw = sync_playwright().start()
        try:
            browser_type = getattr(self._pw, self.browser_name)
        except AttributeError as exc:
            self._pw.stop()
            self._pw = None
            raise ValueError("browser_name must be chromium, firefox, or webkit") from exc

        self._browser = browser_type.launch(headless=self.headless)
        context_kwargs: dict[str, Any] = {
            "viewport": {"width": self.viewport[0], "height": self.viewport[1]},
        }
        if self.storage_state_path:
            storage = Path(self.storage_state_path)
            if storage.exists():
                context_kwargs["storage_state"] = str(storage)
        self._context = self._browser.new_context(**context_kwargs)
        self._context.set_default_timeout(self.timeout_ms)
        self._page = self._context.new_page()
        self._page.on(
            "console",
            lambda msg: self._console_errors.append(msg.text) if msg.type == "error" else None,
        )
        self._page.on("pageerror", lambda exc: self._page_errors.append(str(exc)))
        return self

    @property
    def page(self) -> Any:
        if self._page is None:
            self.start()
        return self._page

    def goto(self, url: str, *, wait_until: str = "domcontentloaded") -> BrowserObservation:
        self._check_host(url)
        self.page.goto(url, wait_until=wait_until)
        return self.observe()

    def observe(self, *, max_text_chars: int = 16_000, max_links: int = 100) -> BrowserObservation:
        page = self.page
        try:
            body_text = page.locator("body").inner_text(timeout=self.timeout_ms)
        except Exception:
            body_text = ""
        links = page.locator("a[href]").evaluate_all(
            """els => els.slice(0, %d).map(a => ({
                text: (a.innerText || a.textContent || '').trim().slice(0, 300),
                href: a.href || ''
            }))""" % max_links
        )
        normalized_links = tuple(
            {"text": str(x.get("text", "")), "href": str(x.get("href", ""))}
            for x in links
            if isinstance(x, dict)
        )
        return BrowserObservation(
            url=page.url,
            title=page.title(),
            text=body_text[:max_text_chars],
            links=normalized_links,
            console_errors=tuple(self._console_errors[-50:]),
            page_errors=tuple(self._page_errors[-50:]),
        )

    def click(self, selector: str) -> BrowserObservation:
        self.page.locator(selector).click()
        return self.observe()

    def fill(self, selector: str, value: str) -> BrowserObservation:
        self.page.locator(selector).fill(value)
        return self.observe()

    def press(self, selector: str, key: str) -> BrowserObservation:
        self.page.locator(selector).press(key)
        return self.observe()

    def wait_for(self, selector: str, *, state: str = "visible") -> BrowserObservation:
        self.page.locator(selector).wait_for(state=state)
        return self.observe()

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        return self.page.evaluate(expression, arg)

    def screenshot(self, path: str | Path, *, full_page: bool = False) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(target), full_page=full_page)
        return target

    def save_storage_state(self) -> Path | None:
        if self.storage_state_path is None or self._context is None:
            return None
        target = Path(self.storage_state_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._context.storage_state(path=str(target))
        return target

    def close(self) -> None:
        try:
            self.save_storage_state()
        finally:
            if self._context is not None:
                self._context.close()
            if self._browser is not None:
                self._browser.close()
            if self._pw is not None:
                self._pw.stop()
            self._page = self._context = self._browser = self._pw = None

    def __enter__(self) -> "PlaywrightBrowser":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
