"""Read-only iCalendar (.ics / webcal) connection (Phase 3).

Reads upcoming and today's real meetings from either a local `.ics` file
(e.g. exported from Outlook/Apple/Google Calendar, or `data/calendar.ics`) or a
read-only `https://` / `webcal://` ICS feed (`NIKKI_CALENDAR_ICS`).

Pure Python RFC 5545 parser with zero extra runtime dependencies: handles line
unfolding, UTC -> local conversion, `TZID` via `zoneinfo`, all-day `VALUE=DATE`
events, `DURATION`, `EXDATE`, `STATUS:CANCELLED`, and `RRULE` (`DAILY`,
`WEEKLY` + `BYDAY`, `MONTHLY`) so recurring standups/syncs appear on today's
date. Never writes back to the calendar source.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from zoneinfo import ZoneInfo

import requests

from nikki.core import config, permissions

_CACHE_TTL_S = 300.0
_CACHE_LOCK = threading.Lock()
_FEED_CACHE: dict[str, tuple[float, str]] = {}

_WEEKDAY_MAP = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_URL_RE = re.compile(r"https?://[^\s<>\"']+")


def clear_cache() -> None:
    with _CACHE_LOCK:
        _FEED_CACHE.clear()


def normalize_source(source: str | None = None) -> str:
    """Resolve explicit source, config.CALENDAR_ICS_SOURCE, or default data/calendar.ics."""
    raw = (config.CALENDAR_ICS_SOURCE if source is None else source).strip()
    if not raw:
        default_file = getattr(config, "CALENDAR_FILE", config.DATA_DIR / "calendar.ics")
        return str(default_file) if Path(default_file).is_file() else ""
    if raw.lower().startswith("webcal://"):
        return "https://" + raw[len("webcal://") :]
    return raw


def _unfold_lines(raw: str) -> list[str]:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        if line.startswith((" ", "\t")) and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _unescape_text(value: str) -> str:
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _parse_params(prop_part: str) -> tuple[str, dict[str, str]]:
    chunks = prop_part.split(";")
    name = chunks[0].strip().upper()
    params: dict[str, str] = {}
    for chunk in chunks[1:]:
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            params[k.strip().upper()] = v.strip().strip('"')
    return name, params


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _resolve_tz(tzid: str | None, fallback_tz):
    if not tzid:
        return fallback_tz
    if tzid.upper() in ("UTC", "ETC/UTC", "GMT"):
        return timezone.utc
    try:
        return ZoneInfo(tzid)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.calendar_ics:95", _nikki_exc)
        return fallback_tz


def _parse_dt(value: str, params: dict[str, str], local_tz) -> tuple[datetime | None, bool]:
    """Return (local naive datetime, is_all_day)."""
    raw = value.strip()
    if not raw:
        return None, False
    is_date = params.get("VALUE", "").upper() == "DATE" or (len(raw) == 8 and raw.isdigit())
    if is_date:
        try:
            d = datetime.strptime(raw[:8], "%Y%m%d").date()
            return datetime.combine(d, dt_time(0, 0)), True
        except ValueError:
            return None, False
    utc = raw.endswith("Z")
    core = raw[:-1] if utc else raw
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            dt = datetime.strptime(core, fmt)
            if utc:
                dt = dt.replace(tzinfo=timezone.utc).astimezone(local_tz).replace(tzinfo=None)
            elif params.get("TZID"):
                src_tz = _resolve_tz(params.get("TZID"), local_tz)
                dt = dt.replace(tzinfo=src_tz).astimezone(local_tz).replace(tzinfo=None)
            return dt, False
        except ValueError:
            continue
    return None, False


def _parse_duration(raw: str) -> timedelta | None:
    m = re.match(r"^(-?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$", raw.strip())
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    weeks = int(m.group(2) or 0)
    days = int(m.group(3) or 0)
    hours = int(m.group(4) or 0)
    mins = int(m.group(5) or 0)
    secs = int(m.group(6) or 0)
    return sign * timedelta(weeks=weeks, days=days, hours=hours, minutes=mins, seconds=secs)


def _parse_rrule(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.strip().split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().upper()] = v.strip().upper()
    return out


def _matches_rrule_on_date(
    start_dt: datetime,
    rrule: dict[str, str],
    target_date: date,
    local_tz,
) -> bool:
    freq = rrule.get("FREQ")
    if not freq or target_date < start_dt.date():
        return False

    until_raw = rrule.get("UNTIL")
    if until_raw:
        until_dt, until_all_day = _parse_dt(until_raw, {}, local_tz)
        if until_dt is not None:
            until_date = until_dt.date() - timedelta(days=1) if until_all_day else until_dt.date()
            if target_date > until_date:
                return False

    interval = max(1, int(rrule.get("INTERVAL", "1") or "1"))
    count_limit = int(rrule["COUNT"]) if rrule.get("COUNT", "").isdigit() else None

    if freq == "DAILY":
        delta_days = (target_date - start_dt.date()).days
        if delta_days % interval != 0:
            return False
        occ_idx = delta_days // interval
        return count_limit is None or occ_idx < count_limit

    if freq == "WEEKLY":
        byday = rrule.get("BYDAY")
        allowed_weekdays = (
            {_WEEKDAY_MAP[d[-2:]] for d in byday.split(",") if d[-2:] in _WEEKDAY_MAP}
            if byday
            else {start_dt.weekday()}
        )
        if target_date.weekday() not in allowed_weekdays:
            return False
        start_week = start_dt.date() - timedelta(days=start_dt.weekday())
        target_week = target_date - timedelta(days=target_date.weekday())
        weeks_between = (target_week - start_week).days // 7
        if weeks_between % interval != 0:
            return False
        if count_limit is None:
            return True
        occ = 0
        cur = start_dt.date()
        while cur <= target_date:
            cur_week = cur - timedelta(days=cur.weekday())
            if ((cur_week - start_week).days // 7) % interval == 0 and cur.weekday() in allowed_weekdays:
                occ += 1
                if occ > count_limit:
                    return False
            cur += timedelta(days=1)
        return occ <= count_limit

    if freq == "MONTHLY":
        months = (target_date.year - start_dt.year) * 12 + (target_date.month - start_dt.month)
        if months < 0 or months % interval != 0 or target_date.day != start_dt.day:
            return False
        occ_idx = months // interval
        return count_limit is None or occ_idx < count_limit

    return False


def _extract_meeting_link(event: dict[str, str]) -> str:
    for key in ("URL", "LOCATION", "DESCRIPTION"):
        val = event.get(key, "")
        m = _URL_RE.search(val)
        if m:
            return m.group(0)
    return ""


def parse_ics(raw: str, target_date: date | None = None, local_tz=None) -> list[dict]:
    """Parse VEVENT items occurring on `target_date` (local date)."""
    target_date = target_date or date.today()
    local_tz = local_tz or _local_tz()
    events: list[dict] = []
    cur: dict | None = None

    for line in _unfold_lines(raw):
        upper = line.strip().upper()
        if upper == "BEGIN:VEVENT":
            cur = {"EXDATES": set()}
            continue
        if upper == "END:VEVENT":
            if cur is not None:
                events.append(cur)
                cur = None
            continue
        if cur is None or ":" not in line:
            continue
        prop_part, value = line.split(":", 1)
        name, params = _parse_params(prop_part)
        if name == "DTSTART":
            cur["DTSTART"] = (value, params)
        elif name == "DTEND":
            cur["DTEND"] = (value, params)
        elif name == "EXDATE":
            for item in value.split(","):
                ex_dt, _ = _parse_dt(item, params, local_tz)
                if ex_dt is not None:
                    cur["EXDATES"].add(ex_dt.date())
        elif name in ("SUMMARY", "STATUS", "RRULE", "DURATION", "LOCATION", "URL", "DESCRIPTION"):
            cur[name] = value

    out: list[dict] = []
    for ev in events:
        if str(ev.get("STATUS", "")).strip().upper() == "CANCELLED":
            continue
        if "DTSTART" not in ev:
            continue
        start_dt, all_day = _parse_dt(*ev["DTSTART"], local_tz)
        if start_dt is None:
            continue

        end_dt = None
        if "DTEND" in ev:
            end_dt, _ = _parse_dt(*ev["DTEND"], local_tz)
        elif "DURATION" in ev:
            dur = _parse_duration(ev["DURATION"])
            if dur is not None:
                end_dt = start_dt + dur
        if end_dt is None:
            end_dt = start_dt + (timedelta(days=1) if all_day else timedelta(minutes=30))

        duration = max(timedelta(0), end_dt - start_dt)

        occurs = False
        if "RRULE" in ev:
            if target_date not in ev["EXDATES"] and _matches_rrule_on_date(
                start_dt, _parse_rrule(ev["RRULE"]), target_date, local_tz
            ):
                occurs = True
        else:
            if all_day:
                end_date = (end_dt - timedelta(seconds=1)).date() if end_dt > start_dt else start_dt.date()
                occurs = start_dt.date() <= target_date <= end_date
            else:
                occurs = start_dt.date() == target_date

        if not occurs:
            continue

        summary = _unescape_text(ev.get("SUMMARY") or "Untitled meeting")
        if all_day:
            start_str, end_str = "00:00", "23:59"
        else:
            occ_start = datetime.combine(target_date, start_dt.time())
            occ_end = occ_start + duration
            start_str = occ_start.strftime("%H:%M")
            end_str = occ_end.strftime("%H:%M") if occ_end.date() == target_date else "23:59"

        out.append(
            {
                "name": summary,
                "start": start_str,
                "end": end_str,
                "all_day": all_day,
                "location": _unescape_text(ev.get("LOCATION", "")),
                "link": _extract_meeting_link(ev),
                "source": "calendar",
            }
        )

    out.sort(key=lambda m: (0 if m["all_day"] else 1, m["start"], m["name"].lower()))
    return out


def read_ics_text(source: str | None = None, *, cache_ttl_s: float = _CACHE_TTL_S) -> str:
    """Read-only fetch from a local .ics path or http(s)/webcal URL."""
    if not permissions.is_granted("personal_info"):
        return ""
    resolved = normalize_source(source)
    if not resolved:
        return ""
    lower = resolved.lower()
    if lower.startswith(("http://", "https://")):
        if not permissions.lookup_allowed():
            return ""
        ok, _ = permissions.validate_public_http_url(resolved, resolve_dns=True)
        if not ok:
            return ""
        now = time.monotonic()
        with _CACHE_LOCK:
            cached = _FEED_CACHE.get(resolved)
            if cached is not None and (now - cached[0]) < cache_ttl_s:
                return cached[1]
        try:
            current = resolved
            resp = None
            for _ in range(4):
                if not permissions.lookup_allowed():
                    return ""
                try:
                    resp = requests.get(current, timeout=6, allow_redirects=False)
                except TypeError:
                    resp = requests.get(current, timeout=6)
                    final_url = str(getattr(resp, "url", "") or "").strip()
                    if final_url:
                        ok_final, _ = permissions.validate_public_http_url(final_url, resolve_dns=True)
                        if not ok_final:
                            return ""
                    break
                status = getattr(resp, "status_code", 200)
                if isinstance(status, int) and status in (301, 302, 303, 307, 308):
                    loc = (getattr(resp, "headers", None) or {}).get("Location", "").strip()
                    if not loc:
                        break
                    nxt = urljoin(current, loc)
                    ok_next, _ = permissions.validate_public_http_url(nxt, resolve_dns=True)
                    if not ok_next:
                        return ""
                    current = nxt
                    continue
                break
            if resp is None:
                return ""
            resp.raise_for_status()
            text = resp.text
            with _CACHE_LOCK:
                _FEED_CACHE[resolved] = (now, text)
            return text
        except Exception:
            with _CACHE_LOCK:
                cached = _FEED_CACHE.get(resolved)
            return cached[1] if cached is not None else ""

    if lower.startswith("file://"):
        parsed = urlparse(resolved)
        path_str = unquote(parsed.path)
        if len(path_str) >= 3 and path_str[0] == "/" and path_str[2] == ":":
            path_str = path_str[1:]
        path = Path(path_str)
    else:
        path = Path(resolved)

    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.calendar_ics:389", _nikki_exc)
        return ""


def all_today_events(now: datetime | None = None, source: str | None = None) -> list[dict]:
    """All meetings/events from the configured read-only calendar for today's date."""
    now = now or datetime.now()
    raw = read_ics_text(source)
    if not raw:
        return []
    return parse_ics(raw, target_date=now.date())


def today_events(now: datetime | None = None, source: str | None = None) -> list[dict]:
    """Today's calendar events not yet ended (for morning briefing & upcoming checks)."""
    now = now or datetime.now()
    out = []
    for event in all_today_events(now, source=source):
        if event.get("all_day"):
            out.append(event)
            continue
        end = datetime.strptime(event["end"], "%H:%M").time()
        if end >= now.time():
            out.append(event)
    return out
