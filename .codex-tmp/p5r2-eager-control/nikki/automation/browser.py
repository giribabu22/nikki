"""Playwright replacement for the old Selenium driver setup.

Why this is lighter than the old Selenium setup:
  - No chromedriver binary to download and keep version-matched to Chrome/Brave
    (the old repo vendored one at chromedriver-sel/chromedriver and it broke
    every time the browser auto-updated). Playwright installs and manages its
    own browser build via `playwright install`.
  - It drives the OS default browser when that is Chromium-based (Chrome,
    Edge, Brave, Vivaldi), and Edge on Windows when the default is Firefox,
    so no browser is downloaded at all -- Playwright's own Chromium build is
    ~440 MB per version, and old versions pile up under ms-playwright.
    NIKKI_BROWSER_CHANNEL picks another (msedge, chrome, a browser .exe path,
    or chromium for Playwright's own build); if the chosen browser can't be
    started, Playwright's Chromium is tried before giving up.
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

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from nikki.core import default_browser
from nikki.core.child_env import child_env
from nikki.core.lifecycle import State, lifecycle
from nikki.core.config import BROWSER_PROFILE_DIR

if TYPE_CHECKING:
    from playwright.sync_api import Page

_BUNDLED = ("chromium", "bundled", "playwright")


def browser_channel() -> str | None:
    """The installed browser to drive (a Playwright channel name or a browser
    executable path), or None for Playwright's own Chromium. NIKKI_BROWSER_CHANNEL
    decides; unset or "default" follows the OS default browser, falling back to
    Edge on Windows when the default can't be driven (Firefox, Safari)."""
    raw = os.getenv("NIKKI_BROWSER_CHANNEL", "").strip()
    if raw.lower() in _BUNDLED:
        return None
    if raw.lower() in default_browser.FOLLOW_OS:
        return default_browser.resolve()
    return raw if default_browser.is_path(raw) else raw.lower()


def profile_dir(channel: str | None) -> Path:
    """Each browser keeps its own profile: Edge opening a profile written by
    a newer Chromium can refuse it or reset it (losing the sign-ins), so the
    original folder stays Playwright Chromium's and Edge gets a sibling."""
    if channel is None:
        return BROWSER_PROFILE_DIR
    return BROWSER_PROFILE_DIR.with_name(f"{BROWSER_PROFILE_DIR.name}-{default_browser.slug(channel)}")


def _launch(playwright, channel: str | None):
    options = {"user_data_dir": str(profile_dir(channel)), "headless": False, "viewport": None}
    if channel is not None:
        options.update(default_browser.launch_options(channel))
    else:
        from nikki.core import browser_install

        browser_install.ensure_chromium(getattr(playwright.chromium, "executable_path", None))
    options["env"] = child_env(nikki_settings=False)
    return playwright.chromium.launch_persistent_context(**options)


class Browser:
    def __init__(self) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self.channel = browser_channel()
        try:
            self.context = _launch(self._playwright, self.channel)
        except Exception as exc:
            if self.channel is None:
                self._playwright.stop()
                raise
            print(f"Nikki: couldn't start {self.channel} ({type(exc).__name__}) -- trying Playwright's Chromium", flush=True)
            self.channel = None
            try:
                self.context = _launch(self._playwright, None)
            except Exception:
                self._playwright.stop()
                raise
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


def _toast(title: str, text: str) -> None:
    try:
        from nikki.ui import ui_toast

        ui_toast.post(title, text, "download", "blue", 6000)
    except Exception:
        pass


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
                from nikki.core import packs

                packs.ensure("browser", _toast)
                with lifecycle.operation("browser", State.INITIALIZING, State.RUNNING):
                    self._browser = self._factory()
            except Exception as exc:
                raise BrowserUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return self._browser

    def __getattr__(self, name: str):
        return getattr(self._ensure(), name)

    def close(self) -> None:
        """Closes the real browser if one was ever launched -- never
        launches one just to close it."""
        if self._browser is not None:
            with lifecycle.operation("browser", State.STOPPING, State.STOPPED):
                self._browser.close()
            self._browser = None
