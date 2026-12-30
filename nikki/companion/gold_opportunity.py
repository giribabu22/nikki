"""Gold Buying Opportunity Analysis Module.

Provides functions to evaluate gold buying opportunities based on historical price data:
1. Time-Based Lowest Price (24h, 7d, 30d, 90d, 1 year)
2. Daily Price Drop Alerts (2%, 3%, 5%, 10%)
3. Drop From Recent Highs (30d high, 90d high, all-time high)
4. Moving Average Signals (30-day, 90-day, 200-day averages)
5. Smart Buy Score (0-100 score: Excellent, Good, Fair, Expensive)
6. Suggested Action (Actionable advice text)
7. Notification Rules Evaluator (30d low, >3% drop, score > 85, price < target_price)
8. Total Cost & Jewellery Purchase Calculator (weight, making charges, GST, hallmark)
9. Multi-City & Carat Conversion Analysis (24K, 22K, 18K, 14K, Indian hubs & Dubai)
10. Dynamic Configuration & History Ledger (persisted user settings & recorded rates)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import random
from typing import Any, Dict, List, Optional, Tuple

from nikki.core.config import DATA_DIR

CONFIG_FILE = DATA_DIR / "gold_config.json"
HISTORY_FILE = DATA_DIR / "gold_price_history.json"

BASELINE_PRICE = 8450.0

PLACEHOLDER_NOTE = "Without a live rate I won't give a buy score or buying advice."

SIMULATION_NOTE = (
    "Only the price itself is live; the history behind the trend and score is simulated, "
    "so this isn't real buying advice."
)

DEFAULT_GOLD_CONFIG: Dict[str, Any] = {
    "location": "Hyderabad",
    "carat": "24k",
    "target_price": 8500.0,
    "baseline_price": 8450.0,
    "alert_drop_pct": 3.0,
    "min_score_threshold": 85,
    "weight_grams": 8.0,
    "making_charge_pct": 10.0,
    "gst_pct": 3.0,
    "hallmark_fee": 45.0,
    "currency": "INR",
}

CARAT_MULTIPLIERS: Dict[str, float] = {
    "24k": 1.0,
    "22k": 22.0 / 24.0,
    "18k": 18.0 / 24.0,
    "14k": 14.0 / 24.0,
    "10k": 10.0 / 24.0,
}

CITY_MARKET_DIFFERENTIALS: Dict[str, Dict[str, Any]] = {
    "hyderabad": {"name": "Hyderabad", "state": "Telangana", "diff_24k": 0.0, "notes": "Local standard benchmark"},
    "mumbai": {"name": "Mumbai", "state": "Maharashtra", "diff_24k": -20.0, "notes": "Port of entry bullion discount"},
    "delhi": {"name": "Delhi", "state": "NCR", "diff_24k": +25.0, "notes": "North India retail premium"},
    "bengaluru": {"name": "Bengaluru", "state": "Karnataka", "diff_24k": +15.0, "notes": "Karnataka local jeweller rate"},
    "bangalore": {"name": "Bengaluru", "state": "Karnataka", "diff_24k": +15.0, "notes": "Karnataka local jeweller rate"},
    "chennai": {"name": "Chennai", "state": "Tamil Nadu", "diff_24k": +20.0, "notes": "High demand South hub"},
    "kerala": {"name": "Kerala (Kochi)", "state": "Kerala", "diff_24k": -35.0, "notes": "Highly competitive retail margins"},
    "kolkata": {"name": "Kolkata", "state": "West Bengal", "diff_24k": +15.0, "notes": "East India benchmark"},
    "ahmedabad": {"name": "Ahmedabad", "state": "Gujarat", "diff_24k": +10.0, "notes": "Major trading hub"},
    "dubai": {"name": "Dubai (UAE)", "state": "UAE", "diff_24k": -1050.0, "notes": "Zero import duty (approx. 12-14% cheaper before Indian customs)"},
}


def load_gold_config() -> Dict[str, Any]:
    """Loads gold configuration from data/gold_config.json, with defaults and profile fallback."""
    cfg = dict(DEFAULT_GOLD_CONFIG)

    profile_path = DATA_DIR / "profile.json"
    if profile_path.exists():
        try:
            p_data = json.loads(profile_path.read_text(encoding="utf-8"))
            loc = p_data.get("location", "")
            if loc:
                city = loc.split(",")[0].strip()
                if city:
                    cfg["location"] = city
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.gold_opportunity:86", _nikki_exc)

    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.gold_opportunity:94", _nikki_exc)

    return cfg


def save_gold_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Updates and saves gold configuration to data/gold_config.json."""
    cfg = load_gold_config()
    cfg.update(updates)
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.gold_opportunity:107", _nikki_exc)
    return cfg


def convert_gold_price(price_24k: float, to_carat: str = "22k") -> float:
    """Converts a 24K gold price to target carat using standard metal purity ratios."""
    mult = CARAT_MULTIPLIERS.get(to_carat.lower(), 1.0)
    return round(price_24k * mult, 2)


