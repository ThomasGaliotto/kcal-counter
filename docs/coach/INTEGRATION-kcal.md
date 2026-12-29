# Intégrer le coach dans kcal-counter

Analyse du dépôt au commit `694d994` (18 décembre 2026). Ce document l'emporte sur les specs en cas de contradiction. Le code a été lu, pas lancé avec de vraies données.

## 1. Ce qui existe déjà

| Besoin du coach | Dans kcal | Conséquence |
|---|---|---|
| Comptes, `user_id` partout | `auth.py`, `invites.py` | Rien à créer |
| Connexion Strava, portée `activity:read_all` | `energy.py` | L'historique peut être lu sans export |
| Connexion Garmin | `energy.py`, bibliothèque `garminconnect` | Pas de clé API à demander |
| Poids, âge, sexe | `users`, `weights` | Ne pas dupliquer dans `ProfilSportif` |
| Dépense hors sport | `metabolism.daily_base` | `life_factor` exclut déjà le sport |
| Jours mal remplis | `gaps.day_status` | Sert de « journal incomplet » |
| Eau liée au sport | `app.js`, 500 ml/h | Même valeur de départ pour le ravitaillement |
| IA locale | `_chat` dans `app.py`, Ollama | Le coach n'envoie rien à un service d'IA externe |
| Fonctions activables | `show_*` dans `db.py` et `auth.py` | Ajouter `show_coach`, désactivé par défaut |

## 2. Comment l'objectif du jour est calculé

```
mode none    : users.kcal_goal
mode strava  : base du jour entier + calories brutes des activités + balance_goal
mode garmin  : total de la montre + repos restant jusqu'à minuit + balance_goal
```

**Pas de double comptage du sport aujourd'hui.** Le risque viendrait du coach, s'il ajoutait une séance déjà importée.

En mode Strava, le repos pendant l'effort est compté deux fois (base du jour entier + calories brutes). L'écart est faible et la calibration l'absorbe en partie : ne pas y toucher dans ce projet.

## 3. À corriger avant de brancher le coach

### 3.1 L'objectif est calculé à deux endroits

- `web/app.js`, `loadDay()` : `model.projected + me.balance_goal`
- `server/stats.py`, `_day_goal()` : `burned + balance_goal`

Si le coach n'en modifie qu'un, l'écran Jour et le Récap se contrediront. Créer `server/targets.py` :

```
day_targets(user, day) -> {balance, planned_kcal, protein_g, carbs_g, fat_g, reasons[]}
```

- Route `GET /api/targets?day=`.
- `app.js` garde sa projection en direct, mais prend `balance`, `planned_kcal` et les macros du serveur : `objectif = projected + planned_kcal + balance`.
- `stats._day_goal` utilise la même fonction.
- Sans coach : `balance = balance_goal`, `planned_kcal = 0`, macros identiques à aujourd'hui.
- Enregistrer les cibles de chaque jour dans `day_targets`, pour qu'un changement de réglage ne modifie pas le jugement des jours passés. Sans ligne enregistrée : calcul actuel.

### 3.2 Les activités sont trop pauvres

`energy_cache` ne garde que nom, type, calories, distance, minutes et heure de début. Il manque le D+, la FC, la puissance et l'identifiant. Créer une table `activities` dédiée, sans modifier ce cache.

### 3.3 Aucun test

Le dépôt n'en contient pas. Ajouter `pytest` en dépendance de développement et un dossier `tests/`, avec `KCAL_DB` pointant vers une base temporaire. Écrire d'abord des tests qui figent le calcul actuel de l'objectif dans les trois modes.

## 4. Architecture

```
server/coach/
  rules.py       paramètres versionnés
  engine.py      bilan, projection, verdict, phases, séance (fonctions pures)
  importer.py    Strava et Garmin -> activities, dédoublonnage
  store.py       lecture et écriture SQLite
  routes.py      APIRouter, préfixe /api/coach
server/targets.py
web/coach.js
tests/
```

