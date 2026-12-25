"""Tests for the Gold Opportunity analysis module."""

import unittest
from unittest import mock

import pytest

from nikki.companion import gold_opportunity
from nikki.companion.gold_opportunity import (
    GoldWatcher,
    analyze_gold_opportunity,
    calculate_gold_total,
    calculate_smart_buy_score,
    convert_gold_price,
    evaluate_gold_notifications,
    fetch_gold_price_history,
    get_carat_rates,
    get_city_comparison,
    get_daily_price_drops,
    get_drop_from_peaks,
    get_moving_average_signals,
    get_suggested_action,
    get_time_based_lows,
    gold_opportunity_summary_text,
    load_gold_config,
    run_hourly_gold_check,
    save_gold_config,
)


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

        with mock.patch.object(gold_opportunity, "fetch_live_hyderabad_gold_price", return_value=8123.0):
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

    def test_gold_config_save_and_load(self):
        cfg = load_gold_config()
        self.assertIn("location", cfg)
        self.assertIn("target_price", cfg)
        self.assertIn("carat", cfg)

        saved = save_gold_config({"target_price": 9100.0, "location": "Mumbai"})
        self.assertEqual(saved["target_price"], 9100.0)
        self.assertEqual(saved["location"], "Mumbai")

        reloaded = load_gold_config()
        self.assertEqual(reloaded["target_price"], 9100.0)
        self.assertEqual(reloaded["location"], "Mumbai")

        save_gold_config({"target_price": 8500.0, "location": "Hyderabad"})

    def test_carat_conversions(self):
        base_24k = 8400.0
        p_22k = convert_gold_price(base_24k, "22k")
        p_18k = convert_gold_price(base_24k, "18k")
        p_14k = convert_gold_price(base_24k, "14k")

        self.assertAlmostEqual(p_22k, round(8400.0 * 22 / 24, 2), places=1)
        self.assertAlmostEqual(p_18k, round(8400.0 * 18 / 24, 2), places=1)
        self.assertAlmostEqual(p_14k, round(8400.0 * 14 / 24, 2), places=1)

        rates = get_carat_rates(base_24k)
        self.assertEqual(rates["24k"], 8400.0)
        self.assertEqual(rates["22k"], p_22k)

    def test_city_comparison(self):
        comp = get_city_comparison(carat="24k", base_price=8450.0)
        self.assertIsInstance(comp, list)
        self.assertGreaterEqual(len(comp), 5)
        cities = [item["city"] for item in comp]
        self.assertIn("Hyderabad", cities)
        self.assertIn("Mumbai", cities)
        self.assertIn("Dubai (UAE)", cities)

    def test_total_purchase_calculator(self):
        calc = calculate_gold_total(
            weight_grams=8.0,
            price_per_gram=8000.0,
            carat="22k",
            making_charge_pct=10.0,
            gst_pct=3.0,
            hallmark_fee=45.0,
        )
        self.assertEqual(calc["weight_grams"], 8.0)
        self.assertEqual(calc["metal_value"], 64000.0)
        self.assertEqual(calc["making_charge_amount"], 6400.0)
        self.assertEqual(calc["subtotal"], 70400.0)
        self.assertEqual(calc["gst_amount"], 2112.0)
        self.assertEqual(calc["hallmark_fee"], 53.1)
        self.assertEqual(calc["grand_total"], 72565.1)
        self.assertIn("preset_breakdown", calc)
        self.assertIn("spoken_summary", calc)
        self.assertIn("72,565", calc["spoken_summary"])

    def test_summary_text_with_weight(self):
        with mock.patch.object(gold_opportunity, "fetch_live_hyderabad_gold_price", return_value=8123.0):
            summary = gold_opportunity_summary_text(weight_grams=8.0, carat="22k")
        self.assertIn("8g of 22K jewellery", summary)
        self.assertIn(gold_opportunity.SIMULATION_NOTE, summary)


def test_summary_states_the_live_price_and_that_the_history_is_simulated(monkeypatch):
    monkeypatch.setattr(gold_opportunity, "fetch_live_hyderabad_gold_price", lambda **_k: 8123.0)
    analysis = analyze_gold_opportunity()
    summary = gold_opportunity_summary_text()

    assert analysis["price_is_live"] is True and analysis["history_is_simulated"] is True
    assert analysis["current_price"] == 8123.0
    assert "Current Gold Price in Hyderabad (24K) is" in summary
    assert gold_opportunity.SIMULATION_NOTE in summary


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_failed_live_fetch_is_called_a_placeholder_not_presented_as_the_price():
    analysis = analyze_gold_opportunity()
    summary = gold_opportunity_summary_text()

    assert analysis["price_is_live"] is False
    assert "couldn't fetch today's live rate" in summary and "placeholder" in summary
    assert "Current Gold Price in" not in summary
    assert gold_opportunity.PLACEHOLDER_NOTE in summary
    assert "Smart Buy Score" not in summary and gold_opportunity.SIMULATION_NOTE not in summary


def test_the_gold_page_says_it_is_a_simulation():
    import inspect

    from nikki.ui import ui_hub_pages

    source = inspect.getsource(ui_hub_pages.GoldPage)
    assert "SIMULATION_NOTE" in source and "simulated history" in source


def test_analysis_carries_a_30_day_trend():
    analysis = gold_opportunity.analyze_gold_opportunity(override_current_price=7500.0)
    assert len(analysis["trend_30d"]) == 30
    assert analysis["trend_30d"][-1] == analysis["current_price"]


if __name__ == "__main__":
    unittest.main()
