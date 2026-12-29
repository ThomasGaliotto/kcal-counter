"""Session of the day (docs/coach/SPEC-coach-brique-3.md, section 3): a main session and an alternative from the
time available, the form, pain or illness, the plan, the recent load and the weather. Pure and deterministic:
the same inputs give the same answer.

inputs: {minutes, form (1-5, default 3), sick, alarm, pain: {zone, strong} | None,
         equipment: {home_trainer, treadmill, light}}
ctx: {today (date), hour, plan: {phase, sport, today: [planned], week: [planned], long_cap} | None,
      main_sport, last_legs_hard (date | None), load_ratio, sleep_h, weather (dict | None),
      week_done: {category: count}, hard_7d (bool), long_cap (minutes)}
A planned session: {id, session_type, minutes, elevation_m, role, status, day}.
"""

from datetime import date

from . import library, rules

VERSION = "v1"
LEG_ZONES = ("genou", "cheville", "pied", "mollet", "cuisse", "hanche")
PAIN_ZONES = {"genou": "au genou", "cheville": "à la cheville", "pied": "au pied", "mollet": "au mollet",
              "cuisse": "à la cuisse", "hanche": "à la hanche", "dos": "au dos", "epaule": "à l'épaule",
              "bras": "au bras ou au poignet", "autre": ""}
BLOCKED = {**{z: {"jambes_impact", "jambes_force"} for z in LEG_ZONES}, "dos": {"jambes_impact", "haut_du_corps"},
           "epaule": {"haut_du_corps"}, "bras": {"haut_du_corps"}, "autre": set()}
PHASE_TEXT = {"transition": "en transition", "base": "en phase de base", "specifique": "en phase spécifique",
              "affutage": "en affûtage", "recuperation": "en récupération", "entretien": "en entretien"}
SPORT_TEXT = {"trail": "trail", "mtb": "VTT"}
FOREST = ("cotes", "descente", "terrain", "longue", "technique")  # trail and MTB outings in the woods
REST = {"type": "repos", "name": "Repos", "sport": None, "categorie": "repos", "minutes": 0, "where": None,
        "structure": "Pas de séance aujourd'hui: dors, bois, mange normalement.", "intensity": "facile",
        "zones": [], "equipment": [], "planned_id": None, "elevation_m": None}
EASY_LEVELS = {"rouge": ("recup", "mobilite"), "orange": None}  # orange: any easy session, upper-body strength


def hm(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m:02d}" if h and m else f"{h} h" if h else f"{m} min"


# ---------- step 2: intensity allowed ----------
def level(inp: dict, ctx: dict) -> tuple[str, list[str]]:
    form, sleep, load = inp.get("form") or 3, ctx.get("sleep_h"), ctx.get("load_ratio")
    legs = _legs_days(ctx)
    red, orange = [], []
    if form <= 2:
        red.append(f"Forme {form} sur 5: récupération seulement.")
    if sleep is not None and sleep < 5:
        red.append(f"Moins de 5 h de sommeil ({_h(sleep)}): récupération seulement.")
    if load is not None and load > rules.LOAD_HIGH:
        red.append(f"Charge des 7 derniers jours {_r(load)} fois ta moyenne: récupération seulement.")
    if form == 3 and legs is not None and legs < 2:
        orange.append("Forme moyenne et jambes encore chargées: séance facile.")
    if sleep is not None and 5 <= sleep < 6:
        orange.append(f"Sommeil court ({_h(sleep)}): séance facile.")
    if load is not None and rules.LOAD_WATCH < load <= rules.LOAD_HIGH:
        orange.append(f"Charge des 7 derniers jours {_r(load)} fois ta moyenne: séance facile.")
    if ctx.get("low_energy"):
        orange.append("Séance allégée: tu manges nettement moins que ta dépense depuis 3 jours, "
                      "je remplace l'intensité par du facile.")
    if red:
        return "rouge", red
    if orange:
        return "orange", orange
    return "vert", []


def _h(x: float) -> str:
    return hm(round(x * 60))