Le coach n'écrit jamais dans `kcal_goal`, `balance_goal` ni `meals`. Deux échanges seulement :

- **coach → targets** : dépense prévue, journée clé ou non, glucides visés
- **kcal → coach** : apport, poids, journal complet ou non

### Base

- Tables ajoutées dans `db.py`, en `CREATE TABLE IF NOT EXISTS`, avec `user_id … ON DELETE CASCADE`.
- `activities` : clé unique `(user_id, source, source_id)`.
- Préfixer les autres tables par `coach_`. Le mot « goal » désigne déjà l'objectif de poids : utiliser `coach_events` pour les épreuves.

### Import

- Strava : `GET /athlete/activities` paginé sur 12 semaines. **Ne pas appeler le détail de chaque activité** comme le fait `_strava_activity_kcal` : inutile pour le bilan et coûteux en quota.
- Garmin : `get_activities_by_date(debut, fin)` en un seul appel.
- Import autorisé dès qu'un service est connecté, quelle que soit la valeur de `energy_source`.
- Vérifier sur une vraie réponse les noms des champs D+, FC et puissance avant de figer le code.
- Une nouvelle application Strava est limitée à un athlète : à régler avant le partage. Relire aussi les conditions d'usage de l'API Strava.

### Calcul du lundi

Pas de planificateur dans l'app. Recalculer au premier chargement de la semaine, avec une contrainte d'unicité par objectif et par semaine. Un timer systemd, comme pour la sauvegarde, pourra venir ensuite.

L'app n'a pas de notifications push : en v1, les remarques s'affichent dans l'app seulement.

## 5. Interface

- **Jour** : carte « Séance du jour » au-dessus des repas ; ligne « dont +X kcal séance prévue » sous l'objectif.
- **Coach** : troisième onglet à côté de Jour et Récap, visible si `show_coach`. Il contient niveau, objectifs, plan et remarques.
- **Fonctionnalités** : interrupteur « 🏃 Coach », comme les autres.
- Nouveau fichier `web/coach.js` : `app.js` dépasse déjà 2 800 lignes.
- `web/sw.js` : ajouter `/coach.js` à `SHELL_FILES`, `/api/targets` et la lecture du coach à `CACHED_API`, et incrémenter la version `SHELL`.

## 6. Nutrition

- **Déficit** : `goals.py` autorise jusqu'à 1 000 kcal par jour. Avec le coach, `targets.py` limite à 500 kcal ou 15 %, et à 0 la veille et le jour d'une séance clé. `balance_goal` reste inchangé en base. Exemple calculé avec `compute_plan` : passer de 80 à 72 kg d'ici au 11 avril donne −600 kcal par jour, donc la limite s'appliquerait et la date d'atteinte reculerait.
- **Glucides** : aujourd'hui, c'est ce qui reste après protéines et 30 % de lipides. Si ce reste est sous la cible de la séance, réduire les lipides, sans descendre sous 20 % des calories. Un objectif saisi à la main reste prioritaire ; signaler alors l'écart.
- **Protéines** : garder 1,6 à 2,0 g/kg, déjà dans la plage de la spec.

## 7. Ordre de livraison

1. Tests du calcul actuel, puis `server/targets.py` sans aucun changement visible
2. `show_coach`, table `activities`, import Strava
3. Bilan, projection, verdict, onglet Coach
4. Suivi hebdomadaire et remarques
5. Brique 2, puis 3, puis 4

Contrôle à chaque lot : avec le coach désactivé, tous les objectifs affichés sont identiques à avant.

## 8. Demande à donner à Claude Code

> Lis docs/coach/INTEGRATION-kcal.md puis les quatre specs. Fais uniquement l'étape 1 de l'ordre de livraison : tests qui figent le calcul actuel de l'objectif dans les trois modes, puis server/targets.py utilisé par app.js et stats.py. Aucun changement visible pour l'utilisateur. Montre-moi le plan avant de coder.
