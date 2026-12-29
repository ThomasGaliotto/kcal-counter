"""Coach, brique 2: library, phases, weeks, load, adaptation, multi-race verdict (SPEC-coach-brique-2.md)."""

from datetime import date, timedelta

import pytest

from server import db as dbmod
from server.coach import adapt, engine, importer, library, load, plan, rules, store

TRAIL = {"id": 1, "name": "Trail Ethias", "sport": "trail", "day": date(2027, 4, 11), "priority": "A",
         "distance_m": 45000, "elevation_m": 1300}
ROC = {"id": 2, "name": "Roc d'Azur", "sport": "mtb", "day": date(2027, 10, 8), "priority": "A",
       "distance_m": 100000, "elevation_m": 2667}  # about 8,33 h: the demand behind the spec's verdict table
START = date(2026, 12, 29)
CAPS = {0: 75, 1: 75, 2: 75, 3: 75, 4: 75, 5: 240, 6: 240}


def ctx(events, avail=None, days=None, sports=("trail", "mtb"), overrides=None):
    return {"eph": 7.5, "avail": avail or {"trail": 240, "mtb": 300}, "days": days or CAPS, "sports": list(sports),
            "events": events, "overrides": overrides or {}}


ORIGIN = {"monday": date(2026, 12, 28), "vol": {"trail": 180, "mtb": 120}, "long": {"trail": 90, "mtb": 90}, "dplus": 600}


# ---------- lot 1: library ----------
def test_library_is_consistent():
    ids = [s["id"] for s in library.SESSIONS]
    assert len(ids) == len(set(ids))
    for s in library.SESSIONS:
        assert 0 < s["duree_min"] <= s["duree_max"] and s["intensite"] in library.INTENSITIES
        assert set(s["zones_musculaires"]) <= set(library.ZONES) and s["categorie"] in library.CATEGORIES
    assert not library.get("mtb_technique")["interieur_possible"]  # the home trainer never replaces technique
    assert library.get("mtb_endurance")["interieur_possible"] and library.get("mtb_intervalles")["interieur_possible"]
    for sport in ("trail", "mtb"):
        assert library.get(f"{sport}_endurance")["intensite"] == "facile"
        for phase, kinds in rules.KEY_TYPES[sport].items():
            assert all(library.get(k)["sport"] == sport for k in kinds)


# ---------- lot 2: phases and priorities ----------
def test_phases_of_the_spec():
    r = plan.phases([TRAIL, ROC], START)
    got = [(p["type"], p["sport"], p["weeks"], str(p["start"]), str(p["end"])) for p in r["phases"]]
    assert got[:8] == [
        ("base", "trail", 5, "2026-12-28", "2027-01-31"),
        ("specifique", "trail", 7, "2027-02-01", "2027-03-21"),
        ("affutage", "trail", 3, "2027-03-22", "2027-04-11"),
        ("recuperation", "trail", 2, "2027-04-12", "2027-04-25"),
        ("transition", "mtb", 6, "2027-04-26", "2027-06-06"),
        ("base", "mtb", 6, "2027-06-07", "2027-07-18"),
        ("specifique", "mtb", 9, "2027-07-19", "2027-09-19"),
        ("affutage", "mtb", 3, "2027-09-20", "2027-10-08"),
    ]
    assert got[-1][0] == "entretien" and not r["conflicts"] and not r["warnings"]


def test_two_a_races_three_weeks_apart_conflict():
    other = {**TRAIL, "id": 3, "name": "Trail 2", "day": TRAIL["day"] + timedelta(weeks=3)}
    r = plan.phases([TRAIL, other], START)
    assert r["conflicts"] and r["conflicts"][0]["events"] == [1, 3]
    assert "priorité B" in r["conflicts"][0]["text"]
    assert all(p["event_id"] != 3 for p in r["phases"])  # never chosen for the user


