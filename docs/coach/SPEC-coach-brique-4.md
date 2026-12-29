# kcal — Coach, brique 4 : nutrition liée à l'entraînement

Prérequis : briques 1 à 3. Les consignes de la section 0 de la brique 1 s'appliquent. `INTEGRATION-kcal.md` décrit le calcul actuel : cette brique l'ajuste, elle ne le remplace pas.

## 1. But

- Adapter calories et glucides à la séance prévue, puis à la séance faite.
- Alléger l'entraînement ou alerter quand l'apport est trop bas.
- Préparer le ravitaillement des sorties longues et des épreuves.

**Hors périmètre** : diagnostic, régime thérapeutique, conseils de compléments.

## 2. Dépense de la séance

| Cas | Dépense brute |
|---|---|
| Vélo avec puissance | `puissance_moy × durée_s / 1000` kJ, comptés 1 pour 1 en kcal |
| Course | `km-effort × poids` kcal |
| Vélo sans puissance | Valeur de la montre, sinon estimation par type de séance |
| Renfo, mobilité | Estimation par type de séance |

### Séance prévue, pas encore faite

| Mode de kcal | À ajouter à la dépense projetée |
|---|---|
| `strava` | Dépense **brute** : kcal ajoute déjà les activités en brut, il n'y aura pas de saut au moment du remplacement |
| `garmin` | Dépense **nette** = brute − `poids × heures` : la projection contient déjà le métabolisme de repos |
| `none` | Dépense nette, si l'utilisateur confirme que son objectif fixe n'inclut pas le sport |

### Éviter le double comptage

- Dès que l'activité réelle est associée à la séance prévue, l'ajout tombe à 0 : elle arrive par Strava ou Garmin.
- `life_factor` exclut déjà le sport : ne pas le modifier.
- En mode Garmin, ne jamais ajouter une activité au total de la montre.
- Toujours afficher la dépense comme une estimation.

## 3. Glucides

Repères de la position commune ACSM / Academy of Nutrition and Dietetics / Dietitians of Canada (2016), à revérifier avant le codage.

| Journée | Glucides |
|---|---|
| Repos ou facile | 3 à 5 g/kg |
| Environ 1 h modérée | 5 à 7 g/kg |
| 1 à 3 h soutenues | 6 à 10 g/kg |

| Durée de l'effort | Pendant |
|---|---|
| < 45 min | Rien de nécessaire |
| 45 à 75 min intenses | Petites quantités |
| 1 h à 2 h 30 | 30 à 60 g/h |
| > 2 h 30 | Jusqu'à 90 g/h, glucose et fructose, après entraînement digestif |

- Partir du bas de chaque plage ; monter selon la charge et la tolérance.
- Protéines : 1,2 à 2,0 g/kg par jour.
- Veille d'une sortie longue ou d'une séance clé : viser la plage du lendemain.

## 4. Ajustement de la journée

1. **Matin** : dépense projetée + séance prévue + bilan visé.
2. **Après la séance** : le réel, fourni par Strava ou Garmin, remplace le prévu.
3. **Séance annulée** : retirer la part prévue des repas restants, sans demander de compenser ce qui est déjà mangé.

Changement de moins de 100 kcal : ne rien afficher.

## 5. Garde-fous

- Coach actif : déficit limité au plus petit de 500 kcal et 15 % de la dépense du jour. `goals.py` autorise aujourd'hui jusqu'à 1 000 kcal ; la limite du coach s'applique par-dessus, avec la raison affichée et une date d'atteinte recalculée.
- Coach inactif : comportement actuel inchangé.
- Aucun déficit la veille et le jour d'une séance clé ou longue, pendant l'affûtage, la semaine de l'épreuve et la récupération.
- Objectif jamais inférieur au métabolisme de repos estimé.
- Déficit supérieur au maximum pendant 3 jours, avec au moins 5 jours sur 7 enregistrés : alléger la prochaine séance dure et l'expliquer.
- Journal incomplet, selon `gaps.day_status` : ne rien conclure. Un jour sans saisie n'est pas un jour sans manger.
- Moins de 18 ans d'après `birth_year`, grossesse, ou trouble alimentaire signalé : pas de déficit ni d'objectif calorique.
- Pas de message culpabilisant, pas de séance proposée pour « brûler » un repas, pas de récompense pour un apport très bas.
- Apport très bas répété ou perte de poids rapide : retirer les cibles chiffrées et suggérer d'en parler à un professionnel de santé.
- Diabète ou traitement influençant la glycémie : ne pas donner de consigne de glucides, orienter vers le médecin.

## 6. Ravitaillement

À partir de la durée estimée de l'épreuve :

- glucides par heure et total ;
- eau : partir des 500 ml/h déjà utilisés par kcal, ajuster entre 400 et 800 ml/h selon la chaleur et la soif. Ne pas pousser à boire au-delà de la soif : trop boire est dangereux ;
- répartition par tranche de 30 min et par ravitaillement connu ;
- test du plan sur au moins 3 sorties longues. Le jour J, rien de nouveau.

## 7. Messages

> **Demain : 2 h de vélo.** Vise 420 g de glucides sur la journée, puis 30 à 60 g par heure pendant la sortie.

> **Séance allégée.** Tu manges nettement moins que ta dépense depuis 3 jours. Je remplace les intervalles par du facile.

Un LLM peut reformuler ou proposer des repas. Les chiffres viennent du moteur et sont vérifiés après génération.

## 8. Modèle de données

**ObjectifNutrition** : `user_id`, `date`, `kcal_base`, `kcal_seance`, `kcal_total`, `glucides_g`, `proteines_g`, `etat` (prevu, reel), `version_regles`

**PlanRavito** : `objectif_id`, `duree_estimee_s`, `glucides_par_h`, `eau_ml_par_h`, `etapes[]`, `tests[]`

**ProfilNutrition** : `user_id`, `perte_de_poids`, `restrictions[]`, `exclusions_sante`

Données de santé au sens du RGPD : consentement explicite, export et suppression avant toute ouverture à d'autres utilisateurs.

## 9. Lots

1. Dépense et suppression du double comptage
2. Objectif du jour, prévu puis réel
3. Garde-fous, avant toute fonction de déficit
4. Glucides et messages
5. Lien nutrition → séance
6. Plan de ravitaillement

## 10. Tests d'acceptation

Personne fictive de **70 kg**.

| Cas | Attendu |
|---|---|
| Vélo 2 h à 180 W | 1 296 kcal ajoutées en mode Strava, 1 156 en mode Garmin |
| Trail de 15 km-effort en 1 h 45 | 1 050 kcal en mode Strava, environ 928 en mode Garmin |
| Glucides, repos | 210 à 350 g |
| Glucides, 1 h modérée | 350 à 490 g |
| Glucides, 1 à 3 h soutenues | 420 à 700 g |

- Séance prévue puis importée : comptée une fois.
- `/api/week` et l'écran Jour donnent le même objectif pour un même jour.
- Déficit demandé la veille d'une sortie longue : 0.
- Trois jours sans saisie : aucune alerte.
- Séance annulée le soir : aucun total négatif, aucun message de compensation.
- Utilisateur de 17 ans : aucun déficit proposé.

## 11. Limites connues

- Les dépenses sont des estimations, surtout sans capteur de puissance.
- Avant un partage public, faire relire les garde-fous par un diététicien du sport.
