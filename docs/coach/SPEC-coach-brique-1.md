# kcal — Coach, brique 1 : import, bilan, verdict

## 0. Consignes pour Claude Code

- Lire d'abord `INTEGRATION-kcal.md`. En cas de contradiction, il l'emporte sur les specs.
- Réutiliser la stack en place : FastAPI, SQLite sans ORM, JavaScript sans framework.
- Avant de coder, proposer un plan court : fichiers touchés, migrations, points de conflit avec l'existant.
- Livrer dans l'ordre de la section 9, un lot à la fois, tests verts à chaque lot.
- Le calcul (sections 4 à 6) est du code déterministe et pur : pas d'appel à un LLM, pas d'accès réseau ni base, date du jour passée en paramètre.

### Feuille de route

| Brique | Contenu | Fichier |
|---|---|---|
| 1. Mesurer | Import, bilan, verdict, remarques | Ce fichier |
| 2. Planifier | Phases, multi-objectifs, adaptation | `SPEC-coach-brique-2.md` |
| 3. Séance du jour | Temps, forme, météo | `SPEC-coach-brique-3.md` |
| 4. Nutrition | Calories, glucides, ravitaillement | `SPEC-coach-brique-4.md` |

Lire les quatre fichiers avant de concevoir le modèle de données, mais coder une brique à la fois.

## 1. But

L'utilisateur saisit un objectif et ses disponibilités. L'app mesure son niveau à partir de son historique, puis dit si l'objectif est réaliste, risqué ou déconseillé, et pourquoi.

**Dans le périmètre** : import d'activités, bilan par sport, création d'objectif, verdict, suivi hebdomadaire avec remarques quand l'objectif est à risque.

**Hors périmètre** : plan d'entraînement, séance du jour, météo, ajustement nutritionnel, catalogue d'événements, envoi de séances sur la montre, comptes et paiement.

## 2. Import

### Sources

| Source | Rôle | Remarque |
|---|---|---|
| API Strava, déjà connectée dans kcal | Historique, puis nouvelles activités | Source principale de l'historique : la montre est récente |
| Garmin via `garminconnect`, déjà en place | Nouvelles activités, sommeil | Bibliothèque non officielle : peut casser, ne jamais bloquer l'app |
| Fichiers `.fit` / export Strava | Secours | Hors v1 |

L'historique Strava peut être importé même si la dépense énergétique vient de Garmin.

### Règles

- Chaque source est un adaptateur qui produit le format interne `Activite`. Le moteur ne connaît aucune source.
- Import idempotent : réimporter le même fichier ne crée rien.
- Doublons entre sources : même famille de sport, débuts à moins de 5 min d'écart, durées à moins de 10 % d'écart. Garder la version la plus riche (puissance > FC > durée seule) et tracer l'autre.
- Une activité illisible est signalée et ignorée ; elle ne bloque pas l'import.
- Les clés API restent hors du dépôt et des logs.
- Avant d'ouvrir l'app à d'autres : vérifier les conditions d'usage de Garmin et de Strava, en particulier l'envoi de données à un modèle d'IA.

## 3. Modèle de données

Toutes les entités portent un `user_id`, même avec un seul utilisateur. Unités : secondes, mètres, dates et heures locales au format ISO, comme dans le reste de kcal.

**Activite** : `id`, `user_id`, `source`, `source_id`, `sport`, `debut`, `duree_s`, `distance_m`, `d_plus_m`, `fc_moy?`, `puissance_moy?`, `rpe?`, `interieur`, `doublon_de?`

**ProfilSportif** : `user_id`, `fc_max?`, `ftp?`, `poids_kg?`, `materiel[]`

**Disponibilite** : `user_id`, `sport`, `heures_max_semaine`

**Objectif** : `id`, `user_id`, `nom`, `sport`, `date`, `distance_m`, `d_plus_m`, `temps_vise_s?`, `priorite` (A, B, C), `statut`

