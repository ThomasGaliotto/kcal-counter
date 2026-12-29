"""Coach engine: the acceptance tables of docs/coach/SPEC-coach-brique-1.md (section 10), and the bilan."""

from datetime import date, timedelta

import pytest

from server.coach import engine

TODAY = date(2026, 12, 29)
ETHIAS = date(2027, 4, 11)
ROC = date(2027, 10, 8)


def level(volume, long, confidence="haute", per_hour=None):
    return {"weekly_volume": volume, "long_outing": long, "confidence": confidence, "effort_per_hour": per_hour}


# ---------- Trail Ethias: 45 km / 1 300 m D+ = 58 km-effort; 24 km / 750 m D+ = 31,5 ----------
def test_ethias_progression_weeks():
    assert engine.progression_weeks(TODAY, ETHIAS, "trail") == 11
    assert engine.demand("trail", 45000, 1300) == pytest.approx(58)
    assert engine.demand("trail", 24000, 750) == pytest.approx(31.5)


@pytest.mark.parametrize("volume, long, ceiling_km, projected, r45, l45, r24, l24", [
    (0, 0, 60, 11.0, 0.19, "deconseille", 0.35, "deconseille"),
    (20, 10, 60, 22.0, 0.38, "deconseille", 0.70, "realiste"),
    (25, 14, 60, 27.5, 0.47, "deconseille", 0.87, "realiste"),
    (30, 16, 60, 33.0, 0.57, "risque", 1.05, "realiste"),
    (35, 18, 70, 38.5, 0.66, "realiste", 1.22, "realiste"),
    (35, 18, 45, 24.8, 0.43, "deconseille", 0.79, "realiste"),
])
def test_ethias_table(volume, long, ceiling_km, projected, r45, l45, r24, l24):
    hours = ceiling_km / 7.5  # ceiling from the available hours, at the default 7.5 km-effort per hour
    assert engine.project("trail", volume, long, ceiling_km, 11) == pytest.approx(projected, abs=0.05)
    v45 = engine.verdict(level(volume, long), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                         hours, TODAY)
    v24 = engine.verdict(level(volume, long), {"sport": "trail", "day": ETHIAS, "distance_m": 24000, "elevation_m": 750},
                         hours, TODAY)
    assert (v45["ratio"], v45["level"]) == (pytest.approx(r45, abs=0.01), l45)
    assert (v24["ratio"], v24["level"]) == (pytest.approx(r24, abs=0.01), l24)


def test_ethias_limiting_factor_is_availability():
    v = engine.verdict(level(35, 18), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                       45 / 7.5, TODAY)
    assert v["limiting"] == "ceiling"
    assert v["reasons"][:2] == ["Ta sortie longue pourrait atteindre 24,8 km-effort sur les 58 du parcours.",
                                "Facteur limitant: tes disponibilités."]


def test_example_sentence_of_the_spec():
    v = engine.verdict(level(30, 16), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                       8, TODAY)
    assert v["label"] == "Risqué" and v["reasons"][0].startswith("Ta sortie longue pourrait atteindre 33 km-effort sur les 58")


# ---------- Roc d'Azur: 100,6 km / 2 680 m D+ = 8,38 h ----------
def test_roc_weeks_and_demand():
    assert engine.progression_weeks(TODAY, ROC, "mtb") == 37
    assert engine.demand("mtb", 100600, 2680) == pytest.approx(8.38, abs=0.01)


@pytest.mark.parametrize("volume, long, ceil, projected, ratio, lvl", [
    (3, 1.5, 6, 3.3, 0.39, "deconseille"),
    (3, 1.5, 8, 4.4, 0.53, "risque"),
    (5, 2.5, 10, 5.5, 0.66, "realiste"),
])
def test_roc_table(volume, long, ceil, projected, ratio, lvl):
    v = engine.verdict(level(volume, long), {"sport": "mtb", "day": ROC, "distance_m": 100600, "elevation_m": 2680},
                       ceil, TODAY)
    assert v["projected_long"] == pytest.approx(projected, abs=0.05)
    assert (v["ratio"], v["level"]) == (pytest.approx(ratio, abs=0.01), lvl)


# ---------- guards and alternative ----------
def test_past_race_refused():
    with pytest.raises(ValueError):
        engine.verdict(level(30, 16), {"sport": "trail", "day": TODAY, "distance_m": 10000, "elevation_m": 0}, 8, TODAY)


def test_less_than_three_weeks_no_gain():
    v = engine.verdict(level(30, 16), {"sport": "trail", "day": TODAY + timedelta(days=20), "distance_m": 20000,
                                       "elevation_m": 0}, 8, TODAY)
    assert v["weeks"] == 0 and v["projected_long"] == 16 and any("Moins de 3 semaines" in r for r in v["reasons"])