def test_short_gap_shortens_the_transition_then_warns():
    roc = {**ROC, "day": TRAIL["day"] + timedelta(weeks=12)}  # 10 weeks after the recovery
    r = plan.phases([TRAIL, roc], START)
    tr = [p for p in r["phases"] if p["type"] == "transition"][0]
    assert tr["weeks"] == 3 and "Transition" in r["warnings"][0]
    roc = {**ROC, "day": TRAIL["day"] + timedelta(weeks=8)}
    r = plan.phases([TRAIL, roc], START)
    assert not [p for p in r["phases"] if p["type"] == "transition"] and "écourtée" in r["warnings"][0]


def test_race_too_close_is_only_a_taper():
    r = plan.phases([{**TRAIL, "day": START + timedelta(days=12)}], START)
    assert [p["type"] for p in r["phases"]][:2] == ["affutage", "recuperation"] and r["warnings"]


def test_b_race_lightens_the_week_and_the_days_after():
    b = {**TRAIL, "id": 3, "name": "Trail B", "priority": "B", "day": date(2027, 2, 21), "distance_m": 20000,
         "elevation_m": 600}
    r = plan.phases([TRAIL, b], START)
    assert [p["type"] for p in r["phases"]][:2] == ["base", "specifique"]  # B never changes the phases
    weeks = plan.build(r["phases"], ORIGIN, ctx([TRAIL, b]))
    wk = next(w for w in weeks if w["monday"] == date(2027, 2, 15))
    assert wk["light"] and not any(library.get(s["type"])["categorie"] == "longue" for s in wk["sessions"])
    easy_days = {b["day"] + timedelta(days=k) for k in range(1, plan.b_easy_days(b, 7.5) + 1)}
    after = [s for w in weeks for s in w["sessions"] if s["day"] in easy_days]
    assert after and not any(library.get(s["type"])["legs_hard"] for s in after)


def test_c_race_replaces_the_key_session():
    c = {**TRAIL, "id": 4, "name": "Trail C", "priority": "C", "day": date(2027, 1, 10), "distance_m": 12000,
         "elevation_m": 300}
    weeks = plan.build(plan.phases([TRAIL, c], START)["phases"], ORIGIN, ctx([TRAIL, c]))
    wk = next(w for w in weeks if w["monday"] == date(2027, 1, 4))
    keys = [s for s in wk["sessions"] if s["role"] == "cle" and library.get(s["type"])["categorie"] != "longue"]
    assert not keys and any(s["role"] == "epreuve" for s in wk["sessions"])


# ---------- lot 3: weeks ----------
def growth_ok(weeks, sport, factor=1 + rules.SPORTS["trail"]["volume_growth"], floor=150):
    """+8 % a week per sport; the bike, when it leads, may take the time the running gives up (+25 % at most),
    the running + bike total still within +8 %."""
    prev = prev_total = None
    for w in weeks:
        mins = {s: sum(x["minutes"] for x in w["sessions"] if x["sport"] == s and x["role"] != "epreuve")
                for s in ("trail", "mtb")}
        m, total = mins[sport], mins["trail"] + mins["mtb"]
        if w["phase"] in plan.PROGRESSION + ("entretien",) and not w["light"]:
            f = 1 + rules.RUN_TO_BIKE if sport == "mtb" and w["sport"] == "mtb" else factor
            if prev is not None and m > max(prev * f, floor) + 3:
                return f"{w['monday']}: {prev} -> {m}"
            transfer = sport == "mtb" and prev is not None and m > max(prev * factor, floor) + 2
            if transfer and total > max(prev_total * factor, floor) + 5:  # the bike took more than the running gave
                return f"{w['monday']}: total {prev_total} -> {total}"
            prev, prev_total = m, total
    return None


