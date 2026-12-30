"""Bubble mixin: the right-click/tray menu, its submenus and toggles, and
menu-picked "hold this pose" forced-pose commands -- split out of ui.py
verbatim."""
from __future__ import annotations

import os
import random
import subprocess
import threading
import time
from datetime import datetime

import psutil
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from nikki.ai import character, llm, mood_weighting, social_awareness
from nikki.automation import ui_automation, ui_policy
from nikki.avatar import animation_registry, signature_behaviors, sprites
from nikki.companion import dev_watch, info, notifications
from nikki.core import config, crash_reporter, debug_log, latency, permissions, resources, settings, single_instance, supervisor, updater, version
from nikki.interaction import face_auth, tts
from nikki.perception import presence
from nikki.core.config import AUTH_REQUIRED, HOME_LOCATION
from nikki.ai.context import activity_insights_enabled, app_awareness_enabled
from nikki.ui import ui_logo, ui_setup
from nikki.ui.ui_shared import _COLORS, _make_dot_icon

_FORCED_POSE_DURATION_S = (300.0, 600.0)
_FORCED_POSE_LINES = {
    "sit": "Taking a seat in my chair.",
    "phone": "Checking my phone.",
    "ball": "Playing with my ball!",
    "dance": "Dance time!",
    "sleep": "Time for a nap.",
    "bow": "As you wish!",
    "wait": "Okay, I'll wait right here.",
}
_FAREWELL_LINES = ["Bye for now!", "*waves*", "See you next time!", "Take care!"]
_FAREWELL_DELAY_S = 1.6


_GESTURE_NOTICES = {
    "gesture_paused": "Someone else is in view, so I've paused gesture control until it's just you.",
    "gesture_resumed": "Just you again, gesture control's back.",
    "camera_lost": "The camera dropped out. I'll keep trying to reconnect for a minute.",
    "camera_recovered": "Camera's back.",
}
_GESTURE_NOTICE_GAP_S = 60.0
_MENU_STATUS = {"listening": "Listening…", "thinking": "Thinking…", "speaking": "Speaking…", "reacting": "Ready"}


def _icon(name: str):
    from nikki.ui.ui_material import glyph_icon

    return glyph_icon(name, size=18)


