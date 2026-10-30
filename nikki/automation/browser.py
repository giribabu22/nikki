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

from playwright.sync_api import Page, sync_playwright

from nikki.core.config import BROWSER_PROFILE_DIR


class Browser:
    def __init__(self) -> None:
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
        finally:
            self._playwright.stop()