def get_carat_rates(base_24k_price: float) -> Dict[str, float]:
    """Calculates rates for all common gold carats from 24K price."""
    return {
        "24k": round(base_24k_price, 2),
        "22k": round(base_24k_price * (22.0 / 24.0), 2),
        "18k": round(base_24k_price * (18.0 / 24.0), 2),
        "14k": round(base_24k_price * (14.0 / 24.0), 2),
    }


def get_city_comparison(carat: str = "24k", base_price: Optional[float] = None) -> List[Dict[str, Any]]:
    """Compares gold prices across top Indian cities and Dubai."""
    if base_price is None:
        cfg = load_gold_config()
        base_price = float(cfg.get("baseline_price", BASELINE_PRICE))

    mult = CARAT_MULTIPLIERS.get(carat.lower(), 1.0)
    results: List[Dict[str, Any]] = []
    seen = set()
    for slug, info in CITY_MARKET_DIFFERENTIALS.items():
        name = info["name"]
        if name in seen:
            continue
        seen.add(name)

        city_24k = max(100.0, base_price + info["diff_24k"])
        city_price = round(city_24k * mult, 2)
        diff_from_base = round(city_price - (base_price * mult), 2)

        results.append({
            "city": name,
            "state": info["state"],
            "carat": carat.upper(),
            "price_per_gram": city_price,
            "diff_from_base": diff_from_base,
            "notes": info["notes"],
        })
    return results


def record_observed_price(price: float, location: str = "Hyderabad", carat: str = "24k") -> None:
    """Records an observed price point to local history ledger data/gold_price_history.json."""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        records: List[Dict[str, Any]] = []
        if HISTORY_FILE.exists():
            try:
                loaded = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    records = loaded
            except Exception:
                records = []

        now_str = datetime.now(timezone.utc).isoformat()
        today_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        existing = [
            r for r in records
            if r.get("date") == today_date
            and r.get("location", "").lower() == location.lower()
            and r.get("carat", "").lower() == carat.lower()
        ]
        if not existing:
            records.append({
                "timestamp": now_str,
                "date": today_date,
                "price": round(price, 2),
                "location": location,
                "carat": carat.lower(),
            })
            records = records[-500:]
            HISTORY_FILE.write_text(json.dumps(records, indent=2), encoding="utf-8")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.gold_opportunity:190", _nikki_exc)


def calculate_gold_total(
    weight_grams: float = 8.0,
    price_per_gram: Optional[float] = None,
    carat: str = "22k",
    location: Optional[str] = None,
    making_charge_pct: Optional[float] = None,
    gst_pct: Optional[float] = None,
    hallmark_fee: Optional[float] = None,
) -> Dict[str, Any]:
    """Calculates total jewellery purchase cost including pure gold value, making charges, GST and hallmark."""
    cfg = load_gold_config()
    loc = location or cfg.get("location", "Hyderabad")
    carat_clean = carat.lower()

    live_blocked = False
    if price_per_gram is None:
        live_p = fetch_live_hyderabad_gold_price(carat=carat_clean, location=loc)
        if live_p is not None:
            rate = live_p
        else:
            live_blocked = not _lookup_allowed()
            base_24k = float(cfg.get("baseline_price", BASELINE_PRICE))
            rate = convert_gold_price(base_24k, to_carat=carat_clean)
    else:
        rate = float(price_per_gram)

    m_pct = float(making_charge_pct if making_charge_pct is not None else cfg.get("making_charge_pct", 10.0))
    g_pct = float(gst_pct if gst_pct is not None else cfg.get("gst_pct", 3.0))
    h_fee = float(hallmark_fee if hallmark_fee is not None else cfg.get("hallmark_fee", 45.0))

    weight = max(0.1, float(weight_grams))
    metal_value = round(rate * weight, 2)
    making_charge = round(metal_value * (m_pct / 100.0), 2)
    subtotal = round(metal_value + making_charge, 2)
    gst_amount = round(subtotal * (g_pct / 100.0), 2)
    hallmark_total = round(h_fee * 1.18, 2) if weight >= 2.0 else 0.0
    grand_total = round(subtotal + gst_amount + hallmark_total, 2)
    effective_per_gram = round(grand_total / weight, 2)

    presets = [
        {"name": "1 Gram (Coin/Ring)", "grams": 1.0},
        {"name": "4 Grams (1/2 Pavan)", "grams": 4.0},
        {"name": "8 Grams (1 Pavan / Sovereign)", "grams": 8.0},
        {"name": "10 Grams (1 Tola / Standard Bar)", "grams": 10.0},
        {"name": "20 Grams (Chain/Bangles)", "grams": 20.0},
        {"name": "50 Grams (Bridal Set)", "grams": 50.0},
        {"name": "100 Grams (Bullion Bar)", "grams": 100.0},
    ]
    preset_breakdown = []
    for pr in presets:
        w = pr["grams"]
        mv = round(rate * w, 2)
        mc = round(mv * (m_pct / 100.0), 2)
        sub = round(mv + mc, 2)
        gst = round(sub * (g_pct / 100.0), 2)
        hf = round(h_fee * 1.18, 2) if w >= 2.0 else 0.0
        tot = round(sub + gst + hf, 2)
        preset_breakdown.append({
            "label": pr["name"],
            "grams": w,
            "metal_value": mv,
            "making_charge": mc,
            "gst": gst,
            "hallmark_fee": hf,
            "total_payable": tot,
            "effective_rate_per_gram": round(tot / w, 2),
        })

    spoken_summary = (
        f"For {weight:g} grams of {carat_clean.upper()} gold at ₹{rate:,.2f} per gram in {loc}: "
        f"gold metal value is ₹{metal_value:,.2f}. Adding {m_pct:g}% making charges (₹{making_charge:,.2f}) "
        f"and {g_pct:g}% GST (₹{gst_amount:,.2f}), the total estimated cost is ₹{grand_total:,.2f} "
        f"(approx. ₹{effective_per_gram:,.2f} per gram all-inclusive)."
    )
    if live_blocked:
        from nikki.companion.info import lookup_off_line

        spoken_summary = f"{lookup_off_line('Live gold rates', 'are')} This estimate uses a placeholder rate. {spoken_summary}"

    return {
        "location": loc,
        "carat": carat_clean.upper(),
        "weight_grams": weight,
        "rate_per_gram": rate,
        "metal_value": metal_value,
        "making_charge_pct": m_pct,
        "making_charge_amount": making_charge,
        "subtotal": subtotal,
        "gst_pct": g_pct,
        "gst_amount": gst_amount,
        "hallmark_fee": hallmark_total,
        "grand_total": grand_total,
        "effective_per_gram": effective_per_gram,
        "spoken_summary": spoken_summary,
        "preset_breakdown": preset_breakdown,
    }


