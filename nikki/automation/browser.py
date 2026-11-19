"""Playwright replacement for the old Selenium driver setup.

Why this is lighter than the old Selenium setup:
  - No chromedriver binary to download and keep version-matched to Chrome/Brave
    (the old repo vendored one at chromedriver-sel/chromedriver and it broke
    every time the browser auto-updated). Playwright installs and manages its
    own browser build via `playwright install`.
  - `page.wait_for_selector(...)` / `.click()` already auto-wait for the
    element to exist *and* be actionable, so the old
    `WebDriverWait(driver, 10).until(EC.element_to_be_clickable(...))`
    boilerplate collapses into one line.
  - A single persistent-context profile (data/.browser_profile) replaces the
    old hardcoded `/home/prem/.config/BraveSoftware/...` path. Log into
    Google/Instagram/etc. once by hand in the window Nikki opens; the session
    cookies persist to the next run, same as staying signed into a normal
    browser. Nikki never sees or stores a password for those sites -- the old
    code's automated Google-credentials login form-fill is intentionally not
    ported (Google actively fights scripted logins and it also meant a
    plaintext password sitting in .env).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from nikki.core.config import BROWSER_PROFILE_DIR

if TYPE_CHECKING:  # playwright is imported when a browser is first launched
    from playwright.sync_api import Page


class Browser:
    def __init__(self) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self.context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_PROFILE_DIR),
            headless=False,
            viewport=None,
        )
        if self.context.pages:
            self.default_page = self.context.pages[0]
        else:
            self.default_page = self.context.new_page()

    def new_page(self, url: str | None = None) -> Page:
        page = self.context.new_page()
        if url:
            page.goto(url)
        return page

    def page_with_title_containing(self, needle: str) -> Page | None:
        needle = needle.lower()
        for page in self.context.pages:
            try:
                if needle in page.title().lower():
                    return page
            except Exception:
                continue
        return None

    def close(self) -> None:
        try:
            self.context.close()
        except Exception:
            pass
        finally:
            try:
                self._playwright.stop()
            except Exception:
                pass


class BrowserUnavailable(RuntimeError):
    """The Chromium launch failed -- raised to whichever job first needed
    the browser, so that one command fails instead of the whole worker."""


class LazyBrowser:
    """Stands in for Browser until something actually needs a page. The
    real launch (a visible Chromium window, a few seconds) happens on the
    first attribute access rather than at startup, so a session that never
    plays music or joins a meeting never opens a browser at all.

    Same thread-affinity rule as Browser: only BrowserWorker's thread ever
    touches it, so the launch happens on that thread too. A failed launch
    raises BrowserUnavailable and is retried on the next use."""

    def __init__(self, factory=Browser) -> None:
        self._factory = factory
        self._browser: Browser | None = None

    @property
    def started(self) -> bool:
        return self._browser is not None

    def _ensure(self) -> Browser:
        from nikki.core import permissions
        if not permissions.is_granted("browser_tabs"):
            raise BrowserUnavailable("Permission to access or automate browser tabs has not been granted. Enable it in Nikki Control Hub.")
        if self._browser is None:
            try:
                self._browser = self._factory()
            except Exception as exc:
                raise BrowserUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return self._browser

    def __getattr__(self, name: str):
        # Only reached for names LazyBrowser doesn't define itself, i.e.
        # Browser's own API (context, new_page, page_with_title_containing...).
        return getattr(self._ensure(), name)

    def close(self) -> None:
        """Closes the real browser if one was ever launched -- never
        launches one just to close it."""
        if self._browser is not None:
            self._browser.close()
            self._browser = None
