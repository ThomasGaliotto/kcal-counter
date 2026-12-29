"""Session library of the plan (docs/coach/SPEC-coach-brique-2.md, section 2: SeanceType).

Fixed, versioned with the rules: change a session -> bump VERSION. Durations in minutes.
- intensity: facile | modere | dur
- zones: muscle load, jambes_impact (running), jambes_force (cycling, squats), haut_du_corps
- hard_share: part of the session at a hard intensity (warm-up and cool-down excluded), for the 80 % easy rule
- rpe: expected perceived effort (1-10), to estimate the load when none is entered
- legs_hard: counts for the 48 h between two sessions hard for the legs (renfo included)
"""

VERSION = "v1"

INTENSITIES = ("facile", "modere", "dur")
ZONES = ("jambes_impact", "jambes_force", "haut_du_corps")
CATEGORIES = ("endurance", "longue", "cotes", "seuil", "intervalles", "descente", "terrain", "technique", "recup",
              "renfo", "mobilite", "epreuve")


def _s(id, sport, categorie, nom, dmin, dmax, intensite, zones, interieur, materiel, structure, rpe,
       hard_share=0.0, legs_hard=False):
    return {"id": id, "sport": sport, "categorie": categorie, "nom": nom, "duree_min": dmin, "duree_max": dmax,
            "intensite": intensite, "zones_musculaires": zones, "interieur_possible": interieur, "materiel": materiel,
            "structure": structure, "rpe": rpe, "hard_share": hard_share, "legs_hard": legs_hard}


