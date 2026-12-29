# kcal-counter

Snap a photo of your meal: a local AI (Ollama) recognises the foods and estimates grams and calories.
You fix anything that's off, save it, and the app keeps your daily total.

It tracks hydration too: plain water and every non-alcoholic drink (coffee, tea, milk, juice, soda…) fill the blue gauge.
Soups and broths count for 90 % of their volume (a 300 ml bowl = 270 ml). Alcohol and water contained in solid food
(fruit, vegetables) don't count: the ~2 L/day guideline is for drinks, food already provides about 20 % of daily water.
Alcohol makes you lose water (about 10 ml of extra urine per gram of alcohol), so it raises the day's
water target instead ("dont +260 ml alcool"), like sport does.

The small **i** buttons on the cards explain how each number is computed.

- `server/app.py`: FastAPI API (photo and text analysis via Ollama, meals, water)
- `server/auth.py`: accounts (e-mail + password), cookie sessions
- `server/invites.py`: single-use invitation links, created by the admin
- `server/goals.py`: weight goal, weigh-ins, protein target
- `server/barcode.py`: packaged products by barcode (Open Food Facts)
- `server/stats.py`: weekly summary, month calendar and logging streaks
- `server/gaps.py`: meal slots, forgotten meals and incomplete days
- `server/quality.py`: food quality (Nutri-Score, NOVA group, additives)
- `server/coach/`: training coach (activity import from Strava; see "Coach" below)
- `server/targets.py`: the day's targets (calorie goal, balance, macros), shared by the Jour screen and the Récap
- `server/portions.py`: learned portions (the grams you usually save for a food)
- `server/energy.py`: energy expenditure from Strava or Garmin
- `server/limits.py`: rate limits (login attempts, AI analyses)
- `server/db.py`: SQLite database `data/kcal.db` and migrations
- `server/backup.py`: nightly database backup
- `web/`: the web app (PWA) for the iPhone; `web/sw.js` is the service worker (offline use);
  `web/vendor/` holds the ZXing barcode reader (Apache-2.0)

> The app's interface is in French.

## First-run setup

Right after sign-up, a few full-screen steps guide the new user: profile (sex, birth year, height, weight),
body shape (silhouette or measured body fat %), daily activity, Strava/Garmin, goal and tracked features
(protein, carbs and fat, water, weight),
then a summary of the daily calories, protein and water. Every step can be skipped ("Plus tard"), and
account menu → **🦊 Reprendre la configuration** opens it again. Accounts created before this feature skip it.

## Adding meals

- **Photo**: take or pick a picture; the model lists each food with grams, kcal/100 g and protein/100 g.
- **Text**: "✍️ Ajouter un repas en texte" under the meal list, e.g. *"an apple, 2 hard-boiled eggs and a large glass of water"*.
  **🎤 Dicter** fills it by voice (Web Speech API); on the iPhone the keyboard's 🎤 key works too.
- **Barcode**: the button left of the camera scans a packaged product (EAN/UPC) with the camera, or takes the digits typed in.
  Values per 100 g come from [Open Food Facts](https://world.openfoodfacts.org) (only the barcode is sent; answers are
  cached 30 days). The portion is one serving, the whole pack for single units (can, yogurt…), otherwise 100 g or a glass.
  The camera needs HTTPS (or `localhost`).
- **Review before saving**: every ingredient can be edited. Renaming an ingredient or adding a new one
  re-estimates its values automatically.
- **Correct the whole dish** with a comment, e.g. *"no rice, it was fries"*: the model recalculates every item.
- Saved meals can be edited (✏️) or deleted (🗑) later.
- **Learned portions**: every saved meal records the grams of each food. When a photo or a text proposes a food you've
  saved at least twice, its portion becomes the median of your last 5 if it differs from the model's guess by more than
  15 %. The review shows "↺ Ta portion habituelle"; tapping it goes back to the model's value. A quantity typed in the
  text ("300 g de riz", "deux œufs") is always kept. Names are matched loosely (no accents, brand or words like "cuit").

### Offline

The app opens without a connection, with the last data seen (service worker, network first). A meal saved offline is
kept on the phone (IndexedDB), shown as "⏳ en attente d'envoi" and counted in the day, then sent automatically when the
connection is back (or when the app comes to the foreground). A photo or a text can't be analyzed offline: it's kept with
its time, and a "⏳ à analyser" banner opens its analysis once online. Editing a saved meal needs the connection.

