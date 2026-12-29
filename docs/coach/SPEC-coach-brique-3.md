# kcal — Coach, brique 3 : séance du jour

Prérequis : briques 1 et 2. Sans plan actif, la brique fonctionne en mode simplifié (section 7). Les consignes de la section 0 de la brique 1 s'appliquent.

## 1. But

Répondre à « j'ai 1 h, je fais quoi ? » ou « il fait mauvais » par une séance principale et une alternative, cohérentes avec l'objectif en cours.

## 2. Entrées

| Donnée | Origine |
|---|---|
| Temps disponible | Saisi, ou disponibilité du jour |
| Forme de 1 à 5 | Saisie en un geste |
| Douleur ou maladie | Saisie, avec zone |
| Lieu et matériel | Profil, modifiable pour la journée |
| Séance prévue, phase | Brique 2 |
| Charge récente, dernière séance dure | Brique 2 |
| Sommeil | Garmin si disponible, jamais obligatoire |
| Météo | Service météo |

Le temps disponible est le seul champ obligatoire. Forme non saisie : 3.

Une phrase libre (« 45 min, jambes lourdes, il pleut ») peut être convertie en ces champs par le modèle Ollama local, via `_chat` et un schéma JSON. Les champs extraits sont affichés et modifiables avant le calcul.

## 3. Décision

Code déterministe. Les étapes s'appliquent dans l'ordre.

### Étape 1 — Arrêt

- Fièvre ou maladie : repos.
- Douleur : aucune séance sollicitant la zone ; mobilité douce ou repos. Douleur forte ou qui dure : conseiller un professionnel de santé.
- Douleur thoracique, malaise ou essoufflement anormal : ne proposer aucune séance et orienter vers une aide médicale urgente.

### Étape 2 — Intensité autorisée

| Niveau | Condition (une seule suffit) | Autorisé |
|---|---|---|
| Rouge | Forme 1 ou 2 ; sommeil < 5 h ; hausse de charge > 1,5 | Récupération, mobilité, repos |
| Orange | Forme 3 avec jambes dures il y a moins de 48 h ; sommeil de 5 à 6 h ; hausse de charge > 1,3 | Facile, renfo du haut du corps, mobilité |
| Vert | Sinon | Tout ce que la phase permet |

Le niveau le plus restrictif l'emporte. Moins de 48 h après des jambes dures interdit toujours une nouvelle séance dure des jambes, même au vert.

### Étape 3 — Conditions extérieures

| Condition | Effet |
|---|---|
| Orage, alerte météo officielle, verglas | Extérieur interdit |
| Rafales > 60 km/h | Vélo extérieur et forêt interdits |
| Température ressentie < -10 °C ou > 35 °C | Intérieur |
| Pluie > 2 mm/h | Intérieur préféré, extérieur possible |
| Nuit | Extérieur seulement avec éclairage au profil |

Météo indisponible : le dire et proposer une version intérieure et une version extérieure.

### Étape 4 — Choix

1. La séance prévue aujourd'hui, si elle respecte les étapes 1 à 3 et le temps disponible.
2. Sinon, sa version raccourcie ou en intérieur.
3. Sinon, une autre séance prévue cette semaine et compatible.
4. Sinon, une séance de soutien : facile, renfo ou mobilité, selon ce qui manque dans la semaine.

**Alternative** : toujours d'une autre catégorie que la principale.

### Durées

| Temps | Séances possibles |
|---|---|
| < 20 min | Mobilité, gainage |
| 20 à 40 min | Renfo, course facile, home trainer court |
| 40 à 75 min | Intervalles, côtes, endurance |
| 75 min à 2 h | Endurance avec D+ ou blocs |
| > 2 h | Sortie longue, dans la limite de la progression |

Échauffement et retour au calme sont compris dans le temps annoncé. Avoir plus de temps n'autorise jamais à dépasser les plafonds du plan.

## 4. Réponse

> **Côtes en trail, 1 h.** 15 min facile, 8 × 1 min en côte avec descente souple, puis retour au calme.
> Pourquoi : tu es en phase spécifique et tes jambes ont eu 3 jours de repos.
> **Sinon :** renfo jambes et gainage, 40 min.

- Le moteur fournit séance, durée et raisons. Le LLM peut formuler, pas changer la séance, l'intensité ni la durée.
- Vérifier après génération que les chiffres sont inchangés, sinon utiliser le modèle de phrase.
- Boutons : je la fais, l'alternative, autre chose, repos.

## 5. Après la séance

- Associer l'activité importée à la recommandation : même jour et même famille de sport.
- Demander le RPE et une éventuelle douleur en deux gestes.
- Transmettre à la brique 2 pour l'adaptation.

**Recommandation** : `id`, `user_id`, `creee_le`, `entrees`, `niveau`, `principale`, `alternative`, `raisons[]`, `choix?`, `activite_id?`, `rpe?`, `version_regles`

Ce journal sert à calibrer les règles : part de séances suivies, écart entre RPE prévu et réel.

## 6. Météo

- Derrière une interface, avec cache d'une heure. Choisir le fournisseur après vérification de ses conditions d'usage, y compris pour une app partagée.
- Position approximative seulement, jamais envoyée au LLM ni conservée dans le journal.

## 7. Mode simplifié, sans plan

Alterner endurance facile, séance dure (une par semaine au maximum), renfo et mobilité selon les 7 derniers jours et le sport principal.

## 8. Écrans

1. **Aujourd'hui** : temps, forme, réponse. Trois gestes au maximum.
2. **Détail** : étapes, zones, matériel.
3. **Retour** : RPE, douleur.

## 9. Lots

1. Moteur de décision et tests
2. Écran Aujourd'hui, saisie manuelle
3. Météo
4. Retour après séance et journal
5. Saisie en langage libre

## 10. Tests d'acceptation

| Situation | Résultat attendu |
|---|---|
| 1 h, forme 4, spécifique trail, dernières jambes dures il y a 3 jours, sec | Côtes à pied ; alternative renfo |
| 1 h, forme 4, spécifique VTT, forte pluie, home trainer | Intervalles sur home trainer ; alternative renfo |
| 1 h, forme 4, descente dure hier | Pas de jambes dures ; vélo souple ou haut du corps |
| 1 h, forme 2 | Récupération ou mobilité |
| 15 min, forme 5 | Mobilité ou gainage |
| 3 h, forme 5, sortie longue plafonnée à 2 h | 2 h au maximum, raison affichée |
| Orage, sans home trainer | Renfo ou mobilité |
| Fièvre | Repos, aucune alternative sportive |
| Douleur au genou | Aucune séance de jambes |
| Météo indisponible | Une version intérieure et une extérieure |
| Mêmes entrées deux fois | Même séance |

Ces attendus découlent des règles écrites ; ils n'ont pas encore été exécutés.