def task_menu_text(line: str | None, limit: int = 70) -> str:
    if not line:
        return ""
    line = " ".join(line.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


class MenuMixin:
    _forced_clip: list[str] | None = None

    def _build_menu(self) -> QMenu:
        """Everyday things on top, everything else one level down:
        Hub / Type / Look / Mute, then Today / Activities / Moves / Appearance /
        Settings, then Help / Quit. Every item carries a glyph icon, a toggle
        shows a filled tile while on, and a pick-one list keeps its check."""
        from nikki.ui import ui_material, ui_menu_icons

        menu = QMenu()
        menu.setAccessibleName("Nikki menu")
        self._build_menu_header(menu)
        menu.addSeparator()
        self._here_menu = menu.addMenu(_icon("screen"), "In this window…")
        self._refresh_here_menu()
        menu.addAction(_icon("home"), "Open Nikki Hub", self.open_app_window)
        menu.addAction(_icon("keyboard"), "Type to Nikki…", self._type_to_nikki)
        menu.addAction(_icon("screen"), "Look at my screen", self._look_at_screen)
        self._mute_action = menu.addAction(_icon("mute"), "Unmute" if self.worker.state.muted else "Mute",
                                           self._toggle_mute)
        menu.addAction(_icon("warning"), "Stop all tasks", self._stop_all_tasks)
        menu.addSeparator()

        today_menu = menu.addMenu(_icon("calendar"), "Today")
        today_menu.addAction("Day view and notes…", self._show_day_view)
        today_menu.addAction("How the week went…", self._show_dashboard)
        today_menu.addAction("Conversation history…", self._show_conversation_history)

        activities_menu = menu.addMenu(_icon("games"), "Activities")
        self._build_games_menu(activities_menu)
        self._build_interview_menu(activities_menu)
        self._build_inside_apps_menu(activities_menu)
        if settings.get_bool("NIKKI_GOLD_FEATURES"):
            self._build_gold_menu(activities_menu)

        self._build_moves_menu(menu.addMenu(_icon("moves"), "Moves"))
        self._build_appearance_menu(menu)
        self._build_settings_menu(menu.addMenu(_icon("settings"), "Settings"))
        menu.addSeparator()
        menu.addAction(_icon("help"), "Help", self._show_help)
        menu.addAction(_icon("power"), "Quit Nikki", self._quit_with_farewell)
        ui_menu_icons.apply(menu)
        ui_material.style_menu(menu)
        menu.aboutToShow.connect(self._refresh_menu)
        return menu

    def _build_menu_header(self, menu: QMenu) -> None:
        box = QWidget()
        box.setObjectName("menuHeader")
        row = QHBoxLayout(box)
        row.setContentsMargins(14, 10, 14, 8)
        row.setSpacing(12)
        row.addWidget(ui_logo.LogoBadge(36))
        col = QVBoxLayout()
        col.setSpacing(0)
        title = QLabel("Nikki")
        title.setObjectName("menuTitle")
        self._menu_status = QLabel(self._menu_status_text())
        self._menu_status.setObjectName("menuStatus")
        col.addWidget(title)
        col.addWidget(self._menu_status)
        row.addLayout(col, 1)
        self._task_pause_btn = QPushButton("Pause")
        self._task_pause_btn.setToolTip("Pause or resume the web task")
        self._task_pause_btn.clicked.connect(self._toggle_task_pause)
        self._task_pause_btn.hide()
        row.addWidget(self._task_pause_btn)
        header = QWidgetAction(menu)
        header.setDefaultWidget(box)
        menu.addAction(header)

    def _menu_status_text(self) -> str:
        if self.worker.state.muted:
            return "Muted · call her name to wake her"
        task = self._task_line()
        if task:
            return task_menu_text(task, 48)
        if not self.isVisible() and not getattr(getattr(self, "_avatar_3d_view", None), "isVisible", lambda: False)():
            return "Hidden from the desktop"
        return _MENU_STATUS.get(getattr(self, "status", "idle"), "Ready")

    def _refresh_menu(self) -> None:
        self._mute_action.setText("Unmute" if self.worker.state.muted else "Mute")
        if getattr(self, "_silent_action", None) is not None:
            self._silent_action.setChecked(tts.silent())
        if getattr(self, "_menu_status", None) is not None:
            self._menu_status.setText(self._menu_status_text())
        if getattr(self, "_avatar_visible_action", None) is not None:
            self._avatar_visible_action.setText("Hide from the desktop" if self.isVisible() else "Show on the desktop")
        self._refresh_here_menu()
        self._refresh_task_button()

    def _task_line(self) -> str | None:
        try:
            from nikki.agent import control as agent_control
            from nikki.agent import everyday

            return everyday.status_line() or (
                agent_control.status_line() if agent_control.active_runner() is not None else None)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_menu:179", _nikki_exc)
            return None

    def _refresh_task_button(self) -> None:
        button = getattr(self, "_task_pause_btn", None)
        if button is None:
            return
        from nikki.agent import control as agent_control

        runner = agent_control.active_runner()
        paused = runner is not None and runner.view()["status"] == "paused"
        button.setText("Resume" if paused else "Pause")
        button.setVisible(runner is not None)

    def _toggle_task_pause(self) -> None:
        from nikki.agent import control as agent_control

        runner = agent_control.active_runner()
        if runner is None:
            return
        paused = runner.view()["status"] == "paused"
        _ok, msg = agent_control.resume() if paused else agent_control.pause("You paused the task from the menu.")
        threading.Thread(target=tts.say, args=(msg,), daemon=True).start()

    def _refresh_here_menu(self) -> None:
        here = getattr(self, "_here_menu", None)
        if here is None:
            return
        from nikki.automation import active_context

        here.clear()
        label, actions = active_context.suggest_for_current()
        here.setTitle(f"In {label}…")
        for item_label, cmd in actions:
            if cmd.startswith("prefill:"):
                prefix = cmd[len("prefill:"):]
                here.addAction(item_label, lambda p=prefix: self._type_to_nikki(prefill=p))
            else:
                here.addAction(item_label, lambda c=cmd: self.worker.submit_command(c))

    def _build_settings_menu(self, settings_menu: QMenu) -> None:
        settings_menu.addAction("All settings in Nikki Hub…", self._open_hub_settings)
        settings_menu.addSeparator()
        self._build_behavior_menu(settings_menu)
        self._conversation_action = settings_menu.addAction("Keep listening after I answer", self._toggle_conversation_mode)
        self._conversation_action.setCheckable(True)
        self._conversation_action.setChecked(getattr(self.worker, "conversation_mode", False))
        self._silent_action = settings_menu.addAction("Silent mode (reply in text, never speak)", self._toggle_silent_mode)
        self._silent_action.setCheckable(True)
        self._silent_action.setChecked(tts.silent())
        self._follow_action = settings_menu.addAction("Follow cursor", self._toggle_cursor_follow)
        self._follow_action.setCheckable(True)
        self._follow_action.setChecked(self._cursor_follow_enabled)
        self._window_sit_action = settings_menu.addAction("Sit on windows", self._toggle_window_sit)
        self._window_sit_action.setCheckable(True)
        self._window_sit_action.setChecked(self._window_sit_enabled)
        settings_menu.addSeparator()
        self._gesture_action = settings_menu.addAction("Start gesture control", self._toggle_gesture_control)
        self._gesture_action.setCheckable(True)
        self._build_hand_play_menu(settings_menu)
        a11y_menu = settings_menu.addMenu("Accessibility Mode")
        a11y_state = getattr(self.worker.state, "accessibility", None)
        self._a11y_action = a11y_menu.addAction("Accessibility Mode", self._toggle_accessibility_mode)
        self._a11y_action.setCheckable(True)
        self._a11y_action.setChecked(bool(getattr(a11y_state, "enabled", False)))
        self._large_target_action = a11y_menu.addAction("Large targets", self._toggle_large_target_mode)
        self._large_target_action.setCheckable(True)
        self._large_target_action.setChecked(bool(getattr(a11y_state, "large_target", False)))
        a11y_menu.addAction("Calibration Wizard…", self._show_accessibility_wizard)
        settings_menu.addSeparator()
        settings_menu.addAction("Setup and API keys…", self._show_setup)
        settings_menu.addAction("Download voice models…", self._show_model_downloader)
        settings_menu.addAction("Re-enroll face…", self._reenroll_face)
        settings_menu.addSeparator()
        settings_menu.addAction("Feature status…", self._show_feature_status)
        settings_menu.addAction("Check for updates…", self._check_for_updates)
        self._crash_action = settings_menu.addAction("Send crash reports", self._toggle_crash_reports)
        self._crash_action.setCheckable(True)
        self._crash_action.setChecked(crash_reporter.get_reporter().opt_in)
        if debug_log.ENABLED:
            settings_menu.addAction("Debug: show internal state…", self._show_debug_state)

    def _build_moves_menu(self, pose_menu: QMenu) -> None:
        pose_menu.addAction("Sit in my chair", lambda: self._start_forced_pose("sit"))
        pose_menu.addAction("Check my phone", lambda: self._start_forced_pose("phone"))
        pose_menu.addAction("Play with my ball", lambda: self._start_forced_pose("ball"))
        pose_menu.addAction("Dance", lambda: self._start_forced_pose("dance"))
        pose_menu.addAction("Sleep", lambda: self._start_forced_pose("sleep"))
        pose_menu.addAction("Bow", lambda: self._start_forced_pose("bow"))
        pose_menu.addSeparator()
        routine_menu = pose_menu.addMenu("Daily routine")
        routine_menu.addAction("Morning", lambda: self._run_routine_simulation("morning", announce=True))
        routine_menu.addAction("Lunch", lambda: self._run_routine_simulation("lunch", announce=True))
        routine_menu.addAction("Afternoon", lambda: self._run_routine_simulation("afternoon", announce=True))
        routine_menu.addAction("Evening", lambda: self._run_routine_simulation("evening", announce=True))
        routine_menu.addAction("Night sleep", lambda: self._run_routine_simulation("night", announce=True))
        routine_menu.addSeparator()
        routine_menu.addAction("Whole day tour", lambda: self._run_routine_simulation("day_tour", announce=True))
        routine_menu.addAction("Wake up and stop", lambda: self._cancel_forced_pose(say_standing=True))
        sim_menu = pose_menu.addMenu("Physics moves")
        sim_menu.addAction("Jump", lambda: self._trigger_sim_action("jump"))
        sim_menu.addAction("Samba dance", lambda: self._trigger_sim_action("sim_dance"))
        sim_menu.addAction("Stumble back and recover", lambda: self._trigger_sim_action("stumble_back"))
        sim_menu.addAction("Stumble sideways", lambda: self._trigger_sim_action("stumble_side"))
        sim_menu.addAction("Soft landing", lambda: self._trigger_sim_action("land_soft"))
        sim_menu.addAction("Hard landing", lambda: self._trigger_sim_action("land_hard"))
        sim_menu.addAction("Hold balance", lambda: self._trigger_sim_action("sim_balance"))
        sim_menu.addAction("Turn left", lambda: self._trigger_sim_action("sim_turn_left"))
        pose_menu.addSeparator()
        pose_menu.addAction("Stand up", lambda: self._cancel_forced_pose(say_standing=True))

    def _open_hub_settings(self) -> None:
        self.open_app_window()
        from nikki.ui.ui_app_window import NikkiAppWindow

        NikkiAppWindow.get_instance(bubble=self, worker=self.worker).tabs.setCurrentIndex(3)

    _GAMES_MENU = [
        ("Trivia", "play trivia"),
        ("Word guess (hangman)", "play word guess"),
        ("Guess the number", "play guess the number"),
        ("Rock paper scissors", "play rock paper scissors"),
        ("Hide and seek *", "play hide and seek"),
        ("Memory cards *", "play memory cards"),
        ("Reaction time *", "play reaction time"),
        ("Quick draw *", "play quick draw"),
    ]

    def _build_games_menu(self, parent_menu: QMenu) -> None:
        """Lets a game be started from the menu instead of only by voice
        ("play trivia" etc.) -- picking one sends that exact trigger phrase
        through the normal command path (worker.submit_command), so
        gameplay afterward (answering questions, guessing letters...) still
        listens on the real mic exactly like it always has."""
        games_menu = parent_menu.addMenu("Games")
        for label, phrase in self._GAMES_MENU:
            games_menu.addAction(label, lambda p=phrase: self.worker.submit_command(p))

    _INTERVIEW_TOPICS_MENU = [
        ("Node.js", "node.js"), ("NestJS", "nestjs"), ("TypeScript", "typescript"), ("React", "react"),
        ("System Design", "system design"), ("AWS", "aws"), ("Serverless (Lambda/DynamoDB)", "serverless"),
        ("PostgreSQL", "postgresql"), ("Redis", "redis"), ("Docker", "docker"), ("DevOps", "devops"),
        ("Java", "java"), ("Python", "python"),
        ("Leadership", "leadership"), ("HR", "hr"), ("Communication", "communication"),
    ]
    _INTERVIEW_LEVELS_MENU = [
        ("Beginner", "beginner"), ("Intermediate", "intermediate"), ("Senior", "senior"), ("Lead", "lead"),
    ]
    _INTERVIEW_TYPES_MENU = [
        ("Technical", "technical"), ("HR", "hr"), ("System Design", "system design"),
        ("Coding", "coding"), ("Behavioral", "behavioral"), ("Mixed", "mixed"),
    ]

    _INSIDE_APPS_MENU = [
        ("What can I click in Notepad?", "what can I click in notepad"),
        ("What can I click in File Explorer?", "what can I click in file explorer"),
        ("What can I click in VS Code?", "what can I click in vs code"),
        ("How has it gone? (report)", "inside apps report"),
    ]

    def _build_inside_apps_menu(self, parent_menu: QMenu) -> None:
        """Built once at startup, like the rest of the menu; the on/off state
        it shows is the one this run started with (Setup changes apply after
        a restart)."""
        menu = parent_menu.addMenu("Inside Apps")
        if not ui_automation.enabled():
            menu.addAction("Off -- I can't work inside your apps yet").setEnabled(False)
            menu.addAction("Turn it on in Setup…", self._show_setup)
            return
        if not ui_automation.available():
            menu.addAction("Needs the uiautomation package (pip install uiautomation)").setEnabled(False)
            return
        for label, phrase in self._INSIDE_APPS_MENU:
            menu.addAction(label, lambda p=phrase: self.worker.submit_command(p))
        menu.addSeparator()
        menu.addAction("Click or type something… (I'll ask first)", self._type_to_nikki)

    def _build_interview_menu(self, parent_menu: QMenu) -> None:
        """Interview Buddy from the menu instead of only by voice ("start
        interview node js" etc.) -- picking an entry sends the equivalent
        trigger phrase through worker.submit_command, so the interview that
        follows (questions, listening for answers, feedback) runs on the
        real mic exactly like the voice-triggered path does. Level/type
        picks are sent as "general" topic requests -- interview.parse_config
        reads the level/type keyword back out regardless of what else is in
        the phrase, same as it does for a fully spoken request."""
        menu = parent_menu.addMenu("Interview Buddy")
        menu.addAction("Quick interview (5 min)", lambda: self.worker.submit_command("start a 5 minute interview"))
        menu.addAction("Standard interview (15 min)", lambda: self.worker.submit_command("start a 15 minute interview"))
        topic_menu = menu.addMenu("Practice a topic")
        for label, topic in self._INTERVIEW_TOPICS_MENU:
            topic_menu.addAction(label, lambda t=topic: self.worker.submit_command(f"start interview {t}"))
        level_menu = menu.addMenu("Experience level")
        for label, level in self._INTERVIEW_LEVELS_MENU:
            level_menu.addAction(label, lambda lv=level: self.worker.submit_command(f"start a 15 minute {lv} interview"))
        type_menu = menu.addMenu("Interview type")
        for label, itype in self._INTERVIEW_TYPES_MENU:
            type_menu.addAction(label, lambda ty=itype: self.worker.submit_command(f"start a 15 minute {ty} interview"))
        menu.addSeparator()
        menu.addAction("Practice my weak topic", lambda: self.worker.submit_command("practice my weak topic"))
        menu.addAction("Revise my last interview", lambda: self.worker.submit_command("revise my last interview"))
        menu.addSeparator()
        menu.addAction("Interview stats", lambda: self.worker.submit_command("interview stats"))
        menu.addAction("Interview page…", self._show_interview_dashboard)

    def _show_interview_dashboard(self) -> None:
        """The Hub's Interview page. It also opens by itself on
        interview_started (see Bubble.__init__'s bus subscriptions)."""
        self.open_hub_page("interview")

    def _build_gold_menu(self, parent_menu: QMenu) -> None:
        """Right-click menu section for Gold Buying Opportunities & Rates."""
        gold_menu = parent_menu.addMenu("Gold Buying Opportunity")
        gold_menu.addAction("Gold page…", lambda: self.open_hub_page("gold"))
        gold_menu.addSeparator()
        gold_menu.addAction("Check gold price and score", lambda: self.worker.submit_command("gold price"))
        gold_menu.addAction("Live rates (24K pure)", lambda: info.gold_opportunity(carat="24k"))
        gold_menu.addAction("Live rates (22K jewellery)", lambda: info.gold_opportunity(carat="22k"))
        gold_menu.addAction("Live rates (18K diamond)", lambda: info.gold_opportunity(carat="18k"))
        gold_menu.addSeparator()
        gold_menu.addAction("Total cost of 8 g (1 pavan)", lambda: info.gold_calculate_cost(weight_grams=8.0, carat="22k"))
        gold_menu.addAction("Total cost of 10 g (1 tola)", lambda: info.gold_calculate_cost(weight_grams=10.0, carat="22k"))
        gold_menu.addSeparator()
        gold_menu.addAction("Check target price alert", lambda: info.gold_opportunity())
        gold_menu.addAction("Run the hourly gold check", lambda: self.worker.submit_command("check gold opportunity"))


    def _toggle_accessibility_mode(self) -> None:
        a11y = getattr(self.worker.state, "accessibility", None)
        if a11y is None:
            return
        if a11y.enabled:
            a11y.disable()
        else:
            a11y.enable(large_target=True)
        self._sync_accessibility_ui()

    def _toggle_large_target_mode(self) -> None:
        a11y = getattr(self.worker.state, "accessibility", None)
        if a11y is None:
            return
        a11y.set_large_target(not a11y.large_target)
        self._sync_accessibility_ui()

    def _sync_accessibility_ui(self, **_ignored) -> None:
        a11y = getattr(self.worker.state, "accessibility", None)
        if a11y is None:
            return
        if hasattr(self, "_a11y_action") and self._a11y_action is not None:
            self._a11y_action.setChecked(a11y.enabled)
        if hasattr(self, "_large_target_action") and self._large_target_action is not None:
            self._large_target_action.setChecked(a11y.large_target)
        if hasattr(self, "_speech") and self._speech is not None and hasattr(self._speech, "set_large_target"):
            self._speech.set_large_target(a11y.large_target)
        if hasattr(self, "_gaze_overlay") and self._gaze_overlay is not None and hasattr(self._gaze_overlay, "set_large_target"):
            self._gaze_overlay.set_large_target(a11y.large_target)
        gestures = getattr(self.worker.state, "gestures", None)
        if gestures is not None and hasattr(gestures, "set_large_target"):
            gestures.set_large_target(a11y.large_target)

    def _show_accessibility_wizard(self) -> None:
        from nikki.ui.ui_accessibility_wizard import CalibrationWizardDialog
        dlg = CalibrationWizardDialog(self.worker.state, self)
        bus = getattr(self.worker, "bus", None)
        if bus is not None:
            bus.subscribe("gaze_calibration_done", dlg.model.on_gaze_calibration_done)
        dlg.exec()
        self._sync_accessibility_ui()

    def _show_model_downloader(self) -> None:
        from nikki.ui.ui_model_downloader import ModelDownloaderDialog
        ModelDownloaderDialog(parent=self).exec()

    def _check_for_updates(self) -> None:
        info_upd = updater.check_for_update()
        if info_upd is None:
            QMessageBox.information(
                self,
                "Nikki -- Updates",
                f"Nikki {version.APP_VERSION} is up to date"
                + ("." if updater.UPDATE_URL else " (no update feed configured)."),
            )
            return
        reply = QMessageBox.question(
            self,
            "Nikki -- Update Available",
            f"Nikki {info_upd.version} is available (you have {version.APP_VERSION}).\n"
            f"{info_upd.notes}\n\nDownload update now?",
        )
        if reply == QMessageBox.Yes:
            try:
                path = updater.download_update(info_upd)
            except Exception as exc:
                QMessageBox.warning(self, "Nikki -- Update Failed", f"Could not download update: {exc}")
                return
            install_reply = QMessageBox.question(
                self,
                "Nikki -- Update Ready",
                f"Downloaded and verified:\n{path}\n\n"
                "Nikki will back up your settings and memories, close, and run the installer. Continue?",
            )
            if install_reply != QMessageBox.Yes:
                return
            def _launch(cmd):
                single_instance._release()
                try:
                    subprocess.Popen(cmd)
                except BaseException:
                    single_instance.acquire_or_exit()
                    raise

            try:
                updater.start_update(path, info_upd, launch=_launch)
            except Exception as exc:
                QMessageBox.warning(
                    self, "Nikki -- Update Not Started",
                    f"The installer was not run, so nothing changed: {exc}",
                )
                return
            QApplication.quit()

    def _toggle_crash_reports(self) -> None:
        reporter = crash_reporter.get_reporter()
        enabled = reporter.set_opt_in(not reporter.opt_in)
        if hasattr(self, "_crash_action") and self._crash_action is not None:
            self._crash_action.setChecked(enabled)

    def _show_setup(self) -> None:
        """M8: the first-run form (also reopened from the menu)."""
        dialog = ui_setup.SetupDialog()
        if dialog.exec():
            line = ui_setup.save_setup(dialog.values(), self.worker.state)
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()
        else:
            ui_setup.mark_done()

    def _show_help(self) -> None:
        """Right-click menu Help: the Hub's Help page, searchable, covering
        both spoken commands (HELP_SECTIONS) and menu features
        (MENU_HELP_SECTIONS), plus a short spoken pointer."""
        threading.Thread(
            target=tts.say,
            args=("Here's everything I can do. It's all on the Help page.",),
            daemon=True,
        ).start()
        self.open_app_window()
        from nikki.ui.ui_app_window import NikkiAppWindow

        NikkiAppWindow.get_instance(bubble=self, worker=self.worker).show_guide()

    def _show_day_view(self) -> None:
        """The Hub's Today page: meetings, plan, to-dos, notes and what
        Nikki noticed today."""
        self.open_hub_page("today")

    def _show_dashboard(self) -> None:
        """The Hub's Today page, whose Looking back section holds today, this
        week and this month."""
        self.open_hub_page("today")

    def _refresh_day_view(self, **_ignored) -> None:
        from nikki.ui import ui_hub_shell
        from nikki.ui.ui_app_window import NikkiAppWindow

        win = NikkiAppWindow._instance
        page = ui_hub_shell.built(win, ui_hub_shell.TODAY_INDEX) if win is not None else None
        if page is not None and page.isVisible() and hasattr(page, "refresh"):
            page.refresh()

    def _show_conversation_history(self) -> None:
        """The Hub's History page."""
        self.open_hub_page("history")

    def _type_to_nikki(self, prefill: str = "") -> None:
        """A text fallback for when voice just isn't cooperating (noisy
        room, no mic, mishears) -- opens the floating chat input bar."""
        if hasattr(self, "_chat_bar") and self._chat_bar is not None:
            top_left = self.mapToGlobal(QPoint(0, 0))
            self._chat_bar.show_at(top_left.x() + self.width() // 2, top_left.y())
            if prefill:
                box = getattr(self._chat_bar, "_input", None) or getattr(self._chat_bar, "input", None)
                if box is not None and hasattr(box, "setText"):
                    box.setText(prefill)
                    if hasattr(box, "setCursorPosition"):
                        box.setCursorPosition(len(prefill))
                    box.setFocus()
        else:
            text, ok = QInputDialog.getText(self, "Type to Nikki", "Say something:", text=prefill)
            if ok and text.strip():
                self.worker.submit_command(text.strip())

    def _stop_all_tasks(self) -> None:
        from nikki.agent import control as agent_control

        _ok, msg = agent_control.stop_everything(via="menu")
        threading.Thread(target=tts.say, args=(msg,), daemon=True).start()

    def _look_at_screen(self) -> None:
        """Menu action: trigger Nikki's screen inspection."""
        self.worker.submit_command("look at my screen and tell me what you see")

    def _situation_hud_lines(self) -> list[str]:
        """One HUD line for what she thinks you're doing (P3): focus state and
        the guess with its confidence, only while activity insights run."""
        current = getattr(self.worker.state, "situation", None)
        if current is None:
            return []
        guess = (
            f"{current.guess.claim} ({round(current.guess.confidence * 100)}%)" if current.guess is not None else "no guess"
        )
        return [f"Situation: {current.focus_state}, {guess}"]

    def _ai_auth_status_hint(self) -> str:
        from nikki.ai import cli_brain, provider_auth

        signed_in = cli_brain.selected()
        if signed_in is not None:
            return f"Talking through your {signed_in.label} sign-in ({cli_brain.selected_model(signed_in)})"
        statuses = provider_auth.scan_all_providers(probe_cli=False)
        summary = provider_auth.summary_counts(statuses)
        return f"{summary} (NIKKI_LLM_BACKEND=local, NIKKI_LLM_API_KEY, or provider env key)"

    def _show_feature_status(self) -> None:
        """Right-click menu Feature Status: several real features (presence
        scan, app awareness, OS notifications, weather visuals...) do
        nothing at all until a specific env var is set, with no indication
        from inside the app why -- the audit's biggest "is this broken or
        just not configured?" source of confusion. Read-only (most of these
        construct their background thread in CommandWorker.__init__, so
        flipping one for real needs an env var change + restart, not a
        button here) -- this is transparency, not a live toggle."""
        rows = [
            ("Presence / room scan", presence.enabled(), "NIKKI_PRESENCE_SCAN"),
            ("App awareness (music/video/coding modes, window-sit)", app_awareness_enabled(), "NIKKI_APP_AWARENESS"),
            ("Daily activity summary (apps and projects, minutes only)", activity_insights_enabled(),
             "NIKKI_ACTIVITY_INSIGHTS=true (needs NIKKI_APP_AWARENESS)"),
            ("OS notifications", notifications.enabled(), "NIKKI_NOTIFICATIONS (+ winrt-* packages + a one-time Windows consent prompt)"),
            ("Ask Nikki (AI fallback)", llm.available(),
             self._ai_auth_status_hint()),
            ("Face-auth gate", AUTH_REQUIRED, "NIKKI_AUTH_REQUIRED"),
            ("Weather visuals / briefing weather", bool(config.home_location() if hasattr(config, "home_location") else HOME_LOCATION), "NIKKI_HOME_LOCATION"),
            ("Downloads-folder reactions", dev_watch.downloads_watch_enabled(), "NIKKI_DOWNLOAD_WATCH"),
            ("Build-status reactions", bool(dev_watch.build_status_file()), "NIKKI_BUILD_STATUS_FILE"),
            (f"Working inside apps ({', '.join(sorted(ui_policy.allowed_apps())) or 'no apps allowed'})",
             ui_automation.enabled() and ui_automation.available(),
             "NIKKI_UI_AUTOMATION or switch it on in Setup..., + pip install uiautomation"),
        ]
        lines = [
            f"{'ON ' if on else 'OFF'} -- {label}" + ("" if on else f"  (set {var} in .env)")
            for label, on, var in rows
        ]
        conversation = getattr(self.worker, "conversation_mode", False)
        lines.append(f"{'ON ' if conversation else 'OFF'} -- Keep listening after I answer "
                     "(menu toggle; NIKKI_CONVERSATION_MODE sets the default)")
        lines.append(f"{'ON ' if tts.silent() else 'OFF'} -- Silent mode, replies in text only "
                     '(say "silent mode" / "speak again", or NIKKI_SILENT_MODE)')
        hotkey = getattr(self, "_talk_hotkey", None)
        hotkey_status = hotkey.status if hotkey is not None else "off"
        lines.append(f"{'ON ' if hotkey_status.startswith('on') else 'OFF'} -- Talk hotkey ({hotkey_status}; "
                     "set NIKKI_TALK_HOTKEY, e.g. ctrl+alt+n, or off)")
        guard_state = "ON" if self.worker.state.guard_mode else "OFF"
        lines.append(f'{guard_state} -- Guard mode (voice: "guard mode on"/"off"; needs Presence scan ON)')
        hand = self.worker.state.hand_play
        lines.append(
            f"{'ON ' if hand.running else 'OFF'} -- Hand play, {hand.mode} mode "
            '(right-click "Start hand play", or say "start hand play")'
        )
        lines.append(f"Performance -- {resources.describe()} (NIKKI_PERFORMANCE_PROFILE=low/balanced/high overrides)")
        sensitive = settings.privacy_report()
        lines.append("")
        lines.append("Privacy -- switched on right now:" if sensitive else "Privacy -- nothing is watching or sending anything extra.")
        lines.extend(f"  * {line}" for line in sensitive)
        box = QMessageBox(self)
        box.setWindowTitle("Nikki -- Feature Status")
        box.setText("\n".join(lines))
        box.setIcon(QMessageBox.Information)
        box.exec()

    def _show_debug_state(self) -> None:
        """NIKKI_DEBUG-only right-click menu entry (Phase 0 of the Character
        2.0 plan): a read-only snapshot of everything the Character Brain
        will eventually reason over -- current status/mood, the needs
        vector, affection score/level, personality traits, guard/focus
        flags -- plus the most recent logged mood/need/affection/state/
        reaction/memory/speech events (nikki/core/debug_log.py), so behavior
        before and after a character-system change can actually be compared
        instead of guessed at."""
        state = self.worker.state
        who = character.identity()
        activity = social_awareness.classify_activity(self.worker.context.focus_mode, datetime.now().hour)
        lines = [
            f"Identity: {who.name} -- {who.social_style}",
            f"Core values: {', '.join(who.core_values)}",
            f"Quirks: {', '.join(who.quirks)}",
            "",
            f"Status: {self.status}    Mood: {self.mood}",
            f"Needs: {state.needs.snapshot()}",
            f"Affection: {round(state.affection.score, 1)} ({state.affection.level})",
            f"Milestones reached: {sorted(state.relationship_memory.all_reached())}",
            f"Semantic facts: {len(state.semantic_memory.facts())}    Episodic entries (7d): {len(state.episodic_memory.entries_since(7 * 86400))}",
            f"Animation gaps (Phase 12, new art needed): {[e.name for e in animation_registry.gaps()]}",
            f"Personality: {state.personality.traits()}",
            f"Guard mode: {state.guard_mode}    Focus until: {state.focus_until}    Muted: {state.muted}",
            f"Current goal: {state.daily_life.current_goal}",
            f"Activity: {activity}    Interaction policy: {social_awareness.policy_for(activity)}",
            f"Active mood bias (recent events): {state.emotional_events.bias_weights()}",
            "",
            "Recent debug events:",
            debug_log.format_recent(40),
        ]
        box = QMessageBox(self)
        box.setWindowTitle("Nikki -- Debug: Internal State")
        box.setText("\n".join(lines))
        box.setIcon(QMessageBox.Information)
        box.exec()

    def _debug_hud_lines(self) -> list[str]:
        """Character 2.0 Phase 14: the plan's own live "NIKKI DEBUG" panel
        layout (state/mood/needs/affection/relationship/context/goal/last
        event/decision/reason) -- condensed from the same state
        _show_debug_state already reads, not a new data source. Pure
        (no Qt), so it's testable without a running app; _poll_debug_hud
        is the only caller that touches the widget itself.

        The "Performance" block is the Nikki Performance Controller's live
        readout: while a line is actually playing it shows the ONE decision
        that drove it (emotion, body action, priority tier, intensity, and
        the spoken text) plus the sprite action rendering right now -- so
        you can watch the controller pick a performance and see voice/body/
        face follow it. Idle = dashes, and the Sprite line still shows the
        resting action."""
        state = self.worker.state
        needs_v = state.needs.snapshot()
        activity = social_awareness.classify_activity(self.worker.context.focus_mode, datetime.now().hour)
        goal = state.daily_life.current_goal
        decision, reason = debug_log.last_decision()
        perf = tts.current_performance
        live = tts.is_speaking() and perf is not None
        if live:
            emotion_str = perf.mood.capitalize() if perf.mood else "-"
            intensity_str = f"{perf.intensity:.2f}" if perf.intensity is not None else "-"
            body_str = perf.body or "-"
            tier_str = perf.priority or "-"
            shown = perf.text if len(perf.text) <= 52 else perf.text[:49] + "..."
            line_str = f'"{shown}"'
        else:
            emotion_str = intensity_str = body_str = tier_str = line_str = "-"
        return [
            "NIKKI DEBUG",
            "",
            f"State: {self.status.upper()}",
            f"Mood: {self.mood.capitalize()}",
            self._feeling_hud_line(),
            *self._director_hud_lines(),
            "",
            "Performance:",
            f"  Emotion: {emotion_str}   Intensity: {intensity_str}",
            f"  Body: {body_str}   Tier: {tier_str}",
            f"  Sprite: {getattr(self, '_action', 'idle')}",
            f"  Line: {line_str}",
            f"  Latency: {latency.describe()}",
            f"  Turn: {self.worker.orchestrator.trace.describe_last()}",
            "",
            f"Energy: {needs_v.get('energy', 0):.0f}",
            f"Curiosity: {needs_v.get('curiosity', 0):.0f}",
            f"Stress: {needs_v.get('stress', 0):.0f}",
            f"Affection: {round(state.affection.score)}",
            f"Relationship: {state.affection.level.capitalize()}",
            "",
            f"Context: {activity}",
            f"Goal: {goal.replace('_', ' ').title() if goal else 'None'}",
            *self._situation_hud_lines(),
            *self._agenda_hud_lines(),
            *self._camera_hud_lines(),
            "",
            "Last Event:",
            debug_log.last_event_line(),
            "",
            "Decision:",
            decision,
            "",
            "Reason:",
            reason or "(none yet)",
        ]

    def _feeling_hud_line(self) -> str:
        """The emotion engine's live state: a caused reaction with its
        strength, time left and why, or the plain baseline."""
        engine = getattr(self.worker.state, "emotion", None)
        felt = getattr(engine, "state", None)
        if felt is None or not felt.reacting:
            return "  Feeling: baseline (no live reaction)"
        left = max(0, round(felt.until - time.monotonic()))
        settling = ", settling" if felt.settling else ""
        return f"  Feeling: {felt.mood} {engine.intensity():.2f}, {left}s left{settling} -- {felt.reason}"

    def _agenda_hud_lines(self) -> list[str]:
        """M2: what the agenda is holding and why, and how much Nikki has
        said unprompted in the last hour."""
        agenda = getattr(self.worker.state, "agenda", None)
        if agenda is None:
            return []
        waiting = len(agenda.pending())
        holds = ", ".join(f"{reason} {n}" for reason, n in sorted(agenda.last_holds.items())) or "-"
        stats = agenda.stats
        return [
            f"Agenda: {waiting} waiting (held: {holds})",
            f"  said {stats['delivered']}  merged {stats['merged']}  expired {stats['expired']}"
            f"  unprompted/hr {agenda.lines_last_hour()}",
        ]

    def _poll_debug_hud(self) -> None:
        """Called every anim tick (see ui_animation.py._on_anim_tick) when
        NIKKI_DEBUG is on -- same "poll an always-available secondary
        widget on the existing tick" pattern SpeechBubble already uses, no
        new timer. DebugHUD.show_lines is itself a no-op repaint when
        nothing changed, so this is cheap even at ~30fps."""
        if self._debug_hud is not None:
            self._debug_hud.show_lines(self._debug_hud_lines())

    def _build_appearance_menu(self, parent_menu: QMenu) -> None:
        """Avatar/outfit/size/speed -- exclusive-choice submenus under one
        "Appearance" submenu of parent_menu, each backed by a QActionGroup so
        picking one option unchecks the others, current selection pre-checked
        from the persisted store. Built via parent_menu.addMenu("title")
        (not a standalone QMenu attached after the fact) so Qt parents the
        submenu correctly."""
        appearance = self.worker.state.appearance
        menu = parent_menu.addMenu(_icon("palette"), "Appearance")
        self._avatar_visible_action = menu.addAction("Hide from the desktop", self.toggle_avatar_visible)
        menu.addSeparator()

        avatar_menu = menu.addMenu("Avatar")
        avatar_group = QActionGroup(self)
        avatar_group.setExclusive(True)
        wearing_3d = self._avatar_3d is not None
        for model, label in self._avatar_3d_models():
            action = avatar_menu.addAction(label, lambda m=model: self._set_avatar_3d(m))
            action.setCheckable(True)
            action.setChecked(wearing_3d and appearance.avatar_3d_model == model)
            avatar_group.addAction(action)
        avatar_menu.addSeparator()
        for name in sprites.available_skins():
            label = "Nikki (classic)" if name == sprites.BUILTIN_SKIN else name.title()
            action = avatar_menu.addAction(label, lambda n=name: self._set_skin(n))
            action.setCheckable(True)
            action.setChecked(not wearing_3d and appearance.skin_name == name)
            avatar_group.addAction(action)

        outfit_menu = menu.addMenu("Outfit")
        outfit_group = QActionGroup(self)
        outfit_group.setExclusive(True)
        for label, value in (("None", None), ("Hat", "hat"), ("Bowtie", "bowtie")):
            action = outfit_menu.addAction(label, lambda v=value: self._set_outfit(v))
            action.setCheckable(True)
            action.setChecked(appearance.accessory == value)
            outfit_group.addAction(action)

        size_menu = menu.addMenu("Size")
        size_group = QActionGroup(self)
        size_group.setExclusive(True)
        for label, value in (("Small", "small"), ("Normal", "normal"), ("Large", "large")):
            action = size_menu.addAction(label, lambda v=value: self._set_size(v))
            action.setCheckable(True)
            action.setChecked(appearance.size_name == value)
            size_group.addAction(action)

        speed_menu = menu.addMenu("Walking speed")
        speed_group = QActionGroup(self)
        speed_group.setExclusive(True)
        for label, value in (("Slow", "slow"), ("Normal", "normal"), ("Fast", "fast")):
            action = speed_menu.addAction(label, lambda v=value: self._set_speed(v))
            action.setCheckable(True)
            action.setChecked(appearance.speed_name == value)
            speed_group.addAction(action)

        if not config.is_frozen():
            menu.addSeparator()
            menu.addAction("3D Nikki companion…", self._open_3d_companion_window)

    def _open_3d_companion_window(self) -> None:
        """Launch or focus the interactive 3D Nikki Companion."""
        try:
            from scripts.preview_3d import PreviewWindow
            if not hasattr(self, "_preview_3d_win") or self._preview_3d_win is None or not self._preview_3d_win.isVisible():
                self._preview_3d_win = PreviewWindow()
                self._preview_3d_win.show()
            else:
                self._preview_3d_win.raise_()
                self._preview_3d_win.activateWindow()
        except Exception as e:
            debug_log.log("ui", error=f"Failed to open 3D companion: {e}")
            self.open_app_window()

    _BEHAVIOR_PRESET_LABELS = (
        ("Quiet Nikki", "quiet"),
        ("Balanced Nikki", "balanced"),
        ("Playful Nikki", "playful"),
        ("Very Social Nikki", "very_social"),
    )

    def _build_behavior_menu(self, parent_menu: QMenu) -> None:
        """Character 2.0 Phase 13: the plan's four named presets (Quiet/
        Balanced/Playful/Very Social Nikki), each only setting
        user_controls.py's speech/interaction/autonomous-behavior weights
        -- never personality/identity, so a Quiet Nikki and a Very Social
        Nikki with the same birth chart are still recognizably the same
        pet, just paced differently."""
        controls = self.worker.state.user_controls
        menu = parent_menu.addMenu("Behavior")
        group = QActionGroup(self)
        group.setExclusive(True)
        current = controls.current_preset()
        for label, name in self._BEHAVIOR_PRESET_LABELS:
            action = menu.addAction(label, lambda n=name: self._set_behavior_preset(n))
            action.setCheckable(True)
            action.setChecked(current == name)
            group.addAction(action)

    def _set_behavior_preset(self, name: str) -> None:
        self.worker.state.user_controls.apply_preset(name)

    @staticmethod
    def _avatar_3d_models() -> tuple[tuple[str, str], ...]:
        try:
            from nikki.avatar.avatar_3d import MODELS, installed_models
        except ImportError:
            return ()
        installed = installed_models()
        return tuple((key, label) for key, label in MODELS if key in installed)

    def _set_skin(self, name: str) -> None:
        """Avatar menu pick of a 2D sheet: persist it and switch to it live
        (ui_avatar_3d.py's _apply_avatar_mode swaps the sprite sheet, takes
        off the 3D model if she was wearing one, and nudges her back to idle
        so the new look shows immediately)."""
        if name not in sprites.available_skins():
            return
        appearance = self.worker.state.appearance
        appearance.set_skin(name)
        appearance.set_avatar_mode("2d")
        self._apply_avatar_mode()

    def _set_outfit(self, accessory: str | None) -> None:
        self.worker.state.appearance.set_accessory(accessory)
        self.update()

    def _set_size(self, size: str) -> None:
        self.worker.state.appearance.set_size(size)
        self._resize_keeping_feet(self.worker.state.appearance.size_scale)

    def _set_speed(self, speed: str) -> None:
        self.worker.state.appearance.set_speed(speed)

    def _do_app_exit(self) -> None:
        """Clean shutdown of all UI and background subsystems followed by process exit."""
        supervisor.note_quit()
        try:
            if hasattr(self, "_talk_hotkey") and self._talk_hotkey:
                self._talk_hotkey.stop()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_menu:939", _nikki_exc)
        try:
            if hasattr(self, "worker") and self.worker:
                self.worker.submit_quit()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_menu:944", _nikki_exc)
        try:
            from nikki.ai import local_brain
            local_brain.stop()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_menu:949", _nikki_exc)
        try:
            self.hide()
            if getattr(self, "_avatar_3d_view", None):
                self._avatar_3d_view.hide()
            if getattr(self, "_app_window", None):
                self._app_window.close()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_menu:957", _nikki_exc)
        QApplication.quit()
        def _hard_exit():
            time.sleep(0.8)
            os._exit(0)
        threading.Thread(target=_hard_exit, daemon=True).start()

    def _quit_with_farewell(self) -> None:
        """A wave + goodbye line before the app actually exits, instead of
        just vanishing mid-animation -- the one path both the tray/menu Quit
        action and the voice "exit" command funnel through. Guarded so a
        second trigger (e.g. clicking Quit twice) doesn't restart the delay
        or speak over itself."""
        if self._farewell_started:
            return
        self._farewell_started = True
        supervisor.note_quit()

        visible = self.isVisible() or (getattr(self, "_avatar_3d_view", None) and self._avatar_3d_view.isVisible())
        if visible:
            if sprites.WAVE:
                self._forced_action = "wave"
                self._forced_until = time.monotonic() + _FAREWELL_DELAY_S
                self._set_action("wave", sprites.WAVE)
            elif sprites.BOW:
                self._forced_action = "bow"
                self._forced_until = time.monotonic() + _FAREWELL_DELAY_S
                self._set_action("bow", sprites.BOW)
            line = signature_behaviors.maybe_signature_line(
                "goodbye", self.worker.state.personality.traits()
            ) or random.choice(_FAREWELL_LINES)
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()
            delay_ms = int(_FAREWELL_DELAY_S * 1000)
        else:
            delay_ms = 100

        QTimer.singleShot(delay_ms, self._do_app_exit)

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(ui_logo.tray_icon("idle"), self)
        tray.setContextMenu(self._menu)
        tray.setToolTip(self._tooltip_text())
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick or reason == QSystemTrayIcon.Trigger:
            self.open_app_window()

    def open_app_window(self) -> None:
        from nikki.ui.ui_app_window import NikkiAppWindow
        win = NikkiAppWindow.get_instance(bubble=self, worker=self.worker)
        win.show()
        win.raise_()
        win.activateWindow()

    def open_hub_page(self, name: str) -> None:
        from nikki.ui import ui_hub_shell
        from nikki.ui.ui_app_window import NikkiAppWindow

        self.open_app_window()
        win = NikkiAppWindow.get_instance(bubble=self, worker=self.worker)
        if win.isMinimized():
            win.showNormal()
        ui_hub_shell.open_page(win, name)

    def toggle_avatar_visible(self) -> None:
        if hasattr(self, "set_avatar_visible"):
            self.set_avatar_visible(not self.isVisible())
        else:
            self.setVisible(not self.isVisible())

    def _tooltip_text(self) -> str:
        """The tray tooltip carries the needs vector plus any recent sensor
        context (music playing, a notification, low battery), so the pet's
        inner state is visible even while it's just sitting there. Called on
        build and refreshed on each 60s background tick."""
        v = self.worker.state.needs.snapshot()
        parts = " ".join(f"{name} {round(value)}" for name, value in v.items())
        context = mood_weighting.context_summary(self.worker.state.recent_events)
        if context:
            parts = f"{parts} · {context}"
        doing = f", {self._director.profile.label}" if self._director is not None else ""
        return f"Nikki ({self.mood}{doing}) — {parts}"

    def _refresh_tray_tooltip(self, **_ignored) -> None:
        self.tray.setToolTip(self._tooltip_text())

    def contextMenuEvent(self, event) -> None:
        self._menu.exec(event.globalPos())

    def _toggle_mute(self) -> None:
        state = self.worker.state
        state.muted = not state.muted
        state.focus_until = None
        if not state.muted:
            state.muted_by_meeting = False
            self._muted_by_pose = False
        if getattr(self, "_mute_action", None) is not None:
            self._refresh_menu()
        bus = getattr(self.worker, "bus", None)
        if bus is not None:
            bus.publish("mute_changed", muted=state.muted)
        owner_name = settings.get_str("NIKKI_OWNER_NAME") or config.OWNER_NAME
        wake_line = f"I'm back, {owner_name}." if owner_name and owner_name != "Boss" else "I'm back."
        threading.Thread(
            target=tts.say,
            args=("Muted, call my name to wake me." if state.muted else wake_line,),
            daemon=True,
        ).start()

    def _toggle_gesture_control(self) -> None:
        gestures = self.worker.state.gestures
        if gestures.running:
            gestures.stop()
            tts.say("Gesture control off.")
        else:
            self.worker.state.hand_play.stop()
            gestures.start()
            tts.say("Gesture control on. Turn your head to steer, pinch to click. Corner of the screen aborts.")
        self._sync_gesture_action()

    def _on_gesture_control_stopped(self, reason: str = "stopped") -> None:
        """gestures.py's GESTURE_CONTROL_STOPPED_EVENT -- "Gesture control
        on" is said before the camera opens, so say so when it never did,
        or when it stopped delivering frames mid-session."""
        line = {
            "no_camera": "I couldn't open the camera, so gesture control is off.",
            "camera_lost": "I couldn't get the camera back, so gesture control is off.",
        }.get(reason)
        if line:
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()
        if reason == "no_mediapipe":
            from nikki.ui import ui_packs

            threading.Thread(target=tts.say, args=("Gesture control needs a one-time download first.",), daemon=True).start()
            ui_packs.offer(None, "gestures", self.worker.state.gestures.start)
        self._sync_gesture_action()

    def _on_gesture_notice(self, event: str) -> None:
        """M8: say why gesture control paused or what the camera is doing.
        Each notice at most once a minute, so a flickering camera or someone
        walking back and forth behind you doesn't turn into chatter."""
        line = _GESTURE_NOTICES.get(event)
        now = time.monotonic()
        last = getattr(self, "_gesture_notice_at", {})
        if not line or now - last.get(event, -1e9) < _GESTURE_NOTICE_GAP_S:
            return
        last[event] = now
        self._gesture_notice_at = last
        threading.Thread(target=tts.say, args=(line,), daemon=True).start()

    def _camera_hud_lines(self) -> list[str]:
        """M8: live gesture-control cost, for spotting a slow camera or a
        CPU-hungry session."""
        gestures = getattr(self.worker.state, "gestures", None)
        if not getattr(gestures, "running", False):
            return ["Camera: off"]
        stats = getattr(gestures, "stats", {})
        if getattr(self, "_process", None) is None:
            self._process = psutil.Process()
        paused = "  PAUSED (someone else in view)" if getattr(gestures, "paused_for_others", False) else ""
        return [
            f"Camera: {stats.get('fps', 0):.0f} fps  {stats.get('step_ms', 0):.0f} ms/frame"
            f"  faces {stats.get('faces', 0)}{paused}",
            f"Nikki CPU: {self._process.cpu_percent(None):.0f}%",
        ]

    def _sync_gesture_action(self) -> None:
        running = self.worker.state.gestures.running
        self._gesture_action.setChecked(running)
        self._gesture_action.setText("Stop gesture control" if running else "Start gesture control")

    def _toggle_cursor_follow(self) -> None:
        self._cursor_follow_enabled = self._follow_action.isChecked()
        settings.save("NIKKI_CURSOR_FOLLOW", self._cursor_follow_enabled)
        if not self._cursor_follow_enabled and self._following:
            self._cursor_mode = None
            self._finish_follow()

    def _toggle_silent_mode(self) -> None:
        self.set_silent_mode(self._silent_action.isChecked())

    def set_silent_mode(self, on: bool) -> None:
        on = bool(on)
        action = getattr(self, "_silent_action", None)
        if action is not None and action.isChecked() != on:
            action.setChecked(on)
        if on == tts.silent():
            return
        tts.set_silent(on)
        bus = getattr(self.worker, "bus", None)
        if bus is not None:
            bus.publish("silent_mode_changed", on=on)
        line = "Silent mode on. I'll answer in text." if on else "Okay, I'm talking again."
        threading.Thread(target=tts.say, args=(line,), daemon=True).start()

    def _toggle_conversation_mode(self) -> None:
        self.set_conversation_mode(self._conversation_action.isChecked())

    def set_conversation_mode(self, on: bool) -> None:
        self.worker.conversation_mode = on
        settings.save("NIKKI_CONVERSATION_MODE", on)
        action = getattr(self, "_conversation_action", None)
        if action is not None and action.isChecked() != on:
            action.setChecked(on)

    def _toggle_window_sit(self) -> None:
        self._window_sit_enabled = self._window_sit_action.isChecked()
        settings.save("NIKKI_WINDOW_SIT", self._window_sit_enabled)
        if not self._window_sit_enabled and self._sitting_on_window:
            self._leave_window_seat()

    def _reenroll_face(self) -> None:
        if not permissions.is_granted("camera_access"):
            QMessageBox.information(
                self,
                "Camera Permission Required",
                "Camera access is currently disabled. Allow 'Camera' in Nikki Hub > Settings first.",
            )
            return
        name, ok = QInputDialog.getText(self, "Enroll face", "Name for this face:")
        name = name.strip()
        if not ok or not name:
            return
        tts.say(f"Look at the camera for a few seconds, {name}.")

        def _capture() -> None:
            added, reason = face_auth.learn_face(name)
            if added > 0 and reason == face_auth.MATCHED:
                tts.say(f"Got it, {name}. I updated your face recognition.")
            else:
                tts.say("I couldn't see a face clearly enough to enroll. Please try in brighter light.")

        threading.Thread(target=_capture, daemon=True).start()

    def _trigger_sim_action(self, action: str) -> None:
        """Trigger a physics or simulation motion directly on the avatar."""
        self._halt_activity()
        dur = 3.2 if action in ("sim_turn_left", "sim_dance", "sim_balance", "dance") else 2.2
        if hasattr(self, "_start_sim_action"):
            self._start_sim_action(action, duration_s=dur, caption=f"Sim action: {action}")
            print(f"Nikki: Triggered physics action '{action}'", flush=True)
        elif hasattr(self, "_avatar_3d") and self._avatar_3d is not None:
            self._set_action(action, sprites.IDLE, on_done=lambda: self._set_action("idle", sprites.IDLE))
            if hasattr(self, "_sync_avatar_3d"):
                self._sync_avatar_3d()
            print(f"Nikki: Triggered physics action '{action}'", flush=True)
        else:
            self._bounce_start = time.monotonic()

    def _start_forced_pose(self, name: str, duration_s: float | None = None, speak: bool = True) -> None:
        """Menu and UI commands (sit/dance/sleep/bow/phone/ball/wait): hold that pose
        for `duration_s` (or 5-10 minutes by default) regardless of the normal
        wander/mood cycle.
        Picking the pet up cancels it early and returns to normal behavior.
        Works mid-conversation too: the pose is applied without touching
        `status`, which belongs to the worker's listen/think/speak cycle."""
        self._is_wandering = False
        self._wander_target = None
        self._patrol_facing = None
        self._turning = False
        self._walk_origin = None
        self._reversed = False
        self._reverse_roll = None
        self._following = False
        self._follow_until = 0.0
        self._sitting = False
        self._on_action_done = None
        self._forced_action = name
        self._forced_clip = None
        hold_s = float(duration_s) if duration_s is not None and duration_s > 0 else random.uniform(*_FORCED_POSE_DURATION_S)
        self._forced_until = time.monotonic() + hold_s
        self._apply_forced_pose()
        if hasattr(self, "_sync_avatar_3d"):
            self._sync_avatar_3d()
        self._muted_by_pose = (name == "sleep") and not self.worker.state.muted
        if self._muted_by_pose:
            self.worker.state.muted = True
        if speak:
            line = _FORCED_POSE_LINES.get(name, "Okay!")
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()

    def _apply_forced_pose(self) -> None:
        if self._forced_clip:
            self._set_action(self._forced_action, self._forced_clip)
        elif self._forced_action in ("sit", "sitting"):
            self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
        elif self._forced_action == "phone":
            self._set_action("phone", sprites.IDLE)
        elif self._forced_action == "ball":
            self._set_action("ball", sprites.PLAYFUL or sprites.IDLE)
        elif self._forced_action == "dance":
            self._set_action("dance", sprites.DANCE if sprites.DANCE else self._walk_clip())
        elif self._forced_action == "wave" and sprites.gesture_clip("WAVE"):
            self._set_action("wave", sprites.gesture_clip("WAVE"))
        elif self._forced_action == "sleep" and sprites.SLEEPY:
            self._set_action("sleepy", sprites.SLEEPY)
        elif self._forced_action == "bow" and sprites.BOW:
            self._set_action("bow", sprites.BOW[-1:])
        elif self._forced_action == "wait":
            self._set_action("idle", sprites.IDLE)
        else:
            self._set_action("idle", sprites.IDLE)

    def _cancel_forced_pose(self, say_standing: bool = False) -> None:
        """Ends a forced pose and lets normal idle/wander resume.

        Called implicitly all the time (every pick-up, the pose timer, "follow
        me", hand play), so with no forced pose holding it does nothing. An
        explicit "Stand Up" (say_standing=True) also gets her out of a seat she
        took on her own."""
        was_forced = self._forced_action is not None
        was_seated = bool(getattr(self, "_sitting", False) or getattr(self, "_sitting_on_window", False))
        was_sleeping = bool(getattr(self, "_night_sleeping", False) or getattr(self, "_os_idle_napping", False))
        was_simulating = bool(getattr(self, "_sim_action", None) or getattr(self, "_sim_sequence_name", None))
        if not was_forced and not (say_standing and (was_seated or was_sleeping or was_simulating)):
            return
        if hasattr(self, "_cancel_sim_sequence"):
            self._cancel_sim_sequence()
        self._night_sleeping = False
        self._os_idle_napping = False
        if getattr(self, "_muted_by_pose", False):
            self.worker.state.muted = False
            self._muted_by_pose = False
        self._forced_action = None
        self._forced_clip = None
        self._forced_until = 0.0
        self._sitting = False
        if getattr(self, "_sitting_on_window", False):
            if hasattr(self, "_leave_window_seat"):
                self._leave_window_seat()
            else:
                self._sitting_on_window = False
        self._set_action("idle", sprites.IDLE)
        if hasattr(self, "_sync_avatar_3d"):
            self._sync_avatar_3d()
        if say_standing:
            threading.Thread(target=tts.say, args=("Standing up!",), daemon=True).start()
        if self._focus_mode in ("music", "video"):
            self._enter_quiet_sit_mode(self._focus_mode)