## Tracked features

Account menu → **Fonctionnalités** (also asked during the first-run setup) turns on or off: 💪 protein, 🍞 carbs and fat,
💧 water and 🎯 weight goal and weigh-ins. With water off, drinks are still recorded with the meals, just not shown.

## Carbs and fat

Account menu → **Fonctionnalités → 🍞 Glucides et lipides** shows two more cards and the carbs / fat fields in the review.
By default fat is 30 % of the day's calorie goal (9 kcal/g) and carbs are the rest once protein and fat are counted
(4 kcal/g), so both follow the day's goal. Tap a card to set a fixed target in grams instead.

### Meal moment and forgotten meals

- **Moment**: the review screen has *Petit-déj · Déjeuner · Goûter · Dîner* chips and a time field. A new meal of today
  is saved at the current time unless changed; on a past day it defaults to noon. Editing a meal can move it too.
- **Forgotten meals**: a meal slot is *usual* when you logged something in it on at least half of your logged days over
  the last 4 weeks (from 7 logged days on). When a usual slot is empty on a day (today: once the slot is over), the Jour
  tab shows "🍽️ Pas de déjeuner noté" with **≈ Habituel** (your typical meal of that slot, the one closest to its
  median calories, opened in the review to adjust), **✍️ Décrire** (text, saved in that slot) or **Sauté** (you skipped
  it). On today, a line also points to yesterday's gaps.
- **Incomplete days**: a logged day with an unresolved gap is left out of the weekly averages, the on-target count and
  the calibration (a forgotten meal would make the body look like it burns less). The week chart shows it in grey, the
  calendar with a dashed outline. It still counts for the streak.

## Food quality (Nutri-Score, NOVA, additives)

Each food gets Yuka-style badges in the review screen, and each meal and day a summary line:

- **Nutri-Score A–E**, 2023 algorithm (general foods, fats/oils/nuts, beverages; cheese and red meat have their own
  protein rules; plain water is A, alcoholic drinks get none). Scanned products keep Open Food Facts' official grade, or
  it's computed from the label's values when it has none. For photos and text the AI estimates sugars, saturated fat,
  salt, fibre and the share of fruit/vegetables/legumes, and the grade is computed from them: it is shown with a
  **~** and "estimé par l'IA". Values changed by hand are taken into account when the meal is saved.
- **NOVA group 1–4** (raw → ultra-processed): from Open Food Facts for scanned products, estimated by the AI otherwise.
- **Additives**: scanned products only (a photo can't show them). A short curated list flags those *à éviter* (nitrites,
  E171, azo colours, BHA/BHT, aspartame, acesulfame K, sucralose, ammonia caramels) and *à limiter* (phosphates,
  carrageenan, polysorbates, carboxymethylcellulose, sulfites, benzoate, glutamate…); others show as no known concern.
- A meal's or day's grade is the **kcal-weighted average** of its foods' grades, with the share of its kcal that is
  ultra-processed (NOVA 4). Récap shows the week's average grade, the share of kcal from A/B foods and from NOVA 4.
  Meals saved before this feature have no grade and are left out.

## Accounts and invitations

Each person creates their own account in the app (first name, e-mail, password of at least 8 characters).
Everyone has their own log and goals, stored on the server.

- The **first account created** is the administrator. It doesn't need an invitation, and it takes over
  any meals saved before accounts existed.
- Everyone else needs an **invitation**: account menu → **✉️ Inviter quelqu'un** → create a link for a person
  and share it. Each link works **once** and **expires after 7 days**. Opening it shows the sign-up form
  with the code already filled in. The admin can see which links were used and revoke pending ones.
- Optional: `KCAL_INVITE_CODE` sets a shared, reusable code accepted in addition to invitations;
  `KCAL_OPEN_SIGNUP=1` turns invitations off entirely (anyone can sign up).
- Passwords are stored hashed (scrypt). A session lasts 180 days.

### Protection

- 10 login or sign-up attempts per IP address every 15 minutes.
- 60 AI analyses per account per hour (photo, text, correction, ingredient), to keep the GPU available.
- Uploaded photos are limited to 20 MB.

## Weekly summary, calendar and streaks

