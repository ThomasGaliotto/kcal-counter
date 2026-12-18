"""Food quality, Yuka-style: Nutri-Score (A-E), NOVA processing group (1-4) and additives.

- Nutri-Score: the 2023 algorithm (general foods, fats/oils/nuts, beverages; cheese and red meat
  have their own protein rules). Alcoholic drinks get no grade, plain water is always A.
  Barcoded products keep Open Food Facts' official grade ("off"); without one it's computed from the
  label's values ("calc"); photo and text meals are computed from the AI's estimates ("ai").
- NOVA: from Open Food Facts for barcodes, estimated by the AI otherwise.
- Additives: Open Food Facts only (a photo can't show them), rated with a short curated list.
- A meal's or day's grade is the kcal-weighted average of its foods' grades.
"""

import re

GRADES = "ABCDE"
CATEGORIES = {"general", "fat", "cheese", "red_meat", "beverage"}
NUTRIENTS = ("sugars_100g", "satfat_100g", "salt_100g", "fiber_100g")


def _points(value: float, thresholds) -> int:
    """Number of thresholds strictly exceeded."""
    return sum(value > t for t in thresholds)


ENERGY = (335, 670, 1005, 1340, 1675, 2010, 2345, 2680, 3015, 3350)  # kJ
SUGARS = (3.4, 6.8, 10, 14, 17, 20, 24, 27, 31, 34, 37, 41, 44, 48, 51)
SATFAT = tuple(range(1, 11))
SALT = tuple(round(0.2 * k, 1) for k in range(1, 21))
PROTEIN = (2.4, 4.8, 7.2, 9.6, 12, 14, 17)
FIBER = (3.0, 4.1, 5.2, 6.3, 7.4)

DRINK_ENERGY = (30, 90, 150, 210, 240, 270, 300, 330, 360, 390)
DRINK_SUGARS = (0.5, 2, 3.5, 5, 6, 7, 8, 9, 10, 11)
DRINK_PROTEIN = (1.2, 1.5, 1.8, 2.1, 2.4, 2.7, 3.0)

FAT_ENERGY = tuple(120 * k for k in range(1, 11))  # kJ from saturated fat
FAT_RATIO = (10, 16, 22, 28, 34, 40, 46, 52, 58, 64)  # saturated fat, % of fat

WATER = re.compile(r"^(eau|water)\b", re.I)


def _fvl(pct: float, drink: bool) -> int:
    steps = (2, 4, 6) if drink else (1, 2, 5)
    return steps[2] if pct > 80 else steps[1] if pct > 60 else steps[0] if pct > 40 else 0


def nutriscore(it: dict) -> str:
    """Letter A-E from an item's values per 100 g, or "" when it doesn't apply (alcohol)."""
    if (it.get("abv") or 0) >= 1.2:
        return ""
    cat = it.get("category") or "general"
    kj = (it.get("kcal_100g") or 0) * 4.184
    sugars, satfat = it.get("sugars_100g") or 0, it.get("satfat_100g") or 0
    salt, fiber = it.get("salt_100g") or 0, it.get("fiber_100g") or 0
    protein, fat, fvl = it.get("protein_100g") or 0, it.get("fat_100g") or 0, it.get("fvl_pct") or 0

    if cat == "beverage":
        if WATER.match(it.get("name", "")) and kj < 20:
            return "A"
        n = (_points(kj, DRINK_ENERGY) + _points(sugars, DRINK_SUGARS) + _points(satfat, SATFAT)
             + _points(salt, SALT))
        score = n - _points(protein, DRINK_PROTEIN) - _points(fiber, FIBER) - _fvl(fvl, True)
        return "B" if score <= 2 else "C" if score <= 6 else "D" if score <= 9 else "E"

    if cat == "fat":
        ratio = satfat / fat * 100 if fat else 0
        n = (_points(satfat * 37, FAT_ENERGY) + _points(sugars, SUGARS) + _points(ratio, FAT_RATIO)
             + _points(salt, SALT))
        p = _points(protein, PROTEIN) if n < 7 else 0
        score = n - p - _points(fiber, FIBER) - _fvl(fvl, False)
        return "A" if score <= -6 else "B" if score <= 2 else "C" if score <= 10 else "D" if score <= 18 else "E"

    n = _points(kj, ENERGY) + _points(sugars, SUGARS) + _points(satfat, SATFAT) + _points(salt, SALT)
    p = _points(protein, PROTEIN)
    if cat == "red_meat":
        p = min(p, 2)
    if n >= 11 and cat != "cheese":
        p = 0
    score = n - p - _points(fiber, FIBER) - _fvl(fvl, False)
    return "A" if score <= 0 else "B" if score <= 2 else "C" if score <= 10 else "D" if score <= 18 else "E"


