from __future__ import annotations

from nikki.interaction.system_control import pyautogui


def _native():
    from nikki.agent import drivers

    return drivers.get_driver() if drivers.native_selected() else None


def _send(driver, event: str, x: int = 0, y: int = 0) -> tuple[int, int]:
    from nikki.agent.agent_common import AgentError

    try:
        return driver.pointer(event, x, y)
    except AgentError as exc:
        if exc.code == "failsafe":
            raise pyautogui.FailSafeException(exc.message) from exc
        raise


def _unrefused(action, *args) -> None:
    failsafe, pyautogui.FAILSAFE = pyautogui.FAILSAFE, False
    try:
        action(*args)
    finally:
        pyautogui.FAILSAFE = failsafe


def position() -> tuple[int, int]:
    driver = _native()
    if driver is not None and callable(getattr(driver, "pointer", None)):
        try:
            x, y = driver.pointer("position")
            return int(x), int(y)
        except Exception:
            pass
    x, y = pyautogui.position()
    return int(x), int(y)


def move_to(x: int, y: int) -> None:
    driver = _native()
    if driver is None:
        pyautogui.moveTo(x, y)
    else:
        _send(driver, "move", int(x), int(y))


def press() -> None:
    driver = _native()
    if driver is None:
        pyautogui.mouseDown()
    else:
        _send(driver, "down")


def release() -> None:
    driver = _native()
    if driver is None:
        _unrefused(pyautogui.mouseUp)
    else:
        _send(driver, "up")


def right_click() -> None:
    driver = _native()
    if driver is None:
        pyautogui.click(button="right")
    else:
        _send(driver, "right_click")


def double_click() -> None:
    driver = _native()
    if driver is None:
        pyautogui.doubleClick()
    else:
        _send(driver, "double_click")


def scroll(units: int) -> None:
    driver = _native()
    if driver is None:
        pyautogui.scroll(units)
    else:
        _send(driver, "scroll", 0, int(units))


def hold_ctrl(held: bool) -> None:
    driver = _native()
    if driver is not None:
        _send(driver, "ctrl_down" if held else "ctrl_up")
    elif held:
        pyautogui.keyDown("ctrl")
    else:
        _unrefused(pyautogui.keyUp, "ctrl")