@pytest.mark.parametrize("origin, avail, days", [
    (ORIGIN, {"trail": 240, "mtb": 300}, CAPS),
    ({**ORIGIN, "vol": {"trail": 400, "mtb": 0}, "long": {"trail": 150, "mtb": 0}}, {"trail": None, "mtb": None}, CAPS),
    ({**ORIGIN, "vol": {"trail": 60, "mtb": 300}}, {"trail": 180, "mtb": 480}, {0: 60, 1: 0, 2: 90, 3: 0, 4: 60, 5: 300, 6: 300}),
])
def test_generated_weeks_respect_the_rules(origin, avail, days):
    weeks = plan.build(plan.phases([TRAIL, ROC], START)["phases"], origin, ctx([TRAIL, ROC], avail, days))
    prev = None
    for w in weeks:
        assert plan.check_week(w, prev, days, avail) == [], w["monday"]
        prev = w
    hard = sorted(s["day"] for w in weeks for s in w["sessions"] if library.get(s["type"])["legs_hard"])
    assert all((b - a).days >= 2 for a, b in zip(hard, hard[1:]))  # across weeks too
    for sport in ("trail", "mtb"):
        assert growth_ok(weeks, sport) is None
    longs = [s["minutes"] for w in weeks for s in w["sessions"] if s["type"] == "trail_longue" and not w["light"]]
    assert all(b <= a * 1.1 + 2 for a, b in zip(longs, longs[1:]))


def test_phase_content():
    weeks = plan.build(plan.phases([TRAIL, ROC], START)["phases"], ORIGIN, ctx([TRAIL, ROC]))
    by = {w["monday"]: w for w in weeks}
    base = by[date(2027, 1, 4)]
    assert sum(s["type"] == "trail_longue" for s in base["sessions"]) == 1
    assert sum(s["role"] == "cle" for s in base["sessions"]) == 2 and \
        sum(s["sport"] == "renfo" for s in base["sessions"]) == 2
    spec = by[date(2027, 3, 1)]
    assert any(s["type"] == "trail_terrain" for s in spec["sessions"])  # terrain close to the race, late in the phase
    assert sum(s["sport"] == "renfo" for s in spec["sessions"]) == 1
    taper = [by[date(2027, 3, 22)], by[date(2027, 3, 29)], by[date(2027, 4, 5)]]
    pre = by[date(2027, 3, 8)]["targets"]["trail"]
    assert [w["targets"]["trail"] for w in taper] == [round(pre * f) for f in rules.TAPER]
    assert any(s["role"] == "epreuve" and s["day"] == TRAIL["day"] for s in taper[2]["sessions"])
    rec = by[date(2027, 4, 12)]
    assert not any(s["role"] == "cle" for s in rec["sessions"]) and any(s["type"] == "mobilite" for s in rec["sessions"])
    # light week every 4th: the 4th base week
    assert by[date(2027, 1, 18)]["light"] and not by[date(2027, 1, 11)]["light"]
    # D+ reaches 60 % of the race's at the end of the specific phase
    assert by[date(2027, 3, 8)]["dplus"] == pytest.approx(1300 * 0.6, abs=20)
    # about 80 % easy
    for w in weeks:
        if w["phase"] in plan.PROGRESSION:
            assert plan._easy_ratio(w["sessions"]) >= rules.EASY_SHARE_MIN - rules.EASY_SHARE_TOL - 1e-9


def test_same_inputs_same_plan():
    ph = plan.phases([TRAIL, ROC], START)["phases"]
    assert plan.build(ph, ORIGIN, ctx([TRAIL, ROC])) == plan.build(ph, ORIGIN, ctx([TRAIL, ROC]))


def test_missed_week_never_increases_a_future_week():
    ph = plan.phases([TRAIL, ROC], START)["phases"]
    before = plan.build(ph, ORIGIN, ctx([TRAIL, ROC]))
    limits = {w["monday"].isoformat(): {sp: sum(s["minutes"] for s in w["sessions"] if s["sport"] == sp
                                                and s["role"] != "epreuve") for sp in ("trail", "mtb")}
              for w in before if w["monday"] >= date(2027, 2, 1)}
    c = ctx([TRAIL, ROC], overrides={"2027-02-01": {"cap": {"trail": 120, "mtb": 40}}})
    after = plan.build(ph, ORIGIN, {**c, "limits": limits})
    for a, b in zip(before, after):
        for sport in ("trail", "mtb"):
            m = lambda w: sum(s["minutes"] for s in w["sessions"] if s["sport"] == sport and s["role"] != "epreuve")  # noqa
            assert m(b) <= m(a) + 2, (b["monday"], sport)  # +2: minutes rounded per session
    assert sum(s["minutes"] for s in after[5]["sessions"] if s["sport"] == "trail") < 160