**Bilan** : `id`, `user_id`, `sport`, `calcule_le`, `volume_hebdo`, `sortie_longue`, `semaines_actives`, `tendance`, `endurance?`, `confiance`

**Verdict** : `id`, `objectif_id`, `bilan_id`, `calcule_le`, `niveau`, `ratio`, `raisons[]`, `version_regles`

**Trajectoire** : `id`, `objectif_id`, `semaine`, `volume_attendu`, `version`

**Remarque** : `id`, `objectif_id`, `creee_le`, `statut`, `adhesion`, `texte`, `action_choisie?`

**Pause** : `id`, `user_id`, `motif` (maladie, blessure, autre), `debut`, `fin?`

`Bilan`, `Verdict`, `Trajectoire` et `Remarque` sont historisés, jamais écrasés.

### Sports

| Famille | Contient | Unité de volume |
|---|---|---|
| `trail` | Course sur route, trail, tapis | km-effort = km + D+ (m) / 100 |
| `mtb` | VTT, route, gravel, home trainer | heures |
| `autre` | Tout le reste | Enregistré, non utilisé ici |

## 4. Bilan par sport

Fenêtre : les 12 dernières semaines complètes, lundi à dimanche.

- **volume_hebdo** : moyenne des 4 dernières semaines complètes, semaines vides comprises.
- **sortie_longue** : plus grosse activité des 8 dernières semaines, dans l'unité du sport.
- **semaines_actives** : nombre de semaines avec au moins une activité, sur 12.
- **tendance** : moyenne des 4 dernières semaines / moyenne des 4 précédentes. Hausse si > 1,10 ; baisse si < 0,90 ; sinon stable. Indéterminée si le dénominateur est nul.
- **endurance** : allure ou puissance rapportée à la FC sur les sorties faciles. Facultatif, affiché mais non utilisé dans le verdict v1.

### Confiance

| Niveau | Condition |
|---|---|
| Haute | Historique d'au moins 8 semaines et 6 semaines actives |
| Moyenne | Historique d'au moins 4 semaines |
| Basse | Moins de 4 semaines |

Une absence de données n'est pas une absence d'entraînement. En confiance basse, l'app propose d'importer un historique, sinon une séance test de 30 min facile. Le verdict est alors marqué « provisoire ».

## 5. Projection jusqu'à l'objectif

| Paramètre | trail | mtb |
|---|---|---|
| Hausse du volume par semaine | 8 % | 8 % |
| Hausse de la sortie longue par semaine | 10 % | 10 % |
| Part max de la sortie longue dans la semaine | 55 % | 55 % |
| Semaine allégée | 1 sur 4 | 1 sur 4 |
| Affûtage | 3 semaines | 3 semaines |
| Volume minimal de départ | 10 km-effort | 2 h |
| Sortie longue minimale de départ | 5 km-effort | 1 h |

Ces valeurs sont des hypothèses de départ, à calibrer. Elles vivent dans une configuration versionnée (`version_regles`), pas dans le code.

```
semaines = max(0, floor(jours_restants / 7) - affutage)
volume   = min(max(volume_hebdo, volume_min), plafond)
longue   = max(sortie_longue, longue_min)
meilleure = longue

pour s de 1 à semaines :
    si s % 4 == 0 : continuer          # semaine allégée, pas de progression
    volume  = min(volume * (1 + hausse_volume), plafond)
    longue  = max(longue, min(longue * (1 + hausse_longue), volume * part_max))
    meilleure = max(meilleure, longue)
```

`plafond` est le volume permis par les disponibilités : `heures_max_semaine` en VTT ; en trail, `heures_max_semaine × km-effort par heure` mesuré sur l'historique, 7,5 par défaut.

## 6. Verdict

**Exigence de l'épreuve**

- trail : `km + D+ / 100`
- mtb : durée estimée = `km / 20 + D+ / 800`, en heures. Formule grossière, à remplacer par une estimation issue du GPX et du niveau réel.

