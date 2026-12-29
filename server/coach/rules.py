"""Versioned parameters of the coach (docs/coach/SPEC-coach-brique-1.md, section 5).

Starting values, to calibrate. Each bilan and verdict stores the version it was computed with: change a value
-> bump VERSION, so past verdicts stay explainable.
"""

VERSION = "v1"

SPORTS = {
    "trail": {
        "unit": "km-effort",       # km + D+ (m) / 100
        "volume_growth": 0.08,     # weekly volume increase
        "long_growth": 0.10,       # weekly long outing increase
        "long_share_max": 0.55,    # long outing: at most this share of the week's volume
        "recovery_every": 4,       # every 4th week is lighter: no progression
        "taper_weeks": 3,
        "volume_min": 10.0,        # starting floor (km-effort per week)
        "long_min": 5.0,
        "effort_per_hour": 7.5,    # km-effort per hour when the history can't tell
    },
    "mtb": {
        "unit": "h",
        "volume_growth": 0.08,
        "long_growth": 0.10,
        "long_share_max": 0.55,
        "recovery_every": 4,
        "taper_weeks": 3,
        "volume_min": 2.0,         # hours per week
        "long_min": 1.0,
        "kmh": 20.0,               # race duration estimate: km / 20 + D+ / 800 (rough, to replace by the GPX)
        "climb_m_per_h": 800.0,
    },
}

BILAN_WEEKS = 12        # window: the last 12 full weeks, Monday to Sunday
VOLUME_WEEKS = 4        # weekly volume: mean of the last 4 full weeks, empty weeks included
LONG_WEEKS = 8          # long outing: biggest activity of the last 8 full weeks
TREND_UP, TREND_DOWN = 1.10, 0.90

CONFIDENCE_HIGH = (8, 6)  # at least 8 weeks of history and 6 active weeks
CONFIDENCE_MEDIUM = 4     # at least 4 weeks of history

REALISTIC, RISKY = 0.65, 0.50  # ratio = projected long outing / race demand
RELAX = 1.25                   # limiting factor: each factor in turn made 25 % better
ALT_MAX_WEEKS = 52             # alternative date: searched up to a year later

# Weekly follow-up (section 7)
LIGHT_WEEK_SHARE = 0.70        # expected volume of a lighter week: 70 % of the current volume
FOLLOW_WEEKS = 3               # adherence over the last 3 full weeks
ON_TRACK, WATCH = 0.80, 0.60   # adherence thresholds
SYNC_MAX_DAYS = 7              # older data: no conclusion