def generate_mock_gold_history(
    current_price: float = 8450.0,
    days: int = 365,
    volatility: float = 0.012,
    trend_factor: float = 0.0002,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """Generates realistic daily and hourly historical gold price data (in INR/g or USD/oz).
    
    The history goes backwards from present time for `days` count.
    """
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)
    records: List[Dict[str, Any]] = []

    price = current_price
    temp_prices: List[float] = [price]
    for _ in range(days - 1):
        change_pct = rng.gauss(-trend_factor, volatility)
        price = max(100.0, price * (1.0 + change_pct))
        temp_prices.append(price)

    temp_prices.reverse()

    start_date = now - timedelta(days=days - 1)
    for i, p in enumerate(temp_prices):
        dt = start_date + timedelta(days=i)
        records.append({
            "timestamp": dt.isoformat(),
            "date": dt.strftime("%Y-%m-%d"),
            "price": round(p, 2),
        })

    last_dt = now
    last_price = records[-1]["price"]
    hourly_records: List[Dict[str, Any]] = []
    h_price = last_price
    for h in range(24, 0, -1):
        h_dt = last_dt - timedelta(hours=h)
        h_change = rng.gauss(0, volatility * 0.25)
        h_price = max(100.0, h_price * (1.0 + h_change))
        hourly_records.append({
            "timestamp": h_dt.isoformat(),
            "date": h_dt.strftime("%Y-%m-%d %H:00"),
            "price": round(h_price, 2),
            "is_hourly": True,
        })

    return records[:-1] + hourly_records + [records[-1]]


def _lookup_allowed() -> bool:
    from nikki.companion.info import lookup_allowed

    return lookup_allowed()


def fetch_live_hyderabad_gold_price(carat: str = "24k", location: str = "Hyderabad") -> Optional[float]:
    """Fetches live gold rate per gram in INR specifically for Hyderabad (or specified Indian city).
    Attempts live fetch from financial endpoints, with graceful fallback to market baseline.
    """
    import re
    import requests

    if not _lookup_allowed():
        return None
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    city_slug = location.strip().lower().replace(" ", "-")
    url = f"https://www.goodreturns.in/gold-rates/{city_slug}.html"

    try:
        resp = requests.get(url, headers=headers, timeout=6)
        if resp.status_code == 200:
            text = resp.text
            rows = re.findall(r'<tr[^>]*>(.*?)</tr>', text, re.DOTALL)
            for row in rows:
                row_clean = re.sub(r'<[^<]+?>', ' ', row).strip()
                if row_clean.startswith("1 ") or " 1 " in row_clean:
                    nums = [
                        float(m.replace(",", ""))
                        for m in re.findall(r'[\u20b9&#x20b9;₹]?\s*([0-9]{1,2},[0-9]{3}|[0-9]{4,6})', row_clean)
                    ]
                    if len(nums) >= 2:
                        selected_price = nums[0] if carat.lower() == "24k" else nums[1]
                        if 4000.0 <= selected_price <= 30000.0:
                            record_observed_price(selected_price, location=location, carat=carat)
                            return selected_price
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.gold_opportunity:379", _nikki_exc)

    return None