`ratio = meilleure / exigence`

| Niveau | Ratio | Réponse |
|---|---|---|
| Réaliste | ≥ 0,65 | Plan complet possible |
| Risqué | 0,50 à < 0,65 | Objectif « finir » |
| Déconseillé | < 0,50 | Proposer une distance plus courte ou une autre date |

### Raisons affichées

Toujours donner le facteur limitant : temps restant, sortie longue actuelle, volume actuel ou disponibilités. Pour l'identifier, relancer la projection en relâchant un facteur à la fois et garder celui qui améliore le plus le ratio.

Exemple : « Risqué. Ta sortie longue pourrait atteindre 33 km-effort sur les 58 du parcours. Facteur limitant : le temps restant. »

### Garde-fous

- Date passée : refuser. Moins de 3 semaines : aucun gain projeté, le niveau actuel sert de base.
- Douleur ou maladie signalée : suspendre le verdict et conseiller un avis médical si cela persiste.
- L'utilisateur peut garder un objectif déconseillé ; l'app l'indique sans bloquer.
- Le verdict estime une préparation, pas un risque médical.

## 7. Suivi et remarques sur l'objectif

### Trajectoire attendue

À la création de l'objectif, enregistrer le volume attendu de chaque semaine, issu de la projection (section 5). Semaine allégée : 70 % du volume courant. La trajectoire ne change que si l'utilisateur modifie l'objectif ou accepte un nouveau plan ; sinon le retard serait masqué à chaque recalcul.

### Évaluation

Chaque lundi, et à chaque changement d'objectif, de disponibilité ou import d'historique :

- `adhesion` = volume réalisé / volume attendu, sur les 3 dernières semaines complètes
- nouveau verdict (section 6) à partir du niveau réel

| Statut | Condition | Remarque |
|---|---|---|
| Dans les temps | adhésion ≥ 0,80 | Aucune, sauf retour à ce statut |
| À surveiller | 0,60 à < 0,80, ou une semaine sans séance dans ce sport | Constat et prochaine étape |
| À risque | < 0,60, ou verdict passé de réaliste à risqué | Dire clairement que l'objectif est à risque |
| Compromis | verdict passé à déconseillé | Proposer un autre objectif |

Le statut le plus grave l'emporte. Moins de 3 semaines depuis la création : pas de statut « à risque » fondé sur l'adhésion. Synchronisation en échec ou plus vieille que 7 jours : ne rien conclure et demander de synchroniser.

### Contenu d'une remarque

Quatre éléments, dans cet ordre : l'objectif concerné, le constat chiffré, la conséquence, l'action proposée.

> **Trail Ethias 45 km : objectif à risque.** Tu as fait 55 km-effort sur les 105 prévus ces 3 dernières semaines. À ce rythme, ta sortie longue sera trop courte. Tu peux reprendre progressivement cette semaine ou viser le 24 km.

- Ton direct et factuel, sans reproche ni culpabilisation.
- Texte produit par des modèles de phrases ; un LLM peut reformuler, jamais changer le statut ni les chiffres.
- Ne jamais proposer de rattraper le volume manqué : on repart du niveau réel, avec les hausses plafonnées.
- Actions possibles : reprendre le plan recalculé, réduire la distance, passer l'objectif en priorité B ou C, signaler une maladie, une blessure ou une pause.
- Maladie, blessure ou pause signalée : suspendre les remarques et la trajectoire, puis recalculer à la reprise.

### Fréquence

- Une remarque par objectif et par semaine au maximum.
- Notification seulement si le statut change ; sinon, affichage sur la page de l'objectif.
- Remarques désactivables par objectif ; le statut reste visible.

## 8. Écrans

