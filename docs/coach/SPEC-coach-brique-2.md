# kcal — Coach, brique 2 : plan multi-objectifs

Prérequis : brique 1. Les consignes de sa section 0 s'appliquent ici. Tous les chiffres sont des valeurs de départ, stockées dans la configuration `version_regles`.

## 1. But

Construire un plan à partir d'objectifs datés de sports différents, puis l'ajuster selon ce qui est réellement fait.

**Hors périmètre** : choix de la séance selon le temps ou la météo du jour (brique 3), nutrition (brique 4).

## 2. Modèle de données

**Plan** : `id`, `user_id`, `version`, `cree_le`, `raison`, `version_regles`

**Phase** : `id`, `plan_id`, `objectif_id?`, `type` (transition, base, specifique, affutage, recuperation, entretien), `debut`, `fin`, `sport_dominant`

**SeanceType** : `id`, `sport`, `categorie`, `nom`, `duree_min`, `duree_max`, `intensite`, `zones_musculaires[]`, `interieur_possible`, `materiel[]`, `structure`

**SeancePlanifiee** : `id`, `plan_id`, `date`, `seance_type_id`, `duree_s`, `d_plus_m?`, `role` (cle, soutien, entretien), `statut` (prevue, faite, adaptee, manquee), `activite_id?`

**Disponibilite** (ajout) : `jours[]` avec durée maximale par jour

Une nouvelle version du plan ne modifie jamais les semaines passées.

## 3. Découpage en phases

Semaines du lundi au dimanche. Calcul à rebours depuis chaque objectif A :

```
total       = semaines entre le lundi du départ et le dimanche de l'épreuve
affutage    = 3
transition  = 6 si le sport change par rapport à l'objectif A précédent, sinon 0
reste       = total - affutage - transition
specifique  = min(10, arrondi(reste * 0,6))
base        = reste - specifique
```

Après un objectif A : 2 semaines de récupération, avant le départ du suivant. Sans objectif suivant : phase `entretien`.

Si `reste` < 4 : réduire la transition, puis prévenir que la préparation est écourtée. Si `reste` ≤ 0 : signaler un conflit.

### Priorités

- **A** : pilote les phases.
- **B** : 1 semaine allégée avant, 3 à 7 jours faciles après, sans changer les phases.
- **C** : remplace la séance clé de la semaine.
- Deux objectifs A dont les préparations se chevauchent : demander lequel passe en B. Ne jamais choisir à la place de l'utilisateur.

## 4. Contenu des phases

| Phase | Sport dominant | Autre sport | Séances clés par semaine | Renfo |
|---|---|---|---|---|
| Transition | 50 → 80 % du temps | 50 → 20 % | 1 | 2 |
| Base | 75 % | 25 % | 1 + sortie longue | 2 |
| Spécifique | 85 % | 15 % | 2, dont la sortie longue | 1 |
| Affûtage | 90 % | 10 % | 1 courte | 0 à 1 léger |
| Récupération | Libre, facile | Libre, facile | 0 | Mobilité |

- Environ 80 % du temps en intensité facile.
- Hausses de volume et de sortie longue : mêmes plafonds que la brique 1, **appliqués par sport**. La forme à vélo n'autorise jamais une hausse plus rapide en course.
- Semaine allégée 1 sur 4, à 70 % du volume.
- Affûtage : 75 %, 55 %, puis 35 % du volume, épreuve non comprise.
- Au moins 48 h entre deux séances dures pour les jambes, renfo compris.

### Orientation par sport

- **trail** : D+ progressif, puis descentes, marche rapide en côte, sorties sur terrain proche de l'épreuve.
- **mtb** : endurance longue, efforts soutenus en montée, technique ; le home trainer remplace l'endurance et les intervalles, pas la technique.

### D+ spécifique

En phase spécifique, le D+ hebdomadaire doit atteindre progressivement 60 % du D+ de l'épreuve. Sous 30 % pendant 2 semaines : remarque « volume correct, mais pas assez de D+ ».

## 5. Charge et fatigue

- **Charge globale** : durée (min) × RPE (1 à 10). RPE absent : estimé par la FC, sinon par le type de séance, et marqué comme estimé.
- **Charge musculaire** : valeurs séparées pour `jambes_impact`, `jambes_force` et `haut_du_corps`.
- **Hausse de charge** : charge 7 jours / moyenne hebdomadaire sur 28 jours. Au-delà de 1,3 : alléger. Au-delà de 1,5 : retirer la séance dure. C'est un signal de hausse rapide, pas une prédiction de blessure. Ignoré avec moins de 28 jours de données.