def fetch_gold_price_history(
    days: int = 365,
    force_fresh: bool = False,
    override_current_price: Optional[float] = None,
    location: str = "Hyderabad",
    carat: str = "24k",
) -> List[Dict[str, Any]]:
    """Retrieves gold price history scaled to live location rates (Hyderabad, India).
    
    If override_current_price is provided, scales history so current price matches the target.
    Otherwise, attempts to fetch live Hyderabad price or uses market baseline.
    """
    if override_current_price is not None:
        base_price = float(override_current_price)
    else:
        live_price = fetch_live_hyderabad_gold_price(carat=carat, location=location)
        if live_price is not None:
            base_price = live_price
        else:
            cfg = load_gold_config()
            cfg_base = cfg.get("baseline_price", BASELINE_PRICE)
            base_price = float(cfg_base) if carat.lower() == "24k" else convert_gold_price(float(cfg_base), to_carat=carat)

    history = generate_mock_gold_history(current_price=base_price, days=days)

    if history and history[-1]["price"] != base_price:
        current = history[-1]["price"]
        scale = base_price / current if current > 0 else 1.0
        for item in history:
            item["price"] = round(item["price"] * scale, 2)

    return history


def get_time_based_lows(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Requirement 1: Time-Based Lowest Price
    - Lowest price in the last 24 hours
    - Lowest price in the last 7 days
    - Lowest price in the last 30 days
    - Lowest price in the last 90 days
    - Lowest price in the last 1 year (365 days)
    """
    if not history:
        return {}

    current_price = history[-1]["price"]
    now_dt = datetime.fromisoformat(history[-1]["timestamp"])

    def _lowest_in_window(window_td: timedelta) -> Tuple[float, str, float]:
        cutoff = now_dt - window_td
        window_prices = [
            (item["price"], item["timestamp"])
            for item in history
            if datetime.fromisoformat(item["timestamp"]) >= cutoff
        ]
        if not window_prices:
            return (current_price, history[-1]["timestamp"], 0.0)

        min_price, min_ts = min(window_prices, key=lambda x: x[0])
        diff_pct = round(((current_price - min_price) / min_price) * 100, 2)
        return (min_price, min_ts, diff_pct)

    low_24h, ts_24h, pct_24h = _lowest_in_window(timedelta(hours=24))
    low_7d, ts_7d, pct_7d = _lowest_in_window(timedelta(days=7))
    low_30d, ts_30d, pct_30d = _lowest_in_window(timedelta(days=30))
    low_90d, ts_90d, pct_90d = _lowest_in_window(timedelta(days=90))
    low_1y, ts_1y, pct_1y = _lowest_in_window(timedelta(days=365))

    return {
        "current_price": current_price,
        "low_24h": {"price": low_24h, "timestamp": ts_24h, "above_low_pct": pct_24h, "at_low": pct_24h <= 0.2},
        "low_7d": {"price": low_7d, "timestamp": ts_7d, "above_low_pct": pct_7d, "at_low": pct_7d <= 0.2},
        "low_30d": {"price": low_30d, "timestamp": ts_30d, "above_low_pct": pct_30d, "at_low": pct_30d <= 0.2},
        "low_90d": {"price": low_90d, "timestamp": ts_90d, "above_low_pct": pct_90d, "at_low": pct_90d <= 0.2},
        "low_1y": {"price": low_1y, "timestamp": ts_1y, "above_low_pct": pct_1y, "at_low": pct_1y <= 0.2},
    }


def get_daily_price_drops(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Requirement 2: Daily Price Drop Alerts
    Evaluates single-day price drops:
    - 2% drop
    - 3% drop
    - 5% drop
    - 10% drop
    """
    if len(history) < 2:
        return {"drop_pct": 0.0, "is_drop": False, "alerts": {}}

    current_price = history[-1]["price"]

    now_dt = datetime.fromisoformat(history[-1]["timestamp"])
    day_ago_cutoff = now_dt - timedelta(hours=24)

    prev_items = [
        item for item in history[:-1]
        if datetime.fromisoformat(item["timestamp"]) <= day_ago_cutoff
    ]
    prev_price = prev_items[-1]["price"] if prev_items else history[0]["price"]

    drop_pct = round(((prev_price - current_price) / prev_price) * 100, 2)
    is_drop = drop_pct > 0

    return {
        "prev_price": prev_price,
        "current_price": current_price,
        "drop_pct": drop_pct,
        "is_drop": is_drop,
        "alerts": {
            "drop_2pct": drop_pct >= 2.0,
            "drop_3pct": drop_pct >= 3.0,
            "drop_5pct": drop_pct >= 5.0,
            "drop_10pct": drop_pct >= 10.0,
        },
    }


def get_drop_from_peaks(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Requirement 3: Drop From Recent High
    Compares current price to recent peaks:
    - Down 5% from highest price in last 30 days
    - Down 10% from highest price in last 90 days
    - Down 15% from all-time (full history) high
    """
    if not history:
        return {}

    current_price = history[-1]["price"]
    now_dt = datetime.fromisoformat(history[-1]["timestamp"])

    def _peak_in_window(window_td: Optional[timedelta]) -> Tuple[float, str, float, float]:
        if window_td is None:
            window_prices = [(item["price"], item["timestamp"]) for item in history]
        else:
            cutoff = now_dt - window_td
            window_prices = [
                (item["price"], item["timestamp"])
                for item in history
                if datetime.fromisoformat(item["timestamp"]) >= cutoff
            ]

        if not window_prices:
            return (current_price, history[-1]["timestamp"], 0.0, 0.0)

        high_price, high_ts = max(window_prices, key=lambda x: x[0])
        drop_amount = max(0.0, round(high_price - current_price, 2))
        drop_pct = max(0.0, round(((high_price - current_price) / high_price) * 100, 2))
        return (high_price, high_ts, drop_amount, drop_pct)

    high_30d, ts_30d, amt_30d, pct_30d = _peak_in_window(timedelta(days=30))
    high_90d, ts_90d, amt_90d, pct_90d = _peak_in_window(timedelta(days=90))
    high_all, ts_all, amt_all, pct_all = _peak_in_window(None)

    return {
        "current_price": current_price,
        "high_30d": {
            "peak_price": high_30d,
            "timestamp": ts_30d,
            "drop_pct": pct_30d,
            "drop_amount": amt_30d,
            "down_5pct_triggered": pct_30d >= 5.0,
        },
        "high_90d": {
            "peak_price": high_90d,
            "timestamp": ts_90d,
            "drop_pct": pct_90d,
            "drop_amount": amt_90d,
            "down_10pct_triggered": pct_90d >= 10.0,
        },
        "all_time_high": {
            "peak_price": high_all,
            "timestamp": ts_all,
            "drop_pct": pct_all,
            "drop_amount": amt_all,
            "down_15pct_triggered": pct_all >= 15.0,
        },
    }


def get_moving_average_signals(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Requirement 4: Moving Average Signals
    Signals buy opportunities when current price is below moving averages:
    - 30-day average (MA30)
    - 90-day average (MA90)
    - 200-day average (MA200)
    """
    if not history:
        return {}

    current_price = history[-1]["price"]
    now_dt = datetime.fromisoformat(history[-1]["timestamp"])

    def _calc_ma(days: int) -> Tuple[float, float, bool]:
        cutoff = now_dt - timedelta(days=days)
        window_prices = [
            item["price"]
            for item in history
            if datetime.fromisoformat(item["timestamp"]) >= cutoff
        ]
        if not window_prices:
            return (current_price, 0.0, False)

        ma_val = round(sum(window_prices) / len(window_prices), 2)
        diff_pct = round(((current_price - ma_val) / ma_val) * 100, 2)
        buy_signal = current_price < ma_val
        return (ma_val, diff_pct, buy_signal)

    ma30, pct30, buy30 = _calc_ma(30)
    ma90, pct90, buy90 = _calc_ma(90)
    ma200, pct200, buy200 = _calc_ma(200)

    total_buy_signals = sum([buy30, buy90, buy200])

    return {
        "current_price": current_price,
        "ma30": {"ma_price": ma30, "diff_pct": pct30, "buy_signal": buy30},
        "ma90": {"ma_price": ma90, "diff_pct": pct90, "buy_signal": buy90},
        "ma200": {"ma_price": ma200, "diff_pct": pct200, "buy_signal": buy200},
        "total_buy_signals": total_buy_signals,
    }


def calculate_smart_buy_score(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Requirement 5: Smart Buy Score
    Calculates an overall buying opportunity score (0 to 100):
    - 🟢 Excellent Buy (90–100)
    - 🟢 Good Buy (70–89)
    - 🟡 Fair (50–69)
    - 🔴 Expensive (below 50)
    """
    if not history:
        return {"score": 50, "category": "Fair", "color": "yellow", "badge": "🟡"}

    time_lows = get_time_based_lows(history)
    daily_drops = get_daily_price_drops(history)
    peaks = get_drop_from_peaks(history)
    ma_signals = get_moving_average_signals(history)

    current_price = history[-1]["price"]

    low_30d = time_lows["low_30d"]["price"]
    high_30d = peaks["high_30d"]["peak_price"]
    range_30d = max(1.0, high_30d - low_30d)
    pos_30d = (current_price - low_30d) / range_30d
    score_30d_low = max(0.0, min(25.0, (1.0 - pos_30d) * 25.0))

    low_1y = time_lows["low_1y"]["price"]
    high_1y = peaks["all_time_high"]["peak_price"]
    range_1y = max(1.0, high_1y - low_1y)
    pos_1y = (current_price - low_1y) / range_1y
    score_1y_low = max(0.0, min(20.0, (1.0 - pos_1y) * 20.0))

    drop_pct = daily_drops["drop_pct"]
    if drop_pct >= 5.0:
        score_daily_drop = 20.0
    elif drop_pct >= 3.0:
        score_daily_drop = 16.0
    elif drop_pct >= 2.0:
        score_daily_drop = 12.0
    elif drop_pct >= 1.0:
        score_daily_drop = 7.0
    elif drop_pct > 0:
        score_daily_drop = 3.0
    else:
        score_daily_drop = 0.0

    drop_30d_pct = peaks["high_30d"]["drop_pct"]
    score_multi_drop = max(0.0, min(15.0, (drop_30d_pct / 10.0) * 15.0))

    buy_signals_count = ma_signals.get("total_buy_signals", 0)
    score_ma = buy_signals_count * 5.0

    ma30 = ma_signals["ma30"]["ma_price"]
    trend_down = current_price < ma30
    score_trend = 5.0 if trend_down else 1.0

    raw_score = score_30d_low + score_1y_low + score_daily_drop + score_multi_drop + score_ma + score_trend
    final_score = int(round(max(0.0, min(100.0, raw_score))))

    if final_score >= 90:
        category = "Excellent Buy"
        color = "emerald"
        badge = "🟢"
    elif final_score >= 70:
        category = "Good Buy"
        color = "green"
        badge = "🟢"
    elif final_score >= 50:
        category = "Fair"
        color = "amber"
        badge = "🟡"
    else:
        category = "Expensive"
        color = "rose"
        badge = "🔴"

    return {
        "score": final_score,
        "category": category,
        "color": color,
        "badge": badge,
        "breakdown": {
            "score_30d_low": round(score_30d_low, 1),
            "score_1y_low": round(score_1y_low, 1),
            "score_daily_drop": round(score_daily_drop, 1),
            "score_multi_drop": round(score_multi_drop, 1),
            "score_moving_averages": round(score_ma, 1),
            "score_trend": round(score_trend, 1),
        },
    }


def get_suggested_action(history: List[Dict[str, Any]], score_data: Optional[Dict[str, Any]] = None) -> str:
    """Requirement 6: Suggested Action
    Generates actionable natural language recommendations:
    - 💰 "Buy now – price is near the 30-day low."
    - 💰 "Wait – price is only 1% below the monthly high."
    - 💰 "Strong Buy – gold has fallen 6% this week."
    """
    if not history:
        return "💰 Hold – insufficient historical data."

    if score_data is None:
        score_data = calculate_smart_buy_score(history)

    score = score_data["score"]
    time_lows = get_time_based_lows(history)
    daily_drops = get_daily_price_drops(history)
    peaks = get_drop_from_peaks(history)
    ma_signals = get_moving_average_signals(history)

    if daily_drops["drop_pct"] >= 5.0:
        return f"💰 Strong Buy – gold dropped significantly by {daily_drops['drop_pct']}% today!"

    if time_lows["low_30d"]["above_low_pct"] <= 0.5:
        return "💰 Buy now – price is at or near the 30-day low."

    drop_30d_pct = peaks["high_30d"]["drop_pct"]
    if drop_30d_pct >= 5.0:
        return f"💰 Strong Buy – gold has fallen {drop_30d_pct}% from its recent 30-day peak."

    if score >= 90:
        return f"💰 Excellent Buy Opportunity – Smart Buy Score is {score}/100."
    elif score >= 70:
        return f"💰 Good Buy – Smart Buy Score is {score}/100 with active buying signals."

    high_30d_drop = peaks["high_30d"]["drop_pct"]
    if high_30d_drop <= 1.5:
        return f"💰 Wait – price is only {high_30d_drop}% below the monthly peak high."

    if ma_signals["total_buy_signals"] >= 2:
        return f"💰 Buy Signal – price is below {ma_signals['total_buy_signals']} key moving averages."

    if score < 50:
        return "💰 Wait – gold price is relatively expensive compared to recent trends."

    return f"💰 Fair value – Smart Buy Score is {score}/100. Consider DCA (dollar-cost averaging)."


def evaluate_gold_notifications(
    history: List[Dict[str, Any]],
    target_price: Optional[float] = None,
    min_score_threshold: Optional[int] = None,
    min_daily_drop_pct: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Requirement 7: Notification Rules
    Evaluates whether specific notification trigger rules are met:
    - Price reaches a new 30-day low
    - Price drops more than 3% (or custom) in a day
    - Buy score is above 85 (or custom)
    - Gold becomes cheaper than target price (e.g. ₹8,500/g)
    """
    if not history:
        return []

    cfg = load_gold_config()
    tgt = target_price if target_price is not None else float(cfg.get("target_price", 8500.0))
    score_thresh = min_score_threshold if min_score_threshold is not None else int(cfg.get("min_score_threshold", 85))
    drop_thresh = min_daily_drop_pct if min_daily_drop_pct is not None else float(cfg.get("alert_drop_pct", 3.0))

    notifications: List[Dict[str, Any]] = []
    current_price = history[-1]["price"]

    time_lows = get_time_based_lows(history)
    daily_drops = get_daily_price_drops(history)
    score_data = calculate_smart_buy_score(history)

    if time_lows["low_30d"]["at_low"] or time_lows["low_30d"]["above_low_pct"] <= 0.1:
        notifications.append({
            "type": "NEW_30D_LOW",
            "priority": "HIGH",
            "title": "🔔 New 30-Day Low Reached!",
            "message": f"Gold reached a 30-day low of ₹{time_lows['low_30d']['price']}/g.",
        })

    if daily_drops["drop_pct"] >= drop_thresh:
        notifications.append({
            "type": "SIGNIFICANT_DAILY_DROP",
            "priority": "HIGH" if daily_drops["drop_pct"] >= 5.0 else "MEDIUM",
            "title": f"🔔 Daily Drop Alert (-{daily_drops['drop_pct']}%)",
            "message": f"Gold price fell {daily_drops['drop_pct']}% in a single day to ₹{current_price}/g.",
        })

    score = score_data["score"]
    if score >= score_thresh:
        notifications.append({
            "type": "HIGH_BUY_SCORE",
            "priority": "HIGH",
            "title": f"🟢 High Smart Buy Score ({score}/100)",
            "message": f"Gold Smart Buy Score is {score}/100 ({score_data['category']}). Excellent time to consider buying.",
        })

    if tgt is not None and current_price <= tgt:
        diff = round(tgt - current_price, 2)
        notifications.append({
            "type": "TARGET_PRICE_REACHED",
            "priority": "HIGH",
            "title": "🎯 Target Price Reached!",
            "message": f"Gold price (₹{current_price}/g) is ₹{diff} below your target price of ₹{tgt}/g.",
        })

    return notifications


def analyze_gold_opportunity(
    target_price: Optional[float] = None,
    override_current_price: Optional[float] = None,
    location: Optional[str] = None,
    carat: Optional[str] = None,
    unit: str = "INR",
    weight_grams: Optional[float] = None,
    making_charge_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Master function that runs all gold buying opportunity analyses and returns a consolidated summary dict."""
    cfg = load_gold_config()
    loc = location or cfg.get("location", "Hyderabad")
    car = carat or cfg.get("carat", "24k")
    tgt = target_price if target_price is not None else float(cfg.get("target_price", 8500.0))

    price_is_live = False
    live_blocked = False
    if override_current_price is None:
        live_price = fetch_live_hyderabad_gold_price(carat=car, location=loc)
        price_is_live = live_price is not None
        live_blocked = not price_is_live and not _lookup_allowed()
        if price_is_live:
            override_current_price = live_price
        else:
            base_24k = float(cfg.get("baseline_price", BASELINE_PRICE))
            override_current_price = base_24k if car.lower() == "24k" else convert_gold_price(base_24k, to_carat=car)

    history = fetch_gold_price_history(
        override_current_price=override_current_price,
        location=loc,
        carat=car,
    )

    time_lows = get_time_based_lows(history)
    daily_drops = get_daily_price_drops(history)
    peaks = get_drop_from_peaks(history)
    moving_averages = get_moving_average_signals(history)
    smart_score = calculate_smart_buy_score(history)
    suggested_action = get_suggested_action(history, score_data=smart_score)
    notifications = evaluate_gold_notifications(history, target_price=tgt)

    currency_symbol = "₹" if unit.upper() == "INR" else "$"
    currency_suffix = "/g" if unit.upper() == "INR" else "/oz"

    purchase_calc = calculate_gold_total(
        weight_grams=weight_grams or cfg.get("weight_grams", 8.0),
        price_per_gram=history[-1]["price"],
        carat=car,
        location=loc,
        making_charge_pct=making_charge_pct,
    )

    city_comparison = get_city_comparison(carat=car, base_price=history[-1]["price"])
    carat_rates = get_carat_rates(history[-1]["price"] if car.lower() == "24k" else history[-1]["price"] / CARAT_MULTIPLIERS.get(car.lower(), 1.0))

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "location": loc,
        "carat": car,
        "unit": unit,
        "currency_symbol": currency_symbol,
        "currency_suffix": currency_suffix,
        "current_price": history[-1]["price"],
        "price_is_live": price_is_live,
        "live_blocked": live_blocked,
        "history_is_simulated": True,
        "target_price": tgt,
        "time_based_lows": time_lows,
        "daily_drops": daily_drops,
        "drop_from_peaks": peaks,
        "moving_averages": moving_averages,
        "smart_buy_score": smart_score,
        "suggested_action": suggested_action,
        "notifications": notifications,
        "has_active_alerts": len(notifications) > 0,
        "purchase_calculation": purchase_calc,
        "city_comparison": city_comparison,
        "carat_rates": carat_rates,
        "trend_30d": [h["price"] for h in history if not h.get("is_hourly")][-30:],
        "config": cfg,
    }


def gold_opportunity_summary_text(
    target_price: Optional[float] = None,
    location: Optional[str] = None,
    carat: Optional[str] = None,
    weight_grams: Optional[float] = None,
) -> str:
    """Formats the gold opportunity analysis into a clean spoken / readable summary for Nikki."""
    cfg = load_gold_config()
    tgt = target_price if target_price is not None else float(cfg.get("target_price", 8500.0))
    loc = location or cfg.get("location", "Hyderabad")
    car = carat or cfg.get("carat", "24k")

    analysis = analyze_gold_opportunity(target_price=tgt, location=loc, carat=car, weight_grams=weight_grams)
    p = analysis["current_price"]
    sym = analysis["currency_symbol"]
    suf = analysis["currency_suffix"]
    score = analysis["smart_buy_score"]["score"]
    cat = analysis["smart_buy_score"]["category"]
    action = analysis["suggested_action"]
    low_30d = analysis["time_based_lows"]["low_30d"]["price"]
    drop_pct = analysis["daily_drops"]["drop_pct"]

    if analysis["price_is_live"]:
        text = f"Current Gold Price in {loc} ({car.upper()}) is {sym}{p}{suf}. "
    else:
        if analysis.get("live_blocked"):
            from nikki.companion.info import lookup_off_line

            text = f"{lookup_off_line('Live gold rates', 'are')} {sym}{p}{suf} is only a placeholder."
        else:
            text = f"I couldn't fetch today's live rate in {loc}, so {sym}{p}{suf} is only a placeholder."
        if weight_grams is not None:
            tot = analysis.get("purchase_calculation", {}).get("grand_total")
            if tot:
                text += (
                    f" At that placeholder rate, {weight_grams:g}g of {car.upper()} jewellery with making & GST"
                    f" would be about {sym}{tot:,.0f}."
                )
        return f"{text} {PLACEHOLDER_NOTE}"
    if drop_pct > 0:
        text += f"It dropped {drop_pct}% in the last 24 hours. "
    text += f"30-day low is {sym}{low_30d}{suf}. "
    text += f"Smart Buy Score is {score} out of 100 ({cat}). {action}"

    if analysis["notifications"]:
        text += f" You have {len(analysis['notifications'])} active buying alerts."

    if weight_grams is not None:
        calc = analysis.get("purchase_calculation", {})
        tot = calc.get("grand_total")
        if tot:
            text += f" Total estimated cost for {weight_grams:g}g of {car.upper()} jewellery with making & GST is {sym}{tot:,.0f}."

    return f"{text} {SIMULATION_NOTE}"


import threading

class GoldWatcher:
    """Background watcher thread that checks gold buying opportunities periodically.
    
    If bus is provided, publishes 'gold_alert' events when buying signals or notifications trigger.
    """

    def __init__(
        self,
        bus=None,
        target_price: Optional[float] = None,
        poll_interval_hours: float = 1.0,
        on_alert_callback=None,
        location: Optional[str] = None,
        carat: Optional[str] = None,
    ) -> None:
        self._bus = bus
        self._cfg = load_gold_config()
        self._target_price = target_price if target_price is not None else float(self._cfg.get("target_price", 8500.0))
        self._location = location or self._cfg.get("location", "Hyderabad")
        self._carat = carat or self._cfg.get("carat", "24k")
        self._poll_interval_s = float(poll_interval_hours) * 3600.0
        self._on_alert_callback = on_alert_callback
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_analysis: Optional[Dict[str, Any]] = None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="GoldWatcherThread")
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._thread = None

    def check_now(self) -> Dict[str, Any]:
        """Runs an instant check of gold buying opportunities."""
        analysis = analyze_gold_opportunity(
            target_price=self._target_price,
            location=self._location,
            carat=self._carat,
        )
        self._last_analysis = analysis

        if analysis.get("has_active_alerts") and analysis.get("price_is_live"):
            alerts = analysis.get("notifications", [])
            if self._bus is not None:
                self._bus.publish("gold_alert", analysis=analysis, alerts=alerts)
            if self._on_alert_callback is not None:
                self._on_alert_callback(analysis, alerts)

        return analysis

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.check_now()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.gold_opportunity:1015", _nikki_exc)
            if self._stop.wait(timeout=self._poll_interval_s):
                break


def run_hourly_gold_check(target_price: Optional[float] = None) -> Dict[str, Any]:
    """Convenience function to perform a single 1-hour recurring cycle check."""
    watcher = GoldWatcher(target_price=target_price, poll_interval_hours=1.0)
    return watcher.check_now()


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("Running Gold Opportunity Analysis self-test...")
    result = analyze_gold_opportunity(target_price=8500.0)
    print("\n--- ANALYSIS RESULT ---")
    print(f"Location: {result['location']} | Carat: {result['carat'].upper()}")
    print(f"Current Price: {result['currency_symbol']}{result['current_price']}{result['currency_suffix']}")
    print(f"Smart Buy Score: {result['smart_buy_score']['score']}/100 ({result['smart_buy_score']['category']})")
    print(f"Suggested Action: {result['suggested_action']}")
    print("\n--- TOTAL COST PURCHASE CALCULATOR (8g / 1 Pavan) ---")
    calc = result["purchase_calculation"]
    print(f"  Metal Value: ₹{calc['metal_value']:,.2f}")
    print(f"  Making Charges ({calc['making_charge_pct']}%): ₹{calc['making_charge_amount']:,.2f}")
    print(f"  GST (3%): ₹{calc['gst_amount']:,.2f}")
    print(f"  Grand Total: ₹{calc['grand_total']:,.2f}")
    print("\n--- SPOKEN SUMMARY ---\n", gold_opportunity_summary_text())