def _r(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _legs_days(ctx: dict) -> int | None:
    d = ctx.get("last_legs_hard")
    return (ctx["today"] - d).days if d else None


# ---------- step 3: outside ----------
def outside(weather: dict | None, equipment: dict, hour: int) -> dict:
    """What the weather allows outdoors."""
    if not weather or not weather.get("available"):
        night = hour < 7 or hour >= 21
        return {"known": False, "forbidden": False, "indoor_only": False, "indoor_pref": False, "gusts": False,
                "night": night and not equipment.get("light"), "notes": ["Météo indisponible: une version "
                                                                          "intérieure et une version extérieure."]}
    notes = []
    forbidden = weather.get("thunder") or weather.get("alert") or weather.get("ice")
    if weather.get("thunder"):
        notes.append("Orage: pas de sortie dehors.")
    if weather.get("ice"):
        notes.append("Risque de verglas: pas de sortie dehors.")
    if weather.get("alert"):
        notes.append("Alerte météo: pas de sortie dehors.")
    gusts = (weather.get("gust_kmh") or 0) > 60
    if gusts and not forbidden:
        notes.append(f"Rafales à {round(weather['gust_kmh'])} km/h: pas de vélo dehors ni de forêt.")
    feels = weather.get("feels_c")
    indoor_only = feels is not None and (feels < -10 or feels > 35)
    if indoor_only and not forbidden:
        notes.append(f"Ressenti {round(feels)} °C: séance à l'intérieur.")
    indoor_pref = (weather.get("rain_mmh") or 0) > 2
    if indoor_pref and not forbidden:
        notes.append(f"Pluie ({_r(weather['rain_mmh'])} mm/h): intérieur conseillé, dehors possible.")
    night = bool(weather.get("night")) and not equipment.get("light")
    if night and not forbidden:
        notes.append("Il fait nuit et tu n'as pas d'éclairage: séance à l'intérieur.")
    return {"known": True, "forbidden": bool(forbidden), "indoor_only": indoor_only, "indoor_pref": indoor_pref,
            "gusts": gusts, "night": night, "notes": notes}


def can_indoor(t: dict, equipment: dict) -> bool:
    if t["sport"] in ("renfo", "mobilite"):
        return True
    if not t["interieur_possible"]:
        return False
    return bool(equipment.get("treadmill")) if t["sport"] == "trail" else bool(equipment.get("home_trainer"))


def can_outdoor(t: dict, env: dict) -> bool:
    if t["sport"] in ("renfo", "mobilite"):
        return True
    if env["forbidden"] or env["indoor_only"] or env["night"]:
        return False
    if env["gusts"] and (t["sport"] == "mtb" or t["categorie"] in FOREST):
        return False
    return True


# ---------- filters ----------
def _fits_time(t: dict, minutes: int, planned: bool) -> bool:
    """Section 3, durations: under 20 min only mobility and core; the long outing only from 2 h (unless planned)."""
    if t["duree_min"] > minutes:
        return False
    if minutes < 20:
        return t["id"] in ("mobilite", "renfo_leger")
    if t["categorie"] in ("longue", "terrain") and not planned:
        return minutes >= 120
    return True


def _allowed(t: dict, lvl: str, ctx: dict, pain: dict | None, phase: str | None) -> str | None:
    """None when allowed, else why not."""
    if t["categorie"] == "epreuve":
        return "épreuve"
    legs = _legs_days(ctx)
    if lvl == "rouge" and t["categorie"] not in EASY_LEVELS["rouge"]:
        return "rouge"
    if lvl == "orange" and not (t["intensite"] == "facile" or t["id"] in ("renfo_gainage", "renfo_leger")):
        return "orange"
    if phase == "recuperation" and t["intensite"] != "facile":
        return "phase"
    if legs is not None and legs < 2 and (t["legs_hard"] or "jambes_impact" in t["zones_musculaires"]):
        return "jambes"
    if pain and set(t["zones_musculaires"]) & BLOCKED.get(pain["zone"], set()):
        return "douleur"
    return None


def _session(t: dict, minutes: int, where: str | None, planned: dict | None = None) -> dict:
    name = t["nom"]
    if where == "interieur" and t["sport"] == "trail":
        name += " sur tapis"
    elif where == "interieur" and t["sport"] == "mtb":
        name += " sur home trainer"
    elev = planned.get("elevation_m") if planned else None
    if elev and planned and planned["minutes"]:
        elev = round(elev * minutes / planned["minutes"] / 10) * 10
    return {"type": t["id"], "name": name, "sport": t["sport"], "categorie": t["categorie"], "minutes": int(minutes),
            "where": where, "structure": t["structure"], "intensity": t["intensite"], "zones": t["zones_musculaires"],
            "equipment": t["materiel"], "planned_id": planned["id"] if planned else None,
            "elevation_m": elev if where != "interieur" else None}


def _where(t: dict, env: dict, equipment: dict) -> str | None:
    """Where the session goes, or None when it can't be done today."""
    if t["sport"] in ("renfo", "mobilite"):
        return "interieur"
    out, ind = can_outdoor(t, env), can_indoor(t, equipment)
    if env["indoor_pref"] and ind:
        return "interieur"
    if out:
        return "exterieur"
    return "interieur" if ind else None


def _support(ctx: dict) -> list[str]:
    """What the week lacks: strength first if none yet, then easy endurance, then mobility."""
    sport = ctx.get("main_sport") or "trail"
    other = "mtb" if sport == "trail" else "trail"
    done = ctx.get("week_done") or {}
    strength = ["renfo_jambes", "renfo_gainage"]
    easy = [f"{sport}_endurance", f"{other}_endurance", f"{sport}_recup", f"{other}_recup"]
    tail = ["mobilite", "renfo_leger"]
    return (strength + easy + tail) if not done.get("renfo") else (easy + strength + tail)


def decide(inp: dict, ctx: dict) -> dict:
    minutes = int(inp["minutes"])
    equipment = inp.get("equipment") or {}
    pain = inp.get("pain")
    plan = ctx.get("plan")
    phase = plan["phase"] if plan else None
    exclude = set(inp.get("exclude") or [])
    base = {"version": VERSION, "level": None, "main": None, "alternative": None, "reasons": [], "advice": None,
            "weather": [], "indoor_version": None}

    # step 1: stop
    if inp.get("alarm"):
        return {**base, "level": "arret", "advice": "Douleur dans la poitrine, malaise ou essoufflement anormal: "
                "arrête tout et appelle les secours (112). Aucune séance aujourd'hui."}
    if inp.get("sick"):
        return {**base, "level": "arret", "main": dict(REST),
                "reasons": ["Fièvre ou maladie: repos complet, sans séance de remplacement. "
                            "Reprends quand les symptômes ont disparu depuis 24 h."]}
    reasons = []
    if pain:
        where_txt = PAIN_ZONES.get(pain["zone"], "")
        reasons.append(f"Douleur {where_txt}: aucune séance qui sollicite cette zone.".replace("Douleur :", "Douleur:"))
        if pain.get("strong"):
            base["advice"] = "Douleur forte ou qui dure: demande l'avis d'un professionnel de santé (médecin, kiné)."

    lvl, why = level(inp, ctx)
    reasons += why
    env = outside(ctx.get("weather"), equipment, ctx.get("hour", 12))
    base["weather"] = env["notes"]
    legs = _legs_days(ctx)
    if legs is not None and legs < 2:
        reasons.append("Jambes sollicitées en dur il y a moins de 48 h: pas de séance dure des jambes ni de course.")

    # step 4: candidates in order
    cands: list[tuple[dict, dict | None, str]] = []  # (type, planned, origin)
    if plan:
        todays = sorted((s for s in plan["today"] if s["status"] in ("prevue", "adaptee")),
                        key=lambda s: s["role"] != "cle")
        cands += [(library.get(s["session_type"]), s, "prevue") for s in todays]
        week = sorted((s for s in plan["week"] if s["day"] > ctx["today"] and s["status"] in ("prevue", "adaptee")),
                      key=lambda s: (s["role"] != "cle", s["day"]))
        cands += [(library.get(s["session_type"]), s, "semaine") for s in week]
    elif lvl == "vert" and not ctx.get("hard_7d"):  # simplified mode: one hard session a week at most
        kinds = rules.KEY_TYPES[ctx.get("main_sport") or "trail"]["base"]
        cands += [(library.get(k), None, "simple") for k in kinds]
    cands += [(library.get(k), None, "soutien") for k in _support(ctx)]

    def pick(skip_cat: set, skip_types: set):
        for t, planned, origin in cands:
            if t["categorie"] in skip_cat or t["id"] in skip_types or t["categorie"] in exclude:
                continue
            if _allowed(t, lvl, ctx, pain, phase):
                continue
            if not _fits_time(t, minutes, planned is not None and origin == "prevue"):
                continue
            where = _where(t, env, equipment)
            if where is None:
                continue
            if planned:
                m = min(planned["minutes"], minutes)
                if m < planned["minutes"] * rules.SHORTEN_MIN:
                    continue  # too short to keep its purpose: another session instead
            elif t["categorie"] in ("longue", "terrain"):
                m = min(minutes, ctx.get("long_cap") or t["duree_max"], t["duree_max"])
            else:
                m = min(minutes, t["duree_max"])
            if m < t["duree_min"]:
                continue
            return _session(t, m, where, planned), planned, origin
        return None, None, None

    main, planned, origin = pick(set(), set())
    if main is None:
        main = dict(REST)
        reasons.append("Aucune séance ne passe aujourd'hui avec ces conditions: repos.")
    else:
        t = library.get(main["type"])
        if origin == "prevue" and planned["minutes"] > main["minutes"]:
            reasons.append(f"Séance prévue raccourcie à {hm(main['minutes'])} (au lieu de {hm(planned['minutes'])}).")
        elif origin == "semaine":
            reasons.append(f"Séance de la semaine avancée: « {t['nom']} » était prévue {_day(planned['day'])}.")
        elif origin == "prevue":
            reasons.append("C'est la séance prévue aujourd'hui.")
        if main["categorie"] in ("longue", "terrain") and minutes > main["minutes"] + 10:
            reasons.append(f"Tu as {hm(minutes)}, mais la sortie longue est limitée à {hm(main['minutes'])}: "
                           "c'est le plafond de ta progression cette semaine.")
        elif minutes > main["minutes"] + 20 and origin == "prevue":
            reasons.append("Avoir plus de temps ne change pas la séance: le plan fixe la durée.")
        if main["where"] == "interieur" and t["sport"] in ("trail", "mtb") and env["known"]:
            reasons.append("Version intérieure à cause de la météo.")
    if phase and main["type"] != "repos":
        what = SPORT_TEXT.get(plan.get("sport"), "")
        reasons.insert(0, f"Tu es {PHASE_TEXT[phase]}{' ' + what if what and phase != 'recuperation' else ''}.")
    if legs is not None and legs >= 2 and main["type"] != "repos" and library.get(main["type"])["legs_hard"]:
        reasons.append(f"Tes jambes ont eu {legs} jours sans séance dure.")
    if lvl == "vert" and not plan and main["type"] != "repos":
        reasons.append("Pas de plan actif: alternance simple selon tes 7 derniers jours.")

    # alternative: always another category
    alt = None
    if main["type"] != "repos":
        alt_cands = [(library.get(k), None, "soutien") for k in _support(ctx)]
        saved = cands
        cands = alt_cands + [c for c in saved if c[1] is not None]
        alt, _, _ = pick({main["categorie"]}, {main["type"]})
        cands = saved
        if alt is None:
            alt = dict(REST)
    elif lvl == "rouge" or pain:
        alt = None

    # weather unknown: an indoor and an outdoor version of the main session
    if not env["known"] and main["sport"] in ("trail", "mtb"):
        t = library.get(main["type"])
        if main["where"] == "exterieur" and can_indoor(t, equipment):
            base["indoor_version"] = _session(t, main["minutes"], "interieur")
        elif main["where"] == "exterieur":
            ind = next((library.get(k) for k in ("renfo_gainage", "renfo_jambes", "mobilite")
                        if not _allowed(library.get(k), lvl, ctx, pain, phase)
                        and _fits_time(library.get(k), minutes, False)), None)
            if ind:
                base["indoor_version"] = _session(ind, min(minutes, ind["duree_max"]), "interieur")
    return {**base, "level": lvl, "main": main, "alternative": alt, "reasons": reasons}


DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def _day(d: date) -> str:
    return DAYS[d.weekday()]


LEVEL_TEXT = {"vert": "Feu vert", "orange": "Séance facile", "rouge": "Récupération", "arret": "Stop"}


def text(r: dict) -> str:
    """The answer in plain words (section 4): the session, why, otherwise."""
    if r["level"] == "arret" and not r["main"]:
        return r["advice"]
    m = r["main"]
    head = f"{m['name']}, {hm(m['minutes'])}." if m["minutes"] else f"{m['name']}."
    parts = [head, m["structure"]]
    if r["reasons"]:
        parts.append("Pourquoi: " + " ".join(r["reasons"]))
    if r["alternative"]:
        a = r["alternative"]
        parts.append(f"Sinon: {a['name'].lower()}" + (f", {hm(a['minutes'])}." if a["minutes"] else "."))
    if r["advice"]:
        parts.append(r["advice"])
    return " ".join(parts)
