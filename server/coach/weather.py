"""Weather for the session of the day (docs/coach/SPEC-coach-brique-3.md, section 6).

Provider: Open-Meteo (https://open-meteo.com), free for non-commercial use without key nor identification, up to
10 000 calls a day; data under CC BY 4.0, credited next to where it is shown. It has no official warnings: storms
and freezing rain come from the weather code. Only an approximate position (0.1°, about 10 km) is sent, never
stored in the recommendation log nor given to the LLM. Answers are cached one hour per position.
"""

import time

import httpx

URL = "https://api.open-meteo.com/v1/forecast"
CACHE_S = 3600
_cache: dict[tuple, tuple[float, dict | None]] = {}

THUNDER = range(95, 100)
FREEZING = (56, 57, 66, 67)  # freezing drizzle and rain
CODE_TEXT = {0: "ciel dégagé", 1: "peu nuageux", 2: "nuageux", 3: "couvert", 45: "brouillard", 48: "brouillard givrant",
             51: "bruine", 53: "bruine", 55: "bruine forte", 56: "bruine verglaçante", 57: "bruine verglaçante",
             61: "pluie faible", 63: "pluie", 65: "forte pluie", 66: "pluie verglaçante", 67: "pluie verglaçante",
             71: "neige faible", 73: "neige", 75: "forte neige", 77: "grésil", 80: "averses", 81: "averses",
             82: "fortes averses", 85: "averses de neige", 86: "averses de neige", 95: "orage", 96: "orage avec grêle",
             99: "orage avec grêle"}


def approx(lat: float, lon: float) -> tuple[float, float]:
    """About 10 km: enough for the weather, not a home address."""
    return round(lat, 1), round(lon, 1)


def parse(raw: dict) -> dict | None:
    """Open-Meteo "current" block -> the conditions the decision uses."""
    c = (raw or {}).get("current")
    if not c:
        return None
    code = int(c.get("weather_code") or 0)
    temp = c.get("temperature_2m")
    rain = float(c.get("precipitation") or 0)
    ice = code in FREEZING or (temp is not None and temp <= 0.5 and rain > 0)
    return {"available": True, "temp_c": temp, "feels_c": c.get("apparent_temperature"), "rain_mmh": rain,
            "gust_kmh": c.get("wind_gusts_10m"), "code": code, "text": CODE_TEXT.get(code, ""),
            "thunder": code in THUNDER, "ice": ice, "alert": False, "night": c.get("is_day") == 0}


def current(lat: float, lon: float, client: httpx.Client | None = None) -> dict | None:
    """Current weather at an approximate position, or None when the service can't be reached."""
    key = approx(lat, lon)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    params = {"latitude": key[0], "longitude": key[1], "timezone": "auto", "wind_speed_unit": "kmh",
              "current": "temperature_2m,apparent_temperature,precipitation,weather_code,wind_gusts_10m,is_day"}
    try:
        if client:
            r = client.get(URL, params=params, timeout=6)
        else:
            with httpx.Client(timeout=6) as c:
                r = c.get(URL, params=params)
        r.raise_for_status()
        w = parse(r.json())
    except (httpx.HTTPError, ValueError):
        w = None
    _cache[key] = (time.time(), w)
    return w
