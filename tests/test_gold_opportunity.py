"""Tests for the Gold Opportunity analysis module."""

import unittest
from datetime import datetime, timedelta, timezone

import pytest

from nikki.companion import gold_opportunity
from nikki.companion.gold_opportunity import GoldWatcher, analyze_gold_opportunity, calculate_smart_buy_score, evaluate_gold_notifications, fetch_gold_price_history, get_daily_price_drops, get_drop_from_peaks, get_moving_average_signals, get_suggested_action, get_time_based_lows, gold_opportunity_summary_text, run_hourly_gold_check


@pytest.fixture(autouse=True)
def _no_live_price(monkeypatch):
    """History is built around the module's 8450 baseline, not today's
    scraped goodreturns.in rate -- offline, and the same numbers every run."""
    monkeypatch.setattr(gold_opportunity, "fetch_live_hyderabad_gold_price", lambda **_k: None)


class TestGoldOpportunity(unittest.TestCase):

    def test_time_based_lows(self):
        history = fetch_gold_price_history(days=365, override_current_price=8000.0)
        lows = get_time_based_lows(history)

        self.assertIn("low_24h", lows)
        self.assertIn("low_7d", lows)
        self.assertIn("low_30d", lows)
        self.assertIn("low_90d", lows)
        self.assertIn("low_1y", lows)
        self.assertEqual(lows["current_price"], 8000.0)

    def test_daily_price_drops(self):
        history = fetch_gold_price_history(days=30)
        # Set all records prior to current hour to 10000.0, and current to 9600.0 (4% drop)
        for item in history[:-1]:
            item["price"] = 10000.0
        history[-1]["price"] = 9600.0
        
        drops = get_daily_price_drops(history)
        self.assertEqual(drops["drop_pct"], 4.0)
        self.assertTrue(drops["alerts"]["drop_2pct"])
        self.assertTrue(drops["alerts"]["drop_3pct"])
        self.assertFalse(drops["alerts"]["drop_5pct"])
        self.assertFalse(drops["alerts"]["drop_10pct"])


    def test_drop_from_peaks(self):
        history = fetch_gold_price_history(days=365)
        peaks = get_drop_from_peaks(history)

        self.assertIn("high_30d", peaks)
        self.assertIn("high_90d", peaks)
        self.assertIn("all_time_high", peaks)
        self.assertGreaterEqual(peaks["high_30d"]["peak_price"], peaks["current_price"])

    def test_moving_average_signals(self):
        history = fetch_gold_price_history(days=365)
        ma = get_moving_average_signals(history)

        self.assertIn("ma30", ma)
        self.assertIn("ma90", ma)
        self.assertIn("ma200", ma)
        self.assertIsInstance(ma["total_buy_signals"], int)

    def test_smart_buy_score(self):
        history = fetch_gold_price_history(days=365)
        score_data = calculate_smart_buy_score(history)

        self.assertTrue(0 <= score_data["score"] <= 100)
        self.assertIn(score_data["category"], ["Excellent Buy", "Good Buy", "Fair", "Expensive"])
        self.assertIn(score_data["color"], ["emerald", "green", "amber", "rose"])
        self.assertIn("breakdown", score_data)

    def test_suggested_action(self):
        history = fetch_gold_price_history(days=365)
        action = get_suggested_action(history)

        self.assertIsInstance(action, str)
        self.assertTrue(action.startswith("💰"))

    def test_notifications_evaluation(self):
        history = fetch_gold_price_history(days=365, override_current_price=8000.0)
        notifications = evaluate_gold_notifications(history, target_price=8500.0)

        self.assertIsInstance(notifications, list)
        target_alerts = [n for n in notifications if n["type"] == "TARGET_PRICE_REACHED"]
        self.assertGreaterEqual(len(target_alerts), 1)
        self.assertIn("below your target price", target_alerts[0]["message"])

    def test_full_analysis(self):
        result = analyze_gold_opportunity(target_price=8500.0)

        self.assertIn("current_price", result)
        self.assertIn("smart_buy_score", result)
        self.assertIn("suggested_action", result)
        self.assertIn("time_based_lows", result)
        self.assertIn("daily_drops", result)
        self.assertIn("drop_from_peaks", result)
        self.assertIn("moving_averages", result)

        summary = gold_opportunity_summary_text()
        self.assertIn("Smart Buy Score is", summary)


    def test_gold_watcher_hourly(self):
        analysis = run_hourly_gold_check(target_price=8500.0)
        self.assertIn("current_price", analysis)

        watcher = GoldWatcher(target_price=8500.0, poll_interval_hours=0.01)
        watcher.start()
        res = watcher.check_now()
        self.assertIn("smart_buy_score", res)
        watcher.stop()


# -- honesty about what is live and what is simulated ------------------------------


def test_summary_states_the_live_price_and_that_the_history_is_simulated(monkeypatch):
    monkeypatch.setattr(gold_opportunity, "fetch_live_hyderabad_gold_price", lambda **_k: 8123.0)
    analysis = analyze_gold_opportunity()
    summary = gold_opportunity_summary_text()

    assert analysis["price_is_live"] is True and analysis["history_is_simulated"] is True
    assert analysis["current_price"] == 8123.0
    assert "Current Gold Price in Hyderabad (24K) is" in summary
    assert gold_opportunity.SIMULATION_NOTE in summary


def test_a_failed_live_fetch_is_called_a_placeholder_not_presented_as_the_price():
    analysis = analyze_gold_opportunity()  # the autouse fixture makes the live fetch fail
    summary = gold_opportunity_summary_text()

    assert analysis["price_is_live"] is False
    assert "couldn't fetch today's live rate" in summary and "placeholder" in summary
    assert "Current Gold Price in" not in summary
    assert gold_opportunity.SIMULATION_NOTE in summary


def test_the_dashboard_says_it_is_a_simulation():
    from pathlib import Path

    html = (Path(gold_opportunity.__file__).resolve().parents[2] / "gold_dashboard.html").read_text(encoding="utf-8")
    assert "Simulated data" in html and "Real-Time Price Analytics" not in html


if __name__ == "__main__":
    unittest.main()