SESSIONS = [
    # ---- trail / running ----
    _s("trail_endurance", "trail", "endurance", "Footing en endurance", 30, 90, "facile", ["jambes_impact"], True, [],
       "Allure facile, tu peux parler. Terrain varié si possible.", 3),
    _s("trail_longue", "trail", "longue", "Sortie longue", 60, 360, "facile", ["jambes_impact"], False,
       ["sac d'hydratation"], "Allure facile, marche en côte si besoin. Bois et mange toutes les 30 à 45 min.", 4,
       legs_hard=True),
    _s("trail_cotes", "trail", "cotes", "Côtes", 45, 80, "dur", ["jambes_impact", "jambes_force"], False, [],
       "20 min facile, puis 6 à 10 × 1 min 30 en montée soutenue, retour en descendant tranquille, 10 min facile.", 8,
       hard_share=0.4, legs_hard=True),
    _s("trail_marche_cote", "trail", "cotes", "Marche rapide en côte", 45, 90, "modere", ["jambes_force"], True,
       ["bâtons (optionnel)"], "15 min facile, puis 3 à 5 × 8 min de marche rapide en forte pente (ou tapis incliné), "
       "mains sur les cuisses ou bâtons.", 6, hard_share=0.5, legs_hard=True),
    _s("trail_seuil", "trail", "seuil", "Seuil", 45, 75, "dur", ["jambes_impact"], True, [],
       "20 min facile, puis 3 × 8 min à allure soutenue mais tenable (récup 2 min), 10 min facile.", 7,
       hard_share=0.4, legs_hard=True),
    _s("trail_vma", "trail", "intervalles", "Fractionné court", 45, 70, "dur", ["jambes_impact"], True, [],
       "20 min facile, puis 2 séries de 8 × 30 s vite / 30 s lent, 10 min facile.", 8, hard_share=0.3, legs_hard=True),
    _s("trail_descente", "trail", "descente", "Descentes", 45, 90, "modere", ["jambes_impact"], False, [],
       "Sur un sentier: 4 à 6 descentes de 3 à 5 min à bonne allure, remontée en marchant. Pied léger, regard loin.",
       6, hard_share=0.4, legs_hard=True),
    _s("trail_terrain", "trail", "terrain", "Sortie sur terrain proche de l'épreuve", 60, 300, "modere",
       ["jambes_impact", "jambes_force"], False, ["sac d'hydratation", "matériel de course"],
       "Parcours au profil de l'épreuve, à l'allure prévue le jour J. Teste le matériel et le ravitaillement.", 6,
       hard_share=0.2, legs_hard=True),
    _s("trail_recup", "trail", "recup", "Footing de récupération", 20, 45, "facile", ["jambes_impact"], True, [],
       "Très facile, sur terrain plat et souple.", 2),
    # ---- mtb / cycling ----
    _s("mtb_endurance", "mtb", "endurance", "Endurance à vélo", 45, 180, "facile", ["jambes_force"], True,
       ["vélo ou home trainer"], "Allure facile et régulière, cadence souple.", 3),
    _s("mtb_longue", "mtb", "longue", "Sortie longue VTT", 90, 420, "facile", ["jambes_force", "haut_du_corps"],
       False, ["VTT", "sac d'hydratation"], "Allure facile, mange toutes les 45 min. Teste la position et le matériel.",
       4, legs_hard=True),
    _s("mtb_montee", "mtb", "cotes", "Efforts soutenus en montée", 60, 120, "dur", ["jambes_force"], True,
       ["vélo ou home trainer"], "20 min facile, puis 3 à 5 × 8 à 12 min en montée à effort soutenu (récup 5 min), "
       "15 min facile.", 7, hard_share=0.4, legs_hard=True),
    _s("mtb_intervalles", "mtb", "intervalles", "Intervalles", 45, 90, "dur", ["jambes_force"], True,
       ["vélo ou home trainer"], "20 min facile, puis 2 séries de 6 × 1 min fort / 1 min facile, 15 min facile.", 8,
       hard_share=0.3, legs_hard=True),
    _s("mtb_technique", "mtb", "technique", "Technique VTT", 45, 120, "modere", ["haut_du_corps", "jambes_force"],
       False, ["VTT"], "Sur un sentier technique: virages, marches, passages raides, plusieurs fois chacun. "
       "Pas sur home trainer.", 5, hard_share=0.1),
    _s("mtb_recup", "mtb", "recup", "Vélo de récupération", 30, 60, "facile", ["jambes_force"], True,
       ["vélo ou home trainer"], "Très facile, petit braquet.", 2),
    # ---- strength, mobility ----
    _s("renfo_jambes", "renfo", "renfo", "Renfo jambes", 25, 45, "modere", ["jambes_force"], True, [],
       "Squats, fentes, montées de marche, mollets: 3 séries de 10 à 15, sans aller à l'échec.", 6,
       hard_share=0.5, legs_hard=True),
    _s("renfo_gainage", "renfo", "renfo", "Gainage et haut du corps", 20, 40, "modere", ["haut_du_corps"], True, [],
       "Planche, planche latérale, pompes, tirage élastique: 3 tours.", 5, hard_share=0.3),
    _s("renfo_leger", "renfo", "renfo", "Renfo léger", 15, 25, "facile", ["haut_du_corps"], True, [],
       "Gainage et mobilité, sans charge ni fatigue.", 3),
    _s("mobilite", "mobilite", "mobilite", "Mobilité", 15, 30, "facile", [], True, ["tapis"],
       "Hanches, chevilles, dos: mouvements lents, respiration calme.", 2),
    # ---- races (placed on their day) ----
    _s("epreuve_trail", "trail", "epreuve", "Épreuve", 30, 1440, "dur", ["jambes_impact", "jambes_force"], False,
       ["matériel de course"], "Le jour J.", 9, hard_share=0.8, legs_hard=True),
    _s("epreuve_mtb", "mtb", "epreuve", "Épreuve", 30, 1440, "dur", ["jambes_force", "haut_du_corps"], False,
       ["VTT"], "Le jour J.", 9, hard_share=0.8, legs_hard=True),
]

BY_ID = {s["id"]: s for s in SESSIONS}


def get(session_id: str) -> dict:
    return BY_ID[session_id]