# Additives worth flagging (EFSA re-evaluations, IARC, the "Southampton" colours…). Others: no known concern.
AVOID = {
    "E102": "tartrazine", "E104": "jaune de quinoléine", "E110": "jaune orangé S", "E122": "azorubine",
    "E124": "ponceau 4R", "E129": "rouge allura", "E150c": "caramel ammoniacal", "E150d": "caramel au sulfite d'ammonium",
    "E171": "dioxyde de titane", "E249": "nitrite de potassium", "E250": "nitrite de sodium",
    "E251": "nitrate de sodium", "E252": "nitrate de potassium", "E320": "BHA", "E321": "BHT",
    "E950": "acésulfame K", "E951": "aspartame", "E955": "sucralose",
}
LIMIT = {
    "E211": "benzoate de sodium", "E220": "dioxyde de soufre", "E223": "métabisulfite de sodium",
    "E224": "métabisulfite de potassium", "E338": "acide phosphorique", "E339": "phosphates de sodium",
    "E340": "phosphates de potassium", "E341": "phosphates de calcium", "E407": "carraghénanes",
    "E433": "polysorbate 80", "E435": "polysorbate 60", "E450": "diphosphates", "E451": "triphosphates",
    "E452": "polyphosphates", "E466": "carboxyméthylcellulose", "E621": "glutamate monosodique",
    "E952": "cyclamate", "E954": "saccharine",
}


def additive_code(tag: str) -> str:
    """'en:e322i' -> 'E322i'."""
    code = tag.split(":")[-1].strip()
    return code[:1].upper() + code[1:].lower() if code else ""


def additive_risk(code: str) -> str:
    """'avoid', 'limit' or '' for an additive code (E450i counts as E450)."""
    base = re.match(r"E\d+[a-d]?", code)
    for key in filter(None, {code, base and base.group(0), base and re.sub(r"[a-d]$", "", base.group(0))}):
        if key in AVOID:
            return "avoid"
        if key in LIMIT:
            return "limit"
    return ""


def _num(v, hi: float) -> float:
    try:
        return min(hi, max(0.0, round(float(v), 1)))
    except (TypeError, ValueError):
        return 0.0


def rate(it: dict) -> dict:
    """Clean an item's quality fields and (re)compute its Nutri-Score.
    An official Open Food Facts grade is kept; items without quality data (old meals) get none."""
    for k in NUTRIENTS:
        it[k] = _num(it.get(k), 100)
    it["fvl_pct"] = _num(it.get("fvl_pct"), 100)
    try:
        nova = int(it.get("nova") or 0)
    except (TypeError, ValueError):
        nova = 0
    it["nova"] = nova if 1 <= nova <= 4 else 0
    cat = it.get("category") or ""
    it["category"] = cat if cat in CATEGORIES else ("general" if cat else "")
    it["additives"] = [str(a)[:12] for a in (it.get("additives") or [])][:40]
    # flagged ones, with their name, for the review screen: "E250 nitrite de sodium"
    names = {**AVOID, **LIMIT}
    flag = lambda risk: [f"{c} {names.get(re.sub(r'[a-d]?i*$', '', c), names.get(c, ''))}".strip()  # noqa: E731
                         for c in it["additives"] if additive_risk(c) == risk]
    it["additives_avoid"], it["additives_limit"] = flag("avoid"), flag("limit")
    src = it.get("nutriscore_src") or ""
    if src == "off" and (it.get("nutriscore") or "") in GRADES and it.get("nutriscore"):
        return it
    if not it["category"]:
        it["nutriscore"], it["nutriscore_src"] = "", ""
        return it
    it["nutriscore"] = nutriscore(it)
    it["nutriscore_src"] = "calc" if src in ("off", "calc") else "ai"
    return it


def summary(items: list[dict]) -> dict:
    """kcal-weighted grade of a set of foods, and the share of kcal that is rated / A-B / ultra-processed."""
    graded = scored = ab = nova4 = novad = total = 0.0
    for it in items:
        kcal = (it.get("grams") or 0) * (it.get("kcal_100g") or 0) / 100
        total += kcal
        g = it.get("nutriscore") or ""
        if g in GRADES and g:
            graded += kcal
            scored += kcal * (GRADES.index(g) + 1)
            ab += kcal if g in "AB" else 0
        if it.get("nova"):
            novad += kcal
            nova4 += kcal if it["nova"] == 4 else 0
    grade = GRADES[min(4, max(0, int(scored / graded + 0.5) - 1))] if graded > 0 else ""
    return {
        "grade": grade,
        "kcal": total, "graded_kcal": graded, "ab_kcal": ab, "nova_kcal": novad, "nova4_kcal": nova4,
    }