# ---------- lot 4: load ----------
def act(i, day, minutes, sport="trail", rpe=None, hr=None):
    return {"id": i, "sport": sport, "sport_type": "TrailRun", "start": f"{day}T08:00:00", "duration_s": minutes * 60,
            "distance_m": 10000, "elevation_m": 100, "rpe": rpe, "hr_avg": hr, "duplicate_of": None}


def test_rpe_sources():
    assert load.rpe_of(act(1, START, 60, rpe=6), 180) == (6.0, "saisi")
    assert load.rpe_of(act(1, START, 60, hr=160), 180) == (8.0, "fc")
    assert load.rpe_of(act(1, START, 60), None, "trail_cotes") == (8.0, "type")
    assert load.rpe_of(act(1, START, 60), None) == (4.0, "type")


def test_load_ratio():
    today = date(2027, 1, 31)
    steady = [act(k, today - timedelta(days=k), 60, rpe=5) for k in range(0, 30, 2)]
    assert load.summary(steady, today, None)["global"]["signal"] == "ok"
    spike = steady + [act(100 + k, today - timedelta(days=k), 90, rpe=7) for k in range(1, 6, 2)]
    s = load.summary(spike, today, None)
    assert s["global"]["ratio"] > 1.5 and s["global"]["signal"] == "retirer"
    assert s["muscles"]["jambes_impact"]["ratio"] == s["global"]["ratio"]
    short = [act(k, today - timedelta(days=k), 60, rpe=5) for k in range(0, 14)]
    assert load.summary(short, today, None)["global"]["ratio"] is None  # under 28 days: ignored


# ---------- lot 5: adaptation ----------
def planned(i, day, typ, minutes=60, status="prevue"):
    t = library.get(typ)
    return {"id": i, "day": day, "session_type": typ, "sport": t["sport"], "minutes": minutes,
            "role": "cle" if t["legs_hard"] else "soutien", "status": status, "activity_id": None, "note": None}


def test_match_done_missed_unplanned():
    mon = date(2027, 1, 4)
    sessions = [planned(1, mon, "trail_endurance"), planned(2, mon + timedelta(days=1), "trail_cotes"),
                planned(3, mon + timedelta(days=3), "trail_seuil")]
    acts = [act(10, mon, 50), act(11, mon + timedelta(days=2), 60), act(12, mon + timedelta(days=2), 90, "mtb")]
    st, unplanned = adapt.match(sessions, acts, mon + timedelta(days=3))
    assert st[1] == ("faite", 10) and st[2] == ("faite", 11)  # a key session matches the day after too
    assert st[3] == ("prevue", None) and [a["id"] for a in unplanned] == [12]


def test_missed_easy_session_changes_nothing_missed_key_moves_or_is_dropped():
    mon = date(2027, 1, 4)
    tue = mon + timedelta(days=1)
    s = [planned(1, mon, "trail_endurance", status="manquee"), planned(2, tue, "trail_cotes", status="manquee"),
         planned(3, mon + timedelta(days=6), "trail_longue", 120)]
    new, reasons = adapt.move_missed_keys(s, mon + timedelta(days=2), CAPS)
    assert len(new) == 1 and new[0]["session_type"] == "trail_cotes" and new[0]["status"] == "adaptee"
    assert (s[2]["day"] - new[0]["day"]).days >= 2 and "déplacée" in reasons[0]
    s = [planned(2, tue, "trail_cotes", status="manquee"), planned(3, mon + timedelta(days=4), "trail_longue", 120),
         planned(4, mon + timedelta(days=6), "trail_seuil")]
    new, reasons = adapt.move_missed_keys(s, mon + timedelta(days=3), CAPS)
    assert not new and "abandonnée" in reasons[0]