## 6. Adaptation continue

Recalcul chaque lundi et après chaque événement. Seules les semaines à venir changent.

| Événement | Adaptation |
|---|---|
| Séance facile manquée | Rien |
| Séance clé manquée | La déplacer dans la semaine si 48 h sont respectées, sinon l'abandonner |
| Semaine manquée | Reprendre à 80 % du dernier volume réel |
| 2 semaines ou plus manquées | Reprendre à 60 %, recalculer phases et verdict |
| Séance plus dure que prévu, RPE +2, 2 fois de suite | Alléger la semaine suivante de 15 % |
| Activité non prévue | Compter sa charge, ajuster les 3 jours suivants |
| Maladie ou blessure | Suspendre ; reprise à la demande, sans intensité la première semaine |
| Objectif ou disponibilités modifiés | Nouvelle version du plan |

- Jamais de rattrapage du volume manqué.
- Tout changement affiche sa raison en une phrase et peut être annulé.
- Les changements de phase ou d'objectif demandent une confirmation.

## 7. Verdict multi-objectifs

Corrige la limite de la brique 1. Pour le deuxième objectif A :

- la progression démarre après la récupération du premier ;
- le volume de départ est celui réellement entretenu dans ce sport, supposé stable avant qu'on le mesure ;
- le verdict est recalculé au début de la transition.

## 8. Remarques complémentaires

Les remarques de la brique 1 s'enrichissent de deux causes, avec les mêmes règles de fréquence :

- **D+ insuffisant**
- **Intensité déséquilibrée** : moins de 65 % du temps en facile sur 3 semaines

Le volume attendu vient désormais du plan accepté.

## 9. Écrans

1. **Calendrier** : phases, objectifs, semaines allégées.
2. **Semaine** : séances, rôle, prévu et réalisé, déplacement d'une séance.
3. **Changements** : ce qui a changé, pourquoi, annulation.

## 10. Lots

1. Modèle et bibliothèque de séances (vélo, course, renfo, mobilité)
2. Découpage en phases et priorités
3. Génération des semaines
4. Charge et fatigue
5. Adaptation
6. Verdict multi-objectifs et nouvelles remarques
7. Écrans

## 11. Tests d'acceptation

### Phases, départ le 2026-12-29

Résultats calculés avec l'algorithme de la section 3.

| Phase | Semaines | Dates |
|---|---|---|
| Base trail | 5 | 2026-12-28 → 2027-01-31 |
| Spécifique trail | 7 | 2027-02-01 → 2027-03-21 |
| Affûtage | 3 | 2027-03-22 → 2027-04-11, Trail Ethias |
| Récupération | 2 | 2027-04-12 → 2027-04-25 |
| Transition | 6 | 2027-04-26 → 2027-06-06 |
| Base VTT | 6 | 2027-06-07 → 2027-07-18 |
| Spécifique VTT | 9 | 2027-07-19 → 2027-09-19 |
| Affûtage | 3 | 2027-09-20 → 2027-10-08, Roc d'Azur |

### Verdict du Roc, avec et sans prise en compte du trail

20 semaines de progression au lieu de 37. Tolérance ± 0,01.

| Volume (h) | Longue (h) | Plafond (h) | Brique 1 | Brique 2 |
|---|---|---|---|---|
| 3 | 1,5 | 8 | 0,53 risqué | 0,53 risqué |
| 2 | 1,5 | 10 | 0,66 réaliste | 0,42 déconseillé |
| 3 | 1,5 | 10 | 0,66 réaliste | 0,62 risqué |
| 5 | 2,5 | 10 | 0,66 réaliste | 0,66 réaliste |

### Règles

- Aucune semaine générée ne dépasse les plafonds de hausse ni les disponibilités.
- Jamais deux séances dures pour les jambes à moins de 48 h.
- Une semaine manquée n'augmente aucune semaine future.
- Deux objectifs A à 3 semaines d'écart : conflit signalé.
- Un recalcul sans donnée nouvelle donne le même plan.

## 12. Limites connues

- Les taux de progression, la durée de transition et les pourcentages par phase sont des hypothèses à calibrer.
- Le plan ne remplace pas un coach ni un avis médical.