1. **Import** : bouton « Importer mes 12 dernières semaines », résultat (importées, doublons, erreurs). Les connexions restent dans l'écran existant.
2. **Mon niveau** : volume, sortie longue, tendance et confiance par sport.
3. **Objectif** : nom, sport, date, distance, D+, priorité ; verdict immédiat, facteur limitant, alternative ; statut de suivi, volume réalisé comparé au volume attendu, dernière remarque et actions.

## 9. Lots

1. Modèle, migrations, configuration des règles
2. Import de l'historique Strava, puis de Garmin, dédoublonnage
3. Bilan
4. Projection et verdict
5. Écrans
6. Suivi hebdomadaire et remarques

## 10. Tests d'acceptation

Date du jour : **2026-12-29**. Ces résultats proviennent d'une exécution de l'algorithme ci-dessus ; tolérance ± 0,01 sur le ratio.

### Trail Ethias, 2027-04-11

11 semaines de progression. 45 km / 1 300 m D+ = 58 km-effort. 24 km / 750 m D+ = 31,5 km-effort.

| Volume | Sortie longue | Plafond | Longue projetée | 45 km | 24 km |
|---|---|---|---|---|---|
| 0 | 0 | 60 | 11,0 | 0,19 déconseillé | 0,35 déconseillé |
| 20 | 10 | 60 | 22,0 | 0,38 déconseillé | 0,70 réaliste |
| 25 | 14 | 60 | 27,5 | 0,47 déconseillé | 0,87 réaliste |
| 30 | 16 | 60 | 33,0 | 0,57 risqué | 1,05 réaliste |
| 35 | 18 | 70 | 38,5 | 0,66 réaliste | 1,22 réaliste |
| 35 | 18 | 45 | 24,8 | 0,43 déconseillé | 0,79 réaliste |

La dernière ligne doit donner « disponibilités » comme facteur limitant.

### Roc d'Azur, 2027-10-08

37 semaines de progression. 100,6 km / 2 680 m D+ = 8,38 h estimées.

| Volume (h) | Sortie longue (h) | Plafond (h) | Longue projetée (h) | Verdict |
|---|---|---|---|---|
| 3 | 1,5 | 6 | 3,3 | 0,39 déconseillé |
| 3 | 1,5 | 8 | 4,4 | 0,53 risqué |
| 5 | 2,5 | 10 | 5,5 | 0,66 réaliste |

### Suivi

Trail, départ à 30 km-effort par semaine. Attendu sur les semaines 1 à 3 : 32,4 + 35,0 + 37,8 = 105,2. Cas évalués sur l'adhésion seule.

| Réalisé | Adhésion | Statut |
|---|---|---|
| 32 + 30 + 28 | 0,86 | Dans les temps |
| 28 + 25 + 22 | 0,71 | À surveiller |
| 30 + 15 + 10 | 0,52 | À risque |

- Même statut deux lundis de suite : pas de seconde notification.
- Pause maladie active : aucune remarque.
- Dernière synchronisation il y a 10 jours : demande de synchroniser, pas de statut « à risque ».
- Verdict passé à déconseillé avec une adhésion de 0,90 : statut « compromis ».

### Autres cas

- Même période importée deux fois : aucune activité ajoutée.
- Même sortie venant de Garmin et de Strava : comptée une fois.
- Historique de 4 jours : confiance basse, verdict provisoire, import proposé.
- Aucun historique : pas d'erreur ni de division par zéro.
- Activité sans FC ni puissance : comptée dans le volume.
- Objectif dans le passé : refusé.

## 11. Limites connues

- La projection suppose un seul sport à la fois. Avec deux objectifs, le verdict VTT ne tient pas encore compte des semaines consacrées au trail ; il est donc optimiste. Traité dans la brique 2, section 7.
- L'effet du cardio acquis à vélo sur la course n'est pas compté, ce qui rend le verdict trail prudent pour un cycliste.
- Les dates et D+ des deux épreuves viennent de calendriers tiers ; à confirmer auprès des organisateurs.