def test_monday_review():
    mon = date(2027, 1, 18)
    planned_w = {mon - timedelta(weeks=k): {"trail": 240} for k in range(1, 5)}
    done = {mon - timedelta(weeks=3): {"trail": 200}, mon - timedelta(weeks=2): {"trail": 220}}
    ov, reasons = adapt.monday_review(planned_w, done, mon, [], {}, set())
    assert ov["cap"]["trail"] == round(0.8 * 220) and "80 %" in reasons[0]
    done = {mon - timedelta(weeks=3): {"trail": 200}}
    ov, reasons = adapt.monday_review(planned_w, done, mon, [], {}, set())
    assert ov["cap"]["trail"] == round(0.6 * 200) and reasons[0].startswith("2 semaines manquées")
    ov, _ = adapt.monday_review(planned_w, done, mon, [], {}, {mon - timedelta(weeks=1), mon - timedelta(weeks=2)})
    assert "cap" not in ov  # weeks in pause aren't missed weeks
    ov, reasons = adapt.monday_review({}, {}, mon, [(8, 5), (7, 4), (9, 6)], {}, set())
    assert ov == {"cut": 0.85} and "15 %" in reasons[0]
    ov, _ = adapt.monday_review({}, {}, mon, [(8, 5), (5, 6)], {"signal": "retirer", "ratio": 1.6}, set())
    assert ov["cut"] == 0.85 and ov["easy_from"] == mon.isoformat()


def test_unplanned_activity_lightens_the_next_days():
    mon = date(2027, 1, 4)
    s = [planned(1, mon + timedelta(days=1), "trail_cotes"), planned(2, mon + timedelta(days=3), "trail_endurance", 70)]
    changed, reasons, done = adapt.after_unplanned(s, [act(9, mon, 120, "mtb", rpe=8)], mon, None, set())
    assert s[0]["session_type"] == "trail_endurance" and s[1]["minutes"] < 70 and done == [9] and reasons
    assert adapt.after_unplanned(s, [act(9, mon, 120, "mtb", rpe=8)], mon, None, {9})[0] == []  # once


# ---------- lot 6: multi-race verdict ----------
@pytest.mark.parametrize("vol, long, ceil, b1, l1, b2, l2", [
    (3, 1.5, 8, 0.53, "risque", 0.53, "risque"),
    (2, 1.5, 10, 0.66, "realiste", 0.42, "deconseille"),
    (3, 1.5, 10, 0.66, "realiste", 0.62, "risque"),
    (5, 2.5, 10, 0.66, "realiste", 0.66, "realiste"),
])
def test_roc_verdict_with_and_without_the_trail(vol, long, ceil, b1, l1, b2, l2):
    level = {"weekly_volume": vol, "long_outing": long, "confidence": "haute", "effort_per_hour": None}
    need = engine.demand("mtb", ROC["distance_m"], ROC["elevation_m"])
    v1 = engine.verdict(level, ROC, ceil, START)
    assert v1["weeks"] == 37 and v1["level"] == l1
    assert engine.project("mtb", vol, long, ceil, 37) / need == pytest.approx(b1, abs=0.01)
    start = plan.prep_start(plan.phases([TRAIL, ROC], START)["phases"], ROC["id"])
    v2 = engine.verdict(level, ROC, ceil, start)
    assert start == date(2027, 4, 26) and v2["weeks"] == 20 and v2["level"] == l2
    assert engine.project("mtb", vol, long, ceil, 20) / need == pytest.approx(b2, abs=0.01)


