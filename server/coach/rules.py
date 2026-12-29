"""Versioned parameters of the coach (docs/coach/SPEC-coach-brique-1.md, section 5).

Starting values, to calibrate. Each bilan and verdict stores the version it was computed with: change a value
-> bump VERSION, so past verdicts stay explainable.
"""

VERSION = "v2"  # v2: running and cycling progress together (two goals in one season)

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

# ---------- Plan (docs/coach/SPEC-coach-brique-2.md) ----------
TAPER_WEEKS = 3
TRANSITION_WEEKS = 6           # when the sport changes from the previous A race
SPECIFIC_MAX, SPECIFIC_SHARE = 10, 0.6
MIN_PREP_WEEKS = 4             # under this, the transition is shortened, then the preparation is said to be short
RECOVERY_WEEKS = 2             # after an A race
MAINTENANCE_WEEKS = 4          # "entretien" after the last A race (then a new cycle starts)
SHARE = {"base": 0.75, "specifique": 0.85, "affutage": 0.90, "recuperation": 0.75, "entretien": 0.75}
# dominant sport when the next A race is in the other sport: both goals are prepared together
SHARE_BOTH = {"base": 0.65, "specifique": 0.80}
# the running endurance carries over to the bike (never the reverse): when the bike leads, its volume may take the
# time the running gives up, up to +25 % a week, the total still growing by 8 % at most
RUN_TO_BIKE = 0.25
TRANSITION_SHARE = (0.50, 0.80)  # dominant sport, from the first to the last transition week
KEYS = {"transition": 1, "base": 1, "specifique": 1, "affutage": 1, "recuperation": 0, "entretien": 1}  # + long
LONG_PHASES = ("base", "specifique", "entretien")
RENFO = {"transition": ["renfo_jambes", "renfo_gainage"], "base": ["renfo_jambes", "renfo_gainage"],
         "specifique": ["renfo_jambes"], "affutage": ["renfo_leger"], "recuperation": ["mobilite"],
         "entretien": ["renfo_jambes", "renfo_gainage"]}
KEY_TYPES = {
    "trail": {"transition": ["trail_seuil"], "base": ["trail_cotes", "trail_seuil"],
              "specifique": ["trail_descente", "trail_marche_cote", "trail_cotes"], "affutage": ["trail_vma"],
              "entretien": ["trail_seuil", "trail_cotes"]},
    "mtb": {"transition": ["mtb_intervalles"], "base": ["mtb_montee", "mtb_intervalles"],
            "specifique": ["mtb_montee", "mtb_technique"], "affutage": ["mtb_intervalles"],
            "entretien": ["mtb_montee", "mtb_technique"]},
}
TERRAIN_WEEKS = 3              # trail: the last specific weeks, the long outing is on terrain close to the race
TAPER = (0.75, 0.55, 0.35)     # volume of the taper weeks, race excluded
RECOVERY_SHARE = 0.50          # volume of the recovery weeks
EASY_SHARE_MIN = 0.80          # about 80 % of the time at an easy intensity
EASY_SHARE_TOL = 0.05          # "about": the key sessions are only cut under 75 %
KEY_SHARE = 0.20               # a key session: about 20 % of the sport's week
EASY_TYPICAL = {"trail": 50, "mtb": 75}  # minutes of an easy session
DAY_DEFAULT = {0: 75, 1: 75, 2: 75, 3: 75, 4: 75, 5: 240, 6: 240}  # minutes, when no day is given
HARD_GAP_DAYS = 2              # at least 48 h between two sessions hard for the legs
DPLUS_GROWTH, DPLUS_STEP = 0.10, 100   # weekly D+ increase: 10 %, at least 100 m
DPLUS_PER_HOUR = 400           # at most 400 m of D+ per hour of trail
DPLUS_SPECIFIC = 0.60          # specific phase: weekly D+ up to 60 % of the race's D+
DPLUS_LOW, DPLUS_LOW_WEEKS = 0.30, 2   # remark: under 30 % for 2 weeks
EASY_REMARK = 0.65             # remark: under 65 % of the time easy over 3 weeks
B_EASY_DAYS = (3, 7)           # easy days after a B race, by its length
LOAD_WATCH, LOAD_HIGH = 1.3, 1.5       # 7-day load / weekly mean over 28 days
LOAD_MIN_DAYS = 28
MISSED_ONE, MISSED_MORE = 0.80, 0.60   # restart volume after 1, or 2+ missed weeks
HARDER_RPE, HARDER_CUT = 2, 0.85       # RPE +2 twice in a row: next week -15 %
LOAD_CUT = 0.85

# ---------- Session of the day (docs/coach/SPEC-coach-brique-3.md) ----------
SHORTEN_MIN = 0.60             # a planned session is shortened down to 60 % of its time, not below