The app has two tabs at the bottom: **Jour** (the day's cards, the text entry above the meals, the camera buttons) and
**Récap** (weight goal, weight curve and weigh-ins, then the summary). The **📊 Bilan** section of Récap has two tabs. **Semaine** shows the last 7 days: calories eaten per day
against that day's goal, average intake (and versus the week before), days logged, days on target, average protein
and water (and carbs / fat when shown), and the weight change. Arrows move week by week.
**Mois** is a calendar: each day is green when on target, orange when off, grey when logged but not judged; tapping a
day opens it. With Strava/Garmin the month view only uses expenditure already fetched (it doesn't call the service for
each day), so days never opened stay grey.

- A day is **on target** when under its goal (+5 %) for weight loss, above it (−5 %) for muscle gain, within ±10 % for
  maintenance. Today isn't judged until it's over.
- **Streak** 🔥: consecutive days with at least one meal logged (water alone doesn't count). Today not logged yet doesn't
  break it. Milestones (3, 7, 14, 30, 60, 100, 200, 365 days) are celebrated once when saving a meal.

## Goal (weight loss, maintenance, muscle gain)

Account → **🎯 Mon objectif** (or the "Définir un objectif" card). Pick the type, the target weight and a deadline;
the app derives the daily calorie balance and protein target, and updates them on every weigh-in ("⚖️ Se peser").

| Goal | Target balance per day | Protein |
|---|---|---|
| Weight loss | (current − target weight) × 7,700 kcal ÷ days left, capped at 1 % of body weight/week and −1,000 kcal | 2.0 g/kg |
| Maintenance | 0 | 1.6 g/kg |
| Muscle gain | same formula, capped at +500 kcal (+300 without a target weight) | 1.8 g/kg |

If the deadline is too short, the pace is capped and the app shows a realistic date.
Without an expenditure source (Strava/Garmin), the kcal goal = basal metabolic rate × daily activity + target balance
(sex, birth year and height are needed in the profile).

**Protein**: tap the protein card to override the target, either in **grams per day** or in **g/kg**
(recomputed from each new weigh-in). "Auto" goes back to the goal's value.

The **⚖️ Poids** section of the Récap tab shows the weight curve over 1 month, 3 months or everything,
with the goal's trajectory, and lists weigh-ins (which can be deleted).
The line is a **smoothed trend** (exponential moving average, 10 % per day, adjusted for the days between weigh-ins):
each weigh-in is a light dot, since the scale moves by ±1 kg from day to day (water, salt, digestion). "Tendance",
"Variation" and the comparison with the goal's pace use the trend; "Rythme" is the least-squares slope of the last
4 weeks of weigh-ins (as for the calibration).

## Energy expenditure (Strava or Garmin)

In the app: account button (top right) → **Dépense énergétique**. Three modes:

| Mode | Daily expenditure | Goal |
|---|---|---|
| None | — | fixed kcal goal |
| **Strava** | basal metabolic rate (Mifflin-St Jeor, from sex, age, height, weight) × daily activity + calories from Strava activities | expenditure + target balance |
| **Garmin** | the day's total measured by the watch (resting + active), growing through the day | expenditure + target balance |

The **target balance** is for example −500 kcal/day to lose about 0.5 kg per week.

### How the expenditure outside sport is computed

Settings → **Ton profil** (shown in "None" and Strava modes; Garmin measures it):

- **Basal metabolic rate**: with a body fat % it uses **Katch-McArdle** (370 + 21.6 × lean mass), which accounts
  for muscle. The body fat % is the measured one if given (smart scale…), otherwise a visual estimate from the
  chosen **silhouette** (very lean … heavy, e.g. ~10 % to ~33 % for men). Without either, **Mifflin-St Jeor**.
- **Daily activity** (outside sport): sedentary ×1.2 (office), a bit active ×1.375 (standing), active ×1.55
  (on the move), very active ×1.725 (physical job).
- **Calibration from weigh-ins** (on by default): over the last 4 weeks, average intake and the weight trend
  give the real expenditure (1 kg ≈ 7,700 kcal). Compared with the formula it yields a personal factor, capped at
  ±20 %, so the goals adapt to people who lose weight more easily or with more difficulty. It needs at least
  14 logged days (≥ 800 kcal) and 3 weigh-ins spread over 2 weeks. It also absorbs systematic errors in the
  photo estimates.

Activity cards link to the activity on Strava or Garmin Connect.

### Connections

At the top of the **Dépense énergétique** screen, the **Connexions** section shows Strava and Garmin with their status
(✓ Connecté / Non connecté). Tapping a service that isn't connected explains what to do.

**Strava**
- The very first time, the administrator (first account) registers the application with Strava:
  the app shows the steps (create the application at strava.com/settings/api with website `http://localhost`
  and the callback domain shown), then fields to paste the *Client ID* and *Client Secret*.
  They are saved in `.env` (not versioned, readable only by you).
- Then each person taps Strava → "Continuer vers Strava" and authorises Kcal.
- Strava accepts a single callback domain. The app remembers the address used for the first successful
  connection (`STRAVA_CALLBACK_HOST`) and, if you connect from another address, explains where to go instead
  of showing Strava's error page.
- A new Strava application is limited to one athlete until Strava reviews it.

**Garmin**
- Tap Garmin → Garmin e-mail and password (then the verification code if Garmin sends one).
- **The password is never stored**: only the access tokens are kept in `data/garmin/`
  (readable only by you). "Déconnecter Garmin" deletes them.
- It travels over the network: over plain HTTP on Wi-Fi it isn't encrypted. Do it from the PC (`localhost`) or over HTTPS.
- Command-line alternative: `.venv/bin/python -m server.garmin_login your-kcal-email@example.com`

Garmin has no API open to individuals: the app uses the open-source `garminconnect` library.

Strava/Garmin data is cached for 10 minutes for the current day, and permanently for past days.

## Tests

```bash
uv pip install --python .venv/bin/python pytest
.venv/bin/python -m pytest
```

Each test uses an empty temporary database; Strava and Garmin answers are put in the cache, so nothing is fetched.
`tests/test_targets.py` freezes the daily goal and macros in the three expenditure modes (fixed goal, Strava, Garmin).

## Coach (in progress)

`docs/coach/` holds the specs of a training coach and how it plugs into Kcal (`INTEGRATION-kcal.md`).

- Step 1: the daily goal is computed in one place, `server/targets.py` (`GET /api/targets`), used by the Jour screen
  and the Récap.
- Step 2: account menu → **Fonctionnalités → 🏃 Coach** (off by default) shows a third tab, **Coach**.
  **Importer mes 12 dernières semaines** reads the Strava summaries of the last 12 full weeks plus the current one
  (one call per 200 activities, no per-activity detail) into the `activities` table, whatever the expenditure source.
  Sports are grouped as `trail` (running, trail, treadmill), `mtb` (MTB, road, gravel, home trainer) and `autre`
  (e-bikes included). Heart rate is kept when recorded, power only when measured. Re-importing updates and never
  duplicates; the same session from two sources (start < 5 min and duration < 10 % apart) counts once, keeping the
  richest copy (power > heart rate > duration). `server/coach/`: `importer.py` (conversion, duplicates),
  `store.py` (SQLite), `routes.py` (`POST /api/coach/import`, `GET /api/coach/activities`).
- Step 3: the Coach tab shows **Mon niveau** per sport over the last 12 full weeks (weekly volume of the last 4
  weeks, longest outing of the last 8, trend, confidence), the **disponibilités** (hours a week per sport) and the
  **Objectifs**: a race (name, sport, date, distance, D+, priority A/B/C) gets a verdict *réaliste* (ratio ≥ 0.65),
  *risqué* (≥ 0.50) or *déconseillé*. The projection grows the weekly volume by 8 % and the long outing by 10 % a week
  (long outing ≤ 55 % of the week, every 4th week lighter, 3 weeks of taper), capped by the available hours (trail: hours
  × the km-effort per hour measured on the history, 7.5 by default); ratio = projected long outing / race demand
  (trail: km + D+/100; mtb: km/20 + D+/800 hours). The limiting factor is the one that, made 25 % better, improves the
  ratio the most. A discouraged race shows a realistic distance and the first date it would become realistic. Low
  confidence makes the verdict provisional. Parameters: `server/coach/rules.py` (versioned); computation:
  `server/coach/engine.py` (pure functions); level and verdicts are kept as history (`coach_bilans`, `coach_verdicts`).
- Step 4: weekly follow-up. Each race gets an expected trajectory (`coach_trajectories`, versioned), starting the
  Monday after it is created: the same weekly growth as the projection, 70 % of the volume on lighter weeks. Adherence
  = volume done / expected over the last 3 full weeks: ≥ 0.80 *dans les temps*, ≥ 0.60 *à surveiller*, below *à
  risque*. A week without session is at least *à surveiller*; under 3 weeks of follow-up, adherence alone never says
  *à risque*; a realistic race turned risky is *à risque*, one turned discouraged is *compromis*. Imports older than
  7 days (or a failed last import) give *à synchroniser* and no conclusion. One remark per race and week
  (`coach_remarks`): race, figures, consequence, next step, never "catch up". A red dot on the Coach tab when a
  status changed (not again if it stays the same). Actions: resume a recomputed plan (from the real level), reduce
  the race, priority B/C, pause. **Suspendre le suivi** (illness, injury, other; `coach_pauses`) stops remarks;
  resuming replans every race from the real level. Remarks can be turned off per race; the status stays visible.
  API: `GET /api/coach/notifications`, `POST /api/coach/remarks/seen`, `PATCH /api/coach/events/{id}`,
  `POST /api/coach/events/{id}/action`, `POST /api/coach/pause`, `POST /api/coach/pause/end`.
- Step 5 (brique 2, multi-race plan), section **🗓️ Plan** of the Coach tab:
  - **Library** (`server/coach/library.py`, versioned): running, cycling, strength and mobility sessions with duration
    range, intensity, muscle zones, indoor or not (the home trainer never replaces MTB technique), expected RPE.
  - **Phases** (`server/coach/plan.py`), backwards from each A race: taper 3 weeks, transition 6 weeks when the sport
    changes, specific = min(10, 60 % of the rest), base = the rest, 2 recovery weeks after the race, then maintenance.
    A short gap shortens the transition, then says the preparation is short; two A races too close: a conflict, and
    the user picks which one becomes B. B: lighter week before, 3 to 7 easy days after; C: replaces the key session.
  - **Weeks**: time per sport by phase (transition 50 → 80 %, base 75 %, specific 85 %, taper 90 %), +8 % a week
    and +10 % for the long outing *per sport* (≤ 55 % of the week), every 4th week at 70 %, taper 75/55/35 %, about
    80 % of the time easy, 48 h between sessions hard for the legs (strength included), trail D+ up to 60 % of the
    race's in the specific phase. Sessions are placed within the **time per weekday** (availability dialog; default
    1 h 15 on weekdays, 4 h on weekends) and the weekly hours per sport.
  - **Load** (`server/coach/load.py`): minutes × RPE (entered on an activity, else from the heart rate with 220 − age,
    else from the session type, marked as estimated), per muscle zone too; 7-day load / weekly mean of 28 days:
    above 1.3 the week is lightened, above 1.5 no hard session for 3 days; ignored under 28 days of data.
  - **Adaptation** (`server/coach/adapt.py`, `planner.py`): activities are matched to the planned sessions (done,
    missed). A missed key session moves within the week when 48 h allow it, else it is given up; a missed week restarts
    at 80 % of the last real volume (60 % after 2 weeks or more), never above what was planned; two sessions felt
    2 RPE points harder than planned: next week −15 %; an unplanned activity lightens the 3 following days; back from
    a pause, no intensity for 7 days. Recalculated on the first visit of each week and after each change; days
    before today never change, and a recalculation without new data makes no new version.
  - **Versions** (`coach_plans`, `coach_phases`, `coach_planned`): each change shows its reason and can be undone; a
    change of phases (race added, changed, removed) waits for **Appliquer** / **Garder l'ancien**.
  - **Two goals in one season** (deviation from the spec, on purpose: running and cycling build the same aerobic
    engine). When the next A race is in the other sport, that sport keeps more time during the current block (base
    35 %, specific 20 %), and outside the taper it never drops below one easy session a week. When the bike leads,
    its volume may take the time the running gives up (+25 % a week at most, the total still +8 %), never the reverse.
  - **Verdict with several A races**: the second one is judged on the plan itself, from the longest session the plan
    gives it before its taper (no volume frozen until its preparation starts). Each race card shows the
    **🧭 Direction** taken: which sport to lengthen, which to keep, and, when the days available shorten the
    sessions, the long outing the race needs. The follow-up's reference level moves with the verdict's method, so a
    change of method is never read as "objectif compromis". Follow-up remarks now use the plan's expected volume and
    add two causes: not enough D+ in the specific phase (under 30 % of the race's, 2 weeks), not enough easy time
    (under 65 % over 3 weeks, from entered or heart-rate RPE).
  - Screens: calendar of the phases (pale = lighter week, 🏁 = race), the week (planned and done, tap a session to
    move it or enter its RPE), the changes. API: `GET /api/coach/plan?week=`, `POST /api/coach/plan/sessions/{id}/move`,
    `POST /api/coach/plan/undo|confirm|reject`, `PUT /api/coach/days`, `PATCH /api/coach/activities/{id}` (RPE),
    `GET /api/coach/library`.
- Step 6 (brique 3, session of the day), card **🏃 Séance du jour** on the Jour screen, only for today with the coach on:
  - **Inputs**: time available (prefilled from the time per weekday), form 1 to 5 (default 3); under **Plus**: pain
    (zone, strong or lasting), fever, chest pain or faintness, today's equipment (home trainer, treadmill, head torch),
    the approximate position for the weather, or one free sentence read by the local model (`POST
    /api/coach/today/parse`; the fields are filled in and can be changed before asking; only the sentence is sent).
  - **Decision** (`server/coach/today.py`, pure and deterministic, versioned): stop first (chest pain: call 112, no
    session; fever: rest without replacement; pain: no session using that zone, health professional when strong), then
    a level (red: form ≤ 2, sleep < 5 h or load > 1.5: recovery or mobility only; orange: form 3 with legs hard under
    48 h, sleep 5–6 h or load 1.3–1.5: easy sessions only), then the planned session of the day, shortened to the time
    available (not under 60 % of it), else another session of the week, else a support session. No plan: one hard
    session a week at most. The long outing never goes above the plan's (or the longest recent one + 10 %). Always an
    alternative of another kind, and why in plain words.
  - **Weather** (`server/coach/weather.py`): [Open-Meteo](https://open-meteo.com/), no key, cached one hour; only a
    position rounded to 0.1° (about 10 km) is sent and kept, never logged nor given to the model. Storm, freezing rain
    or ice: no outing; heavy rain or gusts: indoor when possible; night: needs a head torch. Without a position or
    without an answer, the card gives an outdoor and an indoor version. The weather is credited under the card.
  - **Sleep**: from Garmin when connected (last night), else ignored.
  - **Log** (`coach_recos`): inputs (never the position), level, session, alternative, reasons, choice (**Je la fais**,
    **L'alternative**, **Autre chose**: a new proposal of another kind, **Repos**), the activity, RPE and pain after the
    session, rules version. After a chosen running or cycling session is imported, the card asks the RPE (it goes on the
    activity, where the plan's adaptation reads it) and any pain (prefilled in the next two days).
    `GET /api/coach/journal` gives the share of sessions followed and the felt minus planned RPE.
  - API: `GET|POST /api/coach/today`, `POST /api/coach/today/{id}/choice`, `POST /api/coach/today/{id}/feedback`,
    `PUT /api/coach/profile` (`coach_profile`: equipment and rounded position).
- Step 7 (brique 4, nutrition tied to training), only with the coach on; without it every goal stays as before:
  - **Session expenditure** (`server/coach/nutrition.py`, pure): bike with power = kJ counted 1 for 1, running =
    km-effort × weight, else by session type, always shown as an estimate. A planned session not done yet adds its
    gross kcal in Strava mode, its net kcal (minus weight × hours) in Garmin mode, and in fixed-goal mode only if the
    user says the fixed goal excludes sport. The planned session is the one chosen on the Séance du jour card, else
    the plan's; it drops to 0 as soon as an activity of its sport is imported that day (counted once). The Jour screen
    shows « dont +X kcal séance prévue » from 100 kcal.
  - **One calculation** (`server/targets.py` + `server/coach/nutriday.py`): the Jour screen and the Récap (`/api/week`)
    give the same goal. Each day's targets are kept (`coach_nutrition`), so a later change of settings doesn't change
    how past days are judged.
  - **Safeguards**: deficit at most 500 kcal or 15 % of the day's expenditure (the reason and a recomputed date for
    the weight goal are shown; `users.balance_goal` is never written); no deficit the day before and the day of a key
    or long session, in the taper, the race week and the recovery; the goal never under the estimated resting
    metabolism. Under 18 (from the birth year), pregnancy or an eating disorder: no deficit and no calorie target shown.
    Eating under the resting metabolism on 3 complete days of 7, or losing more than 1 % of the weight a week: the
    figures are removed and a health professional suggested. Diabetes or a treatment acting on blood sugar: no carbs
    advice. Days with an incomplete log conclude nothing.
  - **Carbs** (ACSM / Academy of Nutrition and Dietetics / Dietitians of Canada, 2016): 3–5 g/kg on a rest or easy
    day, 5–7 for about 1 h moderate, 6–10 for 1–3 h; the bottom of the range, the next day's range the day before a key
    or long session. Carbs are what's left after protein and 30 % fat; under the session's target, fat goes down to
    20 % of the calories at least. A goal set by hand wins, the gap is said. Messages like « Demain: 2 h de vélo. Vise
    420 g de glucides sur la journée, puis 30 à 60 g par heure pendant la sortie. »; their figures come from the rules,
    not from a model.
  - **Nutrition → session**: eating more than the maximum deficit under the expenditure on each of the last 3 days
    (with at least 5 complete days out of 7) makes the session of the day easy, and says why.
  - **Fuelling** (🍌 on each race, `coach_fuel`): from the estimated duration (target time, else the level), carbs per
    hour (30–60 g/h, 60 up to 90 g/h beyond 2 h 30), water 500 ml/h adjustable from 400 to 800 and never beyond thirst,
    per 30 min and between known aid stations, and the long outings it was tested on (3 advised; nothing new on race day).
  - **Health data**: kept only with explicit consent (`coach_nutrition_profile`), exportable (JSON) and erasable.
  - API: `GET /api/targets` (adds `coach`, `planned`, `carbs`, `messages`, `hide_numbers` with the coach on),
    `GET|PUT /api/coach/nutrition/profile`, `GET /api/coach/nutrition/export`, `DELETE /api/coach/nutrition`,
    `GET|PUT /api/coach/events/{id}/fuel`, `POST /api/coach/events/{id}/fuel/tests`.
  - Limits: the expenditures are estimates, above all without a power meter; before opening the app to other people,
    have the safeguards read by a sports dietitian.

## Running

```bash
uv venv && uv pip install -r pyproject.toml
.venv/bin/uvicorn server.app:app --host 0.0.0.0 --port 8420 --proxy-headers
```

Settings are read from the environment or from `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_URL` | `http://localhost:11434` | Ollama server |
| `OLLAMA_MODEL` | `qwen3.5:9b` | vision model used for analyses |
| `KCAL_DB` | `data/kcal.db` | database path |
| `KCAL_INVITE_CODE` | — | optional shared sign-up code |
| `KCAL_OPEN_SIGNUP` | — | `1` = sign-up without invitation |
| `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` | — | filled in from the app |
| `STRAVA_CALLBACK_HOST` | — | saved automatically after the first Strava connection |

### As a permanent service (starts with the PC)

User systemd service: `~/.config/systemd/user/kcal.service`
(with `loginctl enable-linger $USER`, it starts at boot even without an open session).

```bash
systemctl --user status kcal      # status
systemctl --user restart kcal     # after updating the code or .env
journalctl --user -u kcal -f      # logs
```

### Backups

A systemd timer copies the database every night at 3:30 to `data/backups/kcal-YYYY-MM-DD.db`
and keeps the last 14 copies. Install it once:

```bash
ln -sf "$PWD/deploy/kcal-backup.service" "$PWD/deploy/kcal-backup.timer" ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now kcal-backup.timer
```

Manual backup: `.venv/bin/python -m server.backup`. To restore, stop the service and copy a backup over `data/kcal.db`.

## On the iPhone

**At home (same Wi-Fi)**: open `http://<PC-IP>:8420` in Safari.

**Anywhere, on your own devices**: install [Tailscale](https://tailscale.com) on the PC and the iPhone, then on the PC:

```bash
sudo tailscale serve --bg 8420
```

The app is then available over HTTPS at `https://<pc-name>.<tailnet>.ts.net`, only from your devices.

Then in Safari: **Share → Add to Home Screen**. The app opens full screen like a native app.

## Known limitations

- Gram estimates from photos are approximate: check the quantities before saving.
- kcal/100 g values come from the model (with reference values in the prompt). Next step: align them with the Ciqual table (ANSES).
- Tap the goal ("/ 2000 kcal") or the water gauge to change them.
- No "forgot password" yet: it would require sending e-mails.
- No Google sign-in: it requires a domain name over HTTPS. It could later hook into these accounts via the e-mail address.

## License

[MIT](LICENSE) © 2026 Thomas Galiotto