def test_low_confidence_is_provisional():
    v = engine.verdict(level(30, 16, "basse"), {"sport": "trail", "day": ETHIAS, "distance_m": 45000,
                                                "elevation_m": 1300}, 8, TODAY)
    assert v["provisional"] and any("provisoire" in r for r in v["reasons"])


def test_alternative_for_a_discouraged_race():
    v = engine.verdict(level(25, 14), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                       70 / 7.5, TODAY)
    alt = v["alternative"]
    # 27,5 km-effort reachable -> about 42 km-effort realistic, same profile as the 45 km: ~33 km
    assert alt["distance_km"] == pytest.approx(45 * (27.5 / 0.65) / 58, abs=0.2)
    later = date.fromisoformat(alt["date"])
    assert later > ETHIAS
    weeks = engine.progression_weeks(TODAY, later, "trail")
    assert engine.project("trail", 25, 14, 70, weeks) / 58 >= 0.65 > engine.project("trail", 25, 14, 70, weeks - 1) / 58


def test_no_alternative_date_when_the_time_available_can_never_be_enough():
    # 8 h a week: the long outing can't pass 55 % of 60 km-effort = 33, under 65 % of 58
    v = engine.verdict(level(20, 10), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                       8, TODAY)
    assert v["alternative"]["date"] is None and v["alternative"]["distance_km"] > 0


def test_no_availability_means_no_ceiling():
    v = engine.verdict(level(30, 16), {"sport": "trail", "day": ETHIAS, "distance_m": 45000, "elevation_m": 1300},
                       None, TODAY)
    assert v["ceiling"] is None and any("Disponibilités non renseignées" in r for r in v["reasons"])


# ---------- bilan ----------
def run(day, km=10.0, dplus=100.0, minutes=60, sport="trail", dup=None):
    return {"sport": sport, "start": f"{day.isoformat()}T08:00:00", "distance_m": km * 1000, "elevation_m": dplus,
            "duration_s": minutes * 60, "duplicate_of": dup}


MONDAY = date(2026, 12, 28)  # this week; last full week: 21-27 Dec


def test_bilan_without_history():
    b = engine.bilan([], "trail", TODAY)
    assert b["weekly_volume"] == 0 and b["long_outing"] == 0 and b["confidence"] == "basse"
    assert b["trend"] == "indeterminee" and b["history_weeks"] == 0


def test_bilan_four_days_of_history():
    b = engine.bilan([run(TODAY - timedelta(days=3)), run(TODAY)], "trail", TODAY)
    assert b["confidence"] == "basse"


def test_bilan_volumes_long_trend_confidence():
    acts = []
    for w in range(1, 13):  # 12 full weeks, one run per week: 11 km-effort, then 22 in the 4 last weeks
        day = MONDAY - timedelta(weeks=w) + timedelta(days=2)
        acts.append(run(day, km=20 if w <= 4 else 10, dplus=200 if w <= 4 else 100))
    acts.append(run(MONDAY - timedelta(weeks=2), km=30, dplus=500, dup=99))  # a duplicate: ignored
    acts.append(run(TODAY, km=50))                                            # this week: not a full week yet
    b = engine.bilan(acts, "trail", TODAY)
    assert b["weekly_volume"] == pytest.approx(22)
    assert b["long_outing"] == pytest.approx(22)
    assert b["active_weeks"] == 12 and b["history_weeks"] == 12 and b["confidence"] == "haute"
    assert b["trend"] == "hausse" and b["trend_ratio"] == 2.0


def test_bilan_counts_activities_without_hr_or_power_and_measures_effort_per_hour():
    acts = [run(MONDAY - timedelta(days=3), km=10, dplus=150, minutes=80)]
    b = engine.bilan(acts, "trail", TODAY)
    assert b["weekly_volume"] == pytest.approx(11.5 / 4, abs=0.01)
    assert b["effort_per_hour"] == pytest.approx(11.5 / (80 / 60), abs=0.01)


def test_bilan_mtb_in_hours():
    acts = [run(MONDAY - timedelta(days=1), sport="mtb", minutes=150), run(MONDAY - timedelta(days=9), sport="mtb", minutes=90)]
    b = engine.bilan(acts, "mtb", TODAY)
    assert b["weekly_volume"] == pytest.approx(4 / 4) and b["long_outing"] == 2.5 and b["unit"] == "h"


def test_effort_per_hour_feeds_the_ceiling():
    assert engine.ceiling("trail", 8, {"effort_per_hour": 9}) == 72
    assert engine.ceiling("trail", 8, {"effort_per_hour": None}) == 60
    assert engine.ceiling("mtb", 8) == 8