# ---------- through the API ----------
def seed(weeks=10, birth=1985):
    today = date.today()
    with dbmod.db() as conn:
        conn.execute("UPDATE users SET birth_year = ? WHERE id = 1", (birth,))
        for k in range(weeks * 7 // 2):
            d = today - timedelta(days=2 * k + 1)
            store.upsert(conn, 1, importer.from_strava({
                "id": 1000 + k, "sport_type": "TrailRun" if k % 3 else "Ride", "start_date_local": f"{d}T08:00:00Z",
                "moving_time": 3600 + 600 * (k % 4), "distance": 10000, "total_elevation_gain": 150}))
        store.record_sync(conn, 1, "strava", {"imported": 1})


def race(client, name, days, sport="trail", prio="A", km=45, dplus=1300):
    return client.post("/api/coach/events", json={"name": name, "sport": sport, "priority": prio, "distance_km": km,
                                                  "elevation_m": dplus,
                                                  "day": (date.today() + timedelta(days=days)).isoformat()})


def versions():
    with dbmod.db() as conn:
        return [(r["version"], r["status"], r["kind"]) for r in conn.execute("SELECT * FROM coach_plans ORDER BY version")]


def test_plan_view_and_recalculation_is_stable(client):
    seed()
    race(client, "Trail Ethias", 100)
    v = client.get("/api/coach/plan").json()
    assert v["plan"]["version"] == 1 and v["phases"][0]["label"] == "Base"
    assert len(v["week"]["days"]) == 7 and v["calendar"]
    assert v["load"]["global"]["ratio"] is not None
    client.get("/api/coach/plan")
    client.get("/api/coach/plan")
    assert versions() == [(1, "active", "creation")]  # no new data, same plan


def test_new_a_race_needs_confirmation_then_counts_in_the_verdict(client):
    seed()
    race(client, "Trail Ethias", 100)
    client.get("/api/coach/plan")
    race(client, "Roc", 280, "mtb", km=100, dplus=2667)
    v = client.get("/api/coach/plan").json()
    assert v["proposed"] and v["proposed"]["reason"] == "Objectif ajouté: Roc."
    assert not any(p["event"] == "Roc" for p in v["phases"])  # not applied before the confirmation
    v = client.post("/api/coach/plan/confirm").json()
    assert v["proposed"] is None and any(p["event"] == "Roc" and p["label"] == "Transition" for p in v["phases"])
    roc = next(e for e in client.get("/api/coach/events").json()["events"] if e["name"] == "Roc")
    assert roc["verdict"]["prep_start"] and "après la récupération de « Trail Ethias »" in roc["verdict"]["reasons"][1]
    # judged on the plan (bike kept during the trail block), not from a volume frozen until then
    assert roc["verdict"]["basis"] == "plan" and roc["verdict"]["reasons"][0].startswith("D'après ton plan")
    # the reference moved with the method: a change of method is never "objectif compromis"
    assert roc["follow_up"]["status"] == "dans_les_temps" and roc["remark"] is None
    assert any(d.startswith("Jusqu'à « Trail Ethias »: allonge la course à pied et garde au moins une sortie VTT")
               for d in roc["verdict"]["directions"])
    trail = next(e for e in client.get("/api/coach/events").json()["events"] if e["name"] == "Trail Ethias")
    assert any("elle prépare « Roc »" in d for d in trail["verdict"]["directions"])


def test_bike_kept_during_the_trail_block():
    """The other sport never disappears: at least one session a week, and the volume does not shrink week after
    week (it did when a too short bike session was dropped)."""
    weeks = plan.build(plan.phases([TRAIL, ROC], START)["phases"],
                       {**ORIGIN, "vol": {"trail": 96, "mtb": 81}, "long": {"trail": 100, "mtb": 149}},
                       ctx([TRAIL, ROC], {"trail": None, "mtb": None}, rules.DAY_DEFAULT))
    block = [w for w in weeks if w["event_id"] == TRAIL["id"] and w["phase"] in ("base", "specifique")]
    for w in block:
        assert any(s["sport"] == "mtb" for s in w["sessions"]), w["monday"]
    trail = [sum(s["minutes"] for s in w["sessions"] if s["sport"] == "trail") for w in block if not w["light"]]
    assert trail[-1] > trail[0] * 1.3


def test_reject_keeps_the_plan(client):
    seed()
    race(client, "Trail Ethias", 100)
    client.get("/api/coach/plan")
    race(client, "Roc", 280, "mtb", km=100, dplus=2667)
    v = client.post("/api/coach/plan/reject").json()
    assert v["proposed"] is None and not any(p["event"] == "Roc" for p in v["phases"])
    client.get("/api/coach/plan")
    assert client.get("/api/coach/plan").json()["proposed"] is None  # not proposed again


def test_conflict_is_shown(client):
    seed()
    race(client, "Trail Ethias", 100)
    race(client, "Trail 2", 121)
    client.post("/api/coach/plan/confirm")
    v = client.get("/api/coach/plan").json()
    assert v["plan"]["conflicts"] and "priorité B" in v["plan"]["conflicts"][0]["text"]


def test_move_respects_48h_and_can_be_undone(client):
    seed()
    race(client, "Trail Ethias", 100)
    v = client.get("/api/coach/plan", params={"week": (date.today() + timedelta(weeks=1)).isoformat()}).json()
    days = v["week"]["days"]
    hard = [(d["day"], s) for d in days for s in d["sessions"] if library.get(s["type"])["legs_hard"]]
    (d0, s0), (d1, _) = hard[0], hard[1]
    near = date.fromisoformat(d1) - timedelta(days=1)
    r = client.post(f"/api/coach/plan/sessions/{s0['id']}/move", json={"day": near.isoformat()})
    if (date.fromisoformat(d1) - near).days < 2 and near != date.fromisoformat(d0):
        assert r.status_code == 400 and "48 h" in r.json()["detail"]
    easy = next(s for d in days for s in d["sessions"] if s["role"] == "soutien" and s["sport"] in ("trail", "mtb"))
    free = next(d["day"] for d in days if not any(x["sport"] in ("trail", "mtb") for x in d["sessions"]))
    r = client.post(f"/api/coach/plan/sessions/{easy['id']}/move", json={"day": free})
    assert r.status_code == 200 and r.json()["plan"]["kind"] == "deplacement" and r.json()["plan"]["undoable"]
    r = client.post("/api/coach/plan/undo").json()
    assert r["plan"]["reason"].startswith("Annulé: Séance") and not r["plan"]["undoable"]
    r = client.get("/api/coach/plan", params={"week": (date.today() + timedelta(weeks=1)).isoformat()}).json()
    assert [s["id"] for d in r["week"]["days"] if d["day"] == free for s in d["sessions"]
            if s["type"] == easy["type"]] == []
    moved_back = [s for d in r["week"]["days"] for s in d["sessions"] if s["type"] == easy["type"]]
    assert any(s["minutes"] == easy["minutes"] for s in moved_back)


def test_days_rpe_library(client):
    seed()
    race(client, "Trail Ethias", 100)
    client.get("/api/coach/plan")
    r = client.put("/api/coach/days", json={"days": [60, 0, 60, 0, 60, 180, 240]})
    assert r.json()["days"]["1"] == 0
    v = client.get("/api/coach/plan", params={"week": (date.today() + timedelta(weeks=1)).isoformat()}).json()
    tue = v["week"]["days"][1]
    assert tue["max_min"] == 0 and not tue["sessions"]
    assert client.put("/api/coach/days", json={"days": [60] * 6}).status_code == 422
    with dbmod.db() as conn:
        aid = conn.execute("SELECT id FROM activities LIMIT 1").fetchone()[0]
    assert client.patch(f"/api/coach/activities/{aid}", json={"rpe": 7}).status_code == 200
    assert client.patch("/api/coach/activities/99999", json={"rpe": 7}).status_code == 404
    assert len(client.get("/api/coach/library").json()["sessions"]) == len(library.SESSIONS)


def test_resume_after_pause_has_no_intensity_first_week(client):
    seed()
    race(client, "Trail Ethias", 100)
    client.get("/api/coach/plan")
    client.post("/api/coach/pause", json={"reason": "blessure"})
    client.post("/api/coach/pause/end")
    v = client.get("/api/coach/plan").json()
    assert v["plan"]["kind"] == "reprise" and "pas d'intensité" in v["plan"]["reason"]
    week = [s for d in v["week"]["days"] for s in d["sessions"] if d["day"] >= date.today().isoformat()]
    for k in (0, 1):
        days = client.get("/api/coach/plan", params={"week": (date.today() + timedelta(weeks=k)).isoformat()}).json()
        for d in days["week"]["days"]:
            if date.today().isoformat() <= d["day"] <= (date.today() + timedelta(days=6)).isoformat():
                assert not any(s["intensity"] == "dur" for s in d["sessions"] if s["role"] != "epreuve"), d
    assert week is not None


def test_intensity_remark(client):
    seed()
    with dbmod.db() as conn:  # every activity felt hard
        conn.execute("UPDATE activities SET rpe = 7")
    race(client, "Trail Ethias", 100)
    e = client.get("/api/coach/events").json()["events"][0]
    assert "intensite" in e["follow_up"]["causes"] and "Intensité déséquilibrée" in e["remark"]["text"]
    assert e["follow_up"]["status"] != "dans_les_temps"


def test_monday_after_a_missed_week(client):
    today = date.today()
    seed()
    with dbmod.db() as conn:  # nothing done last week
        last = (engine.this_monday(today) - timedelta(weeks=1)).isoformat()
        conn.execute("DELETE FROM activities WHERE start >= ?", (last,))
    race(client, "Trail Ethias", 100)
    before = client.get("/api/coach/plan", params={"week": (today + timedelta(weeks=2)).isoformat()}).json()
    with dbmod.db() as conn:  # as if the plan had been made a week earlier: last week was planned
        pid, data = conn.execute("SELECT id, data FROM coach_plans WHERE status = 'active'").fetchone()
        import json
        d = json.loads(data)
        d["last_monday"] = last
        conn.execute("UPDATE coach_plans SET data = ? WHERE id = ?", (json.dumps(d), pid))
        for k in (1, 3, 6):
            conn.execute("INSERT INTO coach_planned (plan_id, day, session_type, sport, duration_s, role, status) "
                         "VALUES (?, ?, 'trail_endurance', 'trail', 3600, 'soutien', 'prevue')",
                         (pid, (date.fromisoformat(last) + timedelta(days=k)).isoformat()))
    v = client.get("/api/coach/plan").json()
    assert v["plan"]["kind"] == "lundi" and v["plan"]["reason"].startswith("Semaine manquée: reprise à 80 %")
    after = client.get("/api/coach/plan", params={"week": (today + timedelta(weeks=2)).isoformat()}).json()
    tot = lambda r: sum(s["minutes"] for d in r["week"]["days"] for s in d["sessions"] if s["role"] != "epreuve"
                        and s["sport"] in ("trail", "mtb"))  # noqa
    assert tot(after) <= tot(before) + 2
    v = client.get("/api/coach/plan").json()
    assert v["plan"]["kind"] == "lundi"  # once a week


def test_week_in_progress_uses_the_days_left():
    ph = plan.phases([TRAIL], START)["phases"]
    full = plan.build(ph, ORIGIN, ctx([TRAIL]))
    wed = date(2026, 12, 30)
    part = plan.build(ph, ORIGIN, {**ctx([TRAIL]), "from_day": wed, "hard_before": [date(2026, 12, 28)]})
    first = part[0]["sessions"]
    assert all(s["day"] >= wed for s in first)
    assert sum(s["role"] == "cle" for s in first) == 2  # the long outing and the key session are kept
    assert all(s["day"] >= date(2026, 12, 30) for s in first if library.get(s["type"])["legs_hard"])
    assert part[1:] == full[1:]  # the following weeks don't depend on the day of the week
