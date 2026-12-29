// Coach tab (docs/coach): training history imported from Strava. Uses app.js helpers ($, api, fmt, plural, notice).
const SPORT_LABEL = { trail: "🏃 Course et trail", mtb: "🚵 Vélo et VTT", autre: "💪 Autres" };
const SHOWN = 20; // latest activities listed

const hm = (s) => {
  const m = Math.round(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`;
};
const sinceText = (iso) => new Date(iso).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const SPORT_SHORT = { trail: "Trail", mtb: "VTT" };
const TREND = { hausse: "en hausse", baisse: "en baisse", stable: "stable", indeterminee: "pas assez de données" };
const CONFIDENCE = { haute: "fiable", moyenne: "moyenne", basse: "faible" };
const frNum = (x, d = 1) => fmt(Math.round(x * 10 ** d) / 10 ** d);
const volText = (v, unit) => (unit === "h" ? `${frNum(v)} h` : `${frNum(v)} km-effort`);
let coachAvail = {};
const jsonPut = (body) => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

async function renderCoach() {
  renderCoachLevel();
  renderCoachEvents().then(markRemarksSeen);
  renderCoachPlan();
  renderCoachHistory();
  renderNutritionSettings();
}

// ---------- Level per sport (last 12 full weeks) and availability ----------
async function renderCoachLevel() {
  let data;
  try {
    data = await api("/api/coach/level");
  } catch (err) {
    $("coach-level").textContent = err.message;
    return;
  }
  coachAvail = data.availability;
  coachDays = data.days || {};
  renderPause(data.pause);
  const box = $("coach-level");
  box.innerHTML = "";
  for (const sport of ["trail", "mtb"]) {
    const b = data.level[sport];
    if (!b.active_weeks && b.history_weeks >= 4) continue; // a sport not practised: nothing to show
    const card = document.createElement("div");
    card.className = "weight-stats coach-level";
    const tile = (label, value, sub = "") =>
      `<div><small>${label}</small><b>${value}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    card.innerHTML = `<p class="note"><b>${SPORT_LABEL[sport]}</b> · confiance ${CONFIDENCE[b.confidence]}` +
      ` (${b.active_weeks} semaine${b.active_weeks > 1 ? "s" : ""} active${b.active_weeks > 1 ? "s" : ""} sur 12)</p>` +
      tile("Volume", volText(b.weekly_volume, b.unit), "par semaine, 4 dern.") +
      tile("Sortie longue", volText(b.long_outing, b.unit), "8 dernières sem.") +
      tile("Tendance", TREND[b.trend], b.trend_ratio != null ? `× ${frNum(b.trend_ratio, 2)} vs 4 sem. d'avant` : "");
    box.append(card);
  }
  if (!box.children.length) {
    box.innerHTML = `<p class="hint">Pas encore d'activité de course ou de vélo: importe ton historique plus bas.</p>`;
  }
  const a = data.availability;
  const parts = ["trail", "mtb"].filter((s) => a[s]).map((s) => `${SPORT_SHORT[s]} ${frNum(a[s])} h`);
  $("coach-availability").textContent = parts.length
    ? `⏱️ Disponibilités: ${parts.join(" · ")} par semaine · modifier` : "⏱️ Indique tes disponibilités (heures par semaine)";
}

const WEEKDAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];
const DAY_DEFAULT = [75, 75, 75, 75, 75, 240, 240]; // minutes, as server/coach/rules.py
let coachDays = {};
$("coach-availability").onclick = () => ask({
  title: "⏱️ Disponibilités",
  fields: [
    { key: "note", type: "note", label: "Le temps que tu peux consacrer chaque semaine à chaque sport, au maximum. 0 si tu ne le pratiques pas." },
    { key: "trail", type: "number", label: "Course et trail", unit: "h / sem.", min: 0, max: 40, step: 0.5, value: coachAvail.trail ?? 0 },
    { key: "mtb", type: "number", label: "Vélo et VTT", unit: "h / sem.", min: 0, max: 40, step: 0.5, value: coachAvail.mtb ?? 0 },
    { key: "note2", type: "note", label: "Et chaque jour, tous sports confondus (0 = jour de repos). Le plan place les séances dans ces créneaux." },
    ...WEEKDAYS.map((name, k) => ({ key: `d${k}`, type: "number", label: name, unit: "h", min: 0, max: 24, step: 0.25,
      value: frNum((coachDays[k] ?? DAY_DEFAULT[k]) / 60, 2) })),
  ],
  submit: "Enregistrer",
  onSubmit: async (v) => {
    await api("/api/coach/availability", jsonPut({ trail: v.trail || null, mtb: v.mtb || null }));
    await api("/api/coach/days", jsonPut({ days: WEEKDAYS.map((_, k) => Math.round(v[`d${k}`] * 60)) }));
    renderCoach();
  },
});

// ---------- Races and their verdict ----------
let coachEvents = [];
async function renderCoachEvents() {
  let data;
  try {
    data = await api("/api/coach/events");
  } catch (err) {
    $("coach-events").textContent = err.message;
    return;
  }
  coachEvents = data.events;
  const box = $("coach-events");
  box.innerHTML = "";
  if (!coachEvents.length) {
    box.innerHTML = `<p class="hint">Ajoute une épreuve (date, distance, D+): le coach te dit si c'est réaliste avec ton niveau et ton temps, et pourquoi.</p>`;
  }
  for (const ev of coachEvents) {
    const v = ev.verdict;
    const card = document.createElement("div");
    card.className = "card coach-event";
    const when = new Date(ev.day + "T12:00:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
    card.innerHTML = `
      <div class="ce-head"><b></b><span class="ce-prio">Priorité ${ev.priority}</span></div>
      <div class="ce-meta"></div>
      <div class="ce-verdict"></div>
      <ul class="ce-reasons"></ul>
      <div class="ce-directions" hidden><div class="card-label">🧭 Direction</div><ul></ul></div>
      <p class="ce-alt" hidden></p>
      <div class="ce-follow" hidden></div>
      <div class="ce-actions"><button class="link ce-edit" type="button">Modifier</button><button class="link ce-del" type="button">Supprimer</button></div>`;
    card.querySelector(".ce-head b").textContent = ev.name;
    card.querySelector(".ce-meta").textContent =
      `${SPORT_SHORT[ev.sport]} · ${when} · ${frNum(ev.distance_m / 1000)} km · ${fmt(Math.round(ev.elevation_m))} m D+`;
    if (v) {
      card.querySelector(".ce-verdict").innerHTML =
        `<span class="verdict v-${v.level}">${v.label}${v.provisional ? " · provisoire" : ""}</span> <span></span>`;
      card.querySelector(".ce-verdict span:last-child").textContent = v.answer;
      const ul = card.querySelector(".ce-reasons");
      for (const r of v.reasons) ul.append(Object.assign(document.createElement("li"), { textContent: r }));
      if (v.directions?.length) { // chosen by the plan (server/coach/engine.py directions)
        const box = card.querySelector(".ce-directions");
        for (const d of v.directions) box.querySelector("ul").append(Object.assign(document.createElement("li"), { textContent: d }));
        box.hidden = false;
      }
      if (v.alternative) {
        const alt = card.querySelector(".ce-alt");
        const date = v.alternative.date && new Date(v.alternative.date + "T12:00:00").toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
        alt.textContent = `Alternative: une épreuve d'environ ${frNum(v.alternative.distance_km, 0)} km au même profil` +
          (date ? `, ou celle-ci à partir de ${date}.` : v.basis === "plan" ? "."
            : `. Avec tes disponibilités actuelles, même plus tard ce ne serait pas réaliste: il faudrait plus de temps par semaine.`) +
          " Tu peux garder cet objectif, le coach ne le bloque pas.";
        alt.hidden = false;
      }
    } else {
      card.querySelector(".ce-verdict").textContent = "Épreuve passée.";
    }
    if (ev.follow_up) renderFollowUp(card.querySelector(".ce-follow"), ev);
    if (v) {
      const fuelBtn = Object.assign(document.createElement("button"), { type: "button", className: "link", textContent: "🍌 Ravitaillement" });
      fuelBtn.onclick = () => fuelDialog(ev);
      card.querySelector(".ce-actions").prepend(fuelBtn);
    }
    card.querySelector(".ce-edit").onclick = () => editEvent(ev);
    card.querySelector(".ce-del").onclick = async () => {
      if (!(await confirmBox(`Supprimer l'objectif « ${ev.name} » ?`, { title: "Supprimer l'objectif" }))) return;
      await api(`/api/coach/events/${ev.id}`, { method: "DELETE" });
      renderCoachEvents();
    };
    box.append(card);
  }
}

function editEvent(ev, afterSave) {
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  ask({
    title: ev ? "Modifier l'objectif" : "🎯 Nouvelle épreuve",
    fields: [
      { key: "name", type: "text", label: "Nom", value: ev?.name ?? "" },
      { key: "sport", type: "choice", label: "Sport", value: ev?.sport ?? "trail",
        options: [{ value: "trail", label: "🏃 Trail / course" }, { value: "mtb", label: "🚵 VTT / vélo" }] },
      { key: "day", type: "date", label: "Date", value: ev?.day ?? "" },
      { key: "distance_km", type: "number", label: "Distance", unit: "km", min: 1, max: 400, step: 0.1,
        value: ev ? Math.round(ev.distance_m / 100) / 10 : "" },
      { key: "elevation_m", type: "number", label: "Dénivelé positif (D+)", unit: "m", min: 0, max: 20000, step: 10,
        value: ev ? Math.round(ev.elevation_m) : 0 },
      { key: "priority", type: "choice", label: "Priorité", value: ev?.priority ?? "A", options: [
        { value: "A", label: "A · objectif principal" }, { value: "B", label: "B" }, { value: "C", label: "C" }] },
      { key: "note", type: "note", label: "A: l'épreuve qui compte. B et C: des étapes en chemin." },
    ],
    submit: ev ? "Enregistrer" : "Ajouter",
    onSubmit: async (values) => {
      if (values.day < tomorrow) throw new Error("La date de l'épreuve doit être à venir.");
      await api(ev ? `/api/coach/events/${ev.id}` : "/api/coach/events", {
        method: ev ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(values),
      });
      if (afterSave) await afterSave();
      renderCoachEvents();
    },
  });
}
$("coach-add-event").onclick = () => editEvent(null);

// ---------- Weekly follow-up: status, remark and its actions, pause ----------
const STATUS = { dans_les_temps: "Dans les temps", a_surveiller: "À surveiller", a_risque: "Objectif à risque",
  compromis: "Objectif compromis", en_pause: "En pause", synchro: "À synchroniser" };
const ACTIONS = [
  { action: "replan", label: "Reprendre le plan recalculé" },
  { action: "reduce", label: "Réduire l'objectif" },
  { action: "priority_B", label: "Passer en priorité B" },
  { action: "priority_C", label: "Passer en priorité C" },
  { action: "pause", label: "Je suis malade ou blessé" },
];
const ACTION_DONE = { replan: "Plan recalculé depuis ton niveau réel.", reduce: "Objectif modifié.",
  priority_B: "L'épreuve est passée en priorité B.", priority_C: "L'épreuve est passée en priorité C.",
  pause: "Suivi en pause." };
const jsonSend = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function renderFollowUp(box, ev) {
  const fu = ev.follow_up;
  const unit = ev.sport === "mtb" ? "h" : "km-effort";
  box.hidden = false;
  box.innerHTML = `<div><b>Suivi</b> <span class="status s-${fu.status}">${STATUS[fu.status]}</span><span class="ce-figures"></span></div>
    <p class="ce-remark" hidden></p><div class="ce-remark-actions" hidden></div>
    <label class="switch-row ce-toggle"><span>Remarques hebdomadaires</span><input type="checkbox" role="switch"></label>`;
  const figures = box.querySelector(".ce-figures");
  if (fu.status === "synchro") figures.textContent = "importe tes dernières activités pour mettre le suivi à jour";
  else if (fu.status === "en_pause") figures.textContent = "aucune remarque pendant la pause";
  else if (fu.weeks) figures.textContent = `réalisé ${frNum(fu.done)} / attendu ${frNum(fu.expected)} ${unit} sur ` +
    `${fu.weeks} semaine${fu.weeks > 1 ? "s" : ""}`;
  else figures.textContent = "le suivi commence lundi prochain";

  const r = ev.remark;
  if (r && ev.remarks_enabled && !["en_pause", "synchro"].includes(fu.status)) {
    const p = box.querySelector(".ce-remark");
    p.textContent = r.text;
    p.hidden = false;
    if (r.status !== "dans_les_temps") {
      const acts = box.querySelector(".ce-remark-actions");
      acts.hidden = false;
      if (r.action) {
        acts.append(Object.assign(document.createElement("span"), { className: "hint", textContent: `✓ ${ACTION_DONE[r.action]}` }));
      } else {
        for (const a of ACTIONS) {
          if (a.action === `priority_${ev.priority}`) continue;
          const b = Object.assign(document.createElement("button"), { type: "button", textContent: a.label });
          b.onclick = () => remarkAction(ev, a.action);
          acts.append(b);
        }
      }
    }
  }
  const toggle = box.querySelector(".ce-toggle input");
  toggle.checked = ev.remarks_enabled;
  toggle.onchange = async () => {
    try {
      await api(`/api/coach/events/${ev.id}`, jsonSend("PATCH", { remarks_enabled: toggle.checked }));
      renderCoachEvents();
    } catch (err) {
      toggle.checked = !toggle.checked;
      notice(err.message);
    }
  };
}

async function remarkAction(ev, action) {
  if (action === "pause") return startPause();
  if (action === "reduce") { // recorded once the race is actually changed
    return editEvent(ev, () => api(`/api/coach/events/${ev.id}/action`, jsonSend("POST", { action })));
  }
  await api(`/api/coach/events/${ev.id}/action`, jsonSend("POST", { action }));
  renderCoachEvents();
}

function startPause() {
  ask({
    title: "🤒 Mettre le suivi en pause",
    fields: [
      { key: "reason", type: "choice", label: "Raison", value: "maladie", options: [
        { value: "maladie", label: "🤒 Maladie" }, { value: "blessure", label: "🩹 Blessure" }, { value: "autre", label: "⏸️ Autre" }] },
      { key: "note", type: "note", label: "Pendant la pause, le coach ne fait aucune remarque. À la reprise, le plan repart de ton niveau réel: rien à rattraper." },
    ],
    submit: "Mettre en pause",
    onSubmit: async ({ reason }) => {
      await api("/api/coach/pause", jsonSend("POST", { reason }));
      renderCoachLevel();
      renderCoachEvents();
    },
  });
}
$("coach-pause-btn").onclick = startPause;

const PAUSE_REASON = { maladie: "maladie", blessure: "blessure", autre: "pause" };
function renderPause(pause) {
  $("coach-pause").hidden = !pause;
  $("coach-pause-btn").hidden = !!pause;
  if (!pause) return;
  const since = new Date(pause.start + "T12:00:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long" });
  $("coach-pause").querySelector("p").textContent =
    `⏸️ Suivi en pause (${PAUSE_REASON[pause.reason]}) depuis le ${since}. Le coach ne fait aucune remarque. ` +
    "Quand tu reprends, le plan repart de ton niveau réel, sans chercher à rattraper.";
}
$("coach-resume").onclick = async () => {
  await api("/api/coach/pause/end", { method: "POST" });
  renderCoachLevel();
  renderCoachEvents();
};

// Dot on the Coach tab: a remark whose status changed, not seen yet
async function checkCoachDot() {
  try {
    const n = await api("/api/coach/notifications");
    $("coach-dot").hidden = !n.unseen || tab === "coach";
    if (n.unseen && tab === "coach") markRemarksSeen();
  } catch { /* offline: keep the dot as it is */ }
}
async function markRemarksSeen() {
  $("coach-dot").hidden = true;
  try { await api("/api/coach/remarks/seen", { method: "POST" }); } catch { /* retried next time */ }
}

// ---------- Imported history ----------
async function renderCoachHistory() {
  let data;
  try {
    data = await api("/api/coach/activities");
  } catch (err) {
    $("coach-sync").textContent = err.message;
    return;
  }
  const sync = data.sync.strava;
  $("coach-import-btn").hidden = !data.strava_connected;
  $("coach-sync").textContent = !data.strava_connected
    ? "Connecte Strava (menu du compte → Dépense) pour importer ton historique. Il sert même si ta dépense vient de Garmin."
    : sync?.last_ok ? `Dernier import: ${sinceText(sync.last_ok)}${sync.last_error && sync.last_try > sync.last_ok ? " · le dernier essai a échoué" : ""}`
    : "Importe ton historique pour que le coach mesure ton niveau. Seuls les résumés des activités sont lus.";

  // per sport over the import window (duplicates from another source aren't counted)
  const acts = data.activities.filter((a) => !a.duplicate_of);
  const tiles = [];
  for (const sport of ["trail", "mtb", "autre"]) {
    const list = acts.filter((a) => a.sport === sport);
    if (!list.length) continue;
    const secs = list.reduce((s, a) => s + a.duration_s, 0);
    const km = list.reduce((s, a) => s + a.distance_m, 0) / 1000;
    const dplus = list.reduce((s, a) => s + a.elevation_m, 0);
    const sub = sport === "autre" ? hm(secs)
      : `${hm(secs)} · ${fmt(Math.round(km))} km · ${fmt(Math.round(dplus))} m D+`;
    tiles.push(`<div><small>${SPORT_LABEL[sport]}</small><b>${plural(list.length, "séance")}</b><small>${sub}</small></div>`);
  }
  $("coach-sports").innerHTML = tiles.join("");

  const box = $("coach-list");
  box.innerHTML = "";
  for (const a of acts.slice(0, SHOWN)) {
    const row = document.createElement("div");
    row.className = "coach-act";
    const when = new Date(a.start).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", month: "short" });
    const bits = [hm(a.duration_s)];
    if (a.distance_m) bits.push(`${fmt(Math.round(a.distance_m / 100) / 10)} km`);
    if (a.elevation_m) bits.push(`${fmt(Math.round(a.elevation_m))} m D+`);
    if (a.power_avg) bits.push(`${Math.round(a.power_avg)} W`);
    else if (a.hr_avg) bits.push(`${Math.round(a.hr_avg)} bpm`);
    if (a.indoor) bits.push("intérieur");
    row.innerHTML = "<div><b></b><small></small></div><span></span>";
    row.querySelector("b").textContent = a.name;
    row.querySelector("small").textContent = bits.join(" · ");
    row.querySelector("span").textContent = when + (a.rpe ? ` · ressenti ${a.rpe}/10` : "");
    row.onclick = () => askRpe(a.id, a.rpe, a.name);
    box.append(row);
  }
  if (acts.length > SHOWN) box.append(Object.assign(document.createElement("p"), {
    className: "hint", textContent: `… et ${acts.length - SHOWN} de plus depuis le ${new Date(data.since).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}.` }));
}

$("coach-import-btn").onclick = async () => {
  const btn = $("coach-import-btn");
  btn.disabled = true;
  btn.textContent = "Import en cours…";
  try {
    const r = await api("/api/coach/import", { method: "POST" });
    const s = (n) => (n > 1 ? "s" : "");
    const parts = [`${r.imported} nouvelle${s(r.imported)} activité${s(r.imported)}`, `${r.updated} déjà là, mise${s(r.updated)} à jour`];
    if (r.duplicates) parts.push(`${r.duplicates} doublon${s(r.duplicates)} écarté${s(r.duplicates)}`);
    if (r.errors) parts.push(`${r.errors} activité${s(r.errors)} illisible${s(r.errors)} ignorée${s(r.errors)}`);
    $("coach-result").textContent = `✓ ${parts.join(" · ")}`;
    $("coach-result").hidden = false;
    await renderCoach();
  } catch (err) {
    notice(err.message, "Import impossible");
    renderCoach(); // shows that the last try failed
  } finally {
    btn.disabled = false;
    btn.textContent = "Importer mes 12 dernières semaines";
  }
};


// ---------- Plan (brique 2): calendar, week, changes ----------
const PHASE_NAME = { transition: "Transition", base: "Base", specifique: "Spécifique", affutage: "Affûtage",
  recuperation: "Récupération", entretien: "Entretien" };
const ROLE = { cle: "clé", soutien: "soutien", entretien: "entretien", epreuve: "épreuve" };
const STATUS_S = { faite: "✓ faite", manquee: "manquée", adaptee: "déplacée" };
const SPORT_ICON = { trail: "🏃", mtb: "🚵", renfo: "💪", mobilite: "🧘" };
const dayShort = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { weekday: "short", day: "numeric" });
const dayMonth = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
const shiftWeek = (iso, k) => { const d = new Date(iso + "T12:00:00"); d.setDate(d.getDate() + 7 * k); return d.toISOString().slice(0, 10); };
const mins = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? " " + String(m % 60).padStart(2, "0") : ""}` : `${m} min`);
let planWeek = null;
let planData = null;

async function renderCoachPlan(week = planWeek) {
  let data;
  try {
    data = await api("/api/coach/plan" + (week ? `?week=${week}` : ""));
  } catch (err) {
    $("coach-plan-section").hidden = false;
    $("coach-plan-head").textContent = err.message;
    return;
  }
  planData = data;
  $("coach-plan-section").hidden = !data.plan;
  if (!data.plan) return;
  planWeek = data.week.monday;
  renderPlanAlerts(data);
  renderPlanHead(data);
  renderCalendar(data);
  renderWeek(data);
  renderChanges(data);
}

function renderPlanAlerts(data) {
  const box = $("coach-plan-alerts");
  box.innerHTML = "";
  if (data.proposed) {
    const card = document.createElement("div");
    card.className = "card plan-alert";
    card.innerHTML = `<p><b>Le plan change</b> · <span></span></p><ul></ul>
      <div class="row"><button class="primary" type="button">Appliquer</button><button type="button">Garder l'ancien</button></div>`;
    card.querySelector("span").textContent = data.proposed.reason;
    for (const p of data.proposed.phases.filter((p) => p.end >= data.today)) {
      card.querySelector("ul").append(Object.assign(document.createElement("li"), {
        textContent: `${p.label}${p.event ? " · " + p.event : ""}: ${dayMonth(p.start)} → ${dayMonth(p.end)}` }));
    }
    const [yes, no] = card.querySelectorAll(".row button");
    yes.onclick = () => planAction("/api/coach/plan/confirm");
    no.onclick = () => planAction("/api/coach/plan/reject");
    box.append(card);
  }
  for (const c of data.plan.conflicts) {
    const card = document.createElement("div");
    card.className = "card plan-alert";
    card.innerHTML = `<p></p><div class="row"></div>`;
    card.querySelector("p").textContent = c.text;
    for (const id of c.events) {
      const ev = coachEvents.find((e) => e.id === id);
      if (!ev) continue;
      const b = Object.assign(document.createElement("button"), { type: "button", textContent: `« ${ev.name} » en B` });
      b.onclick = async () => {
        await api(`/api/coach/events/${id}/action`, jsonSend("POST", { action: "priority_B" }));
        renderCoach();
      };
      card.querySelector(".row").append(b);
    }
    box.append(card);
  }
}

function renderPlanHead(data) {
  const box = $("coach-plan-head");
  const ph = data.phase;
  const loadG = data.load.global;
  box.innerHTML = `<div class="ph-now"><p></p><small class="muted"></small></div><p class="plan-load"></p>`;
  const p = box.querySelector(".ph-now p");
  if (ph) {
    const n = Math.floor((new Date(data.today) - new Date(ph.start)) / (7 * 86400000)) + 1;
    p.innerHTML = `<span class="ph-dot ph-${ph.type}"></span><b></b>`;
    p.querySelector("b").textContent = `${ph.label}${ph.sport ? " " + SPORT_SHORT[ph.sport].toLowerCase() : ""} · semaine ${n} sur ${ph.weeks}`;
  }
  box.querySelector("small").textContent = `version ${data.plan.version}`;
  const l = box.querySelector(".plan-load");
  if (loadG.ratio == null) {
    l.textContent = "Charge: pas encore 4 semaines de données, le signal de hausse rapide est ignoré.";
  } else {
    l.className = `plan-load l-${loadG.signal}`;
    l.innerHTML = `Charge des 7 derniers jours: <b>× ${frNum(loadG.ratio, 2)}</b> ta moyenne des 4 semaines` +
      (loadG.signal === "ok" ? "." : loadG.signal === "alleger" ? ": hausse rapide, le plan s'allège." : ": hausse très rapide, pas de séance dure.") +
      (data.load.estimated_share > 0.5 ? " <small>(ressenti surtout estimé: note-le sur tes séances)</small>" : "");
  }
  for (const w of data.plan.warnings) {
    box.append(Object.assign(document.createElement("p"), { className: "plan-warn", textContent: `⚠️ ${w}` }));
  }
}

function renderCalendar(data) {
  const box = $("coach-calendar");
  box.innerHTML = `<div class="cal-strip" role="list"></div><ul class="cal-legend"></ul>`;
  const strip = box.querySelector(".cal-strip");
  const thisMonday = data.calendar.find((w) => w.monday <= data.today && data.today < shiftWeek(w.monday, 1))?.monday;
  for (const w of data.calendar) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `cal-week ph-${w.phase}` + (w.light ? " light" : "") + (w.monday === data.week.monday ? " sel" : "") +
      (w.monday === thisMonday ? " now" : "") + (w.monday < thisMonday ? " past" : "");
    const race = w.races.map((r) => r.name).join(", ");
    b.title = `Semaine du ${dayMonth(w.monday)} · ${PHASE_NAME[w.phase]}${w.light ? " (allégée)" : ""} · ${mins(w.planned_min)} prévues` + (race ? ` · 🏁 ${race}` : "");
    b.setAttribute("aria-label", b.title);
    if (w.races.length) b.innerHTML = `<span class="flag">🏁</span>`;
    b.onclick = () => renderCoachPlan(w.monday);
    strip.append(b);
  }
  requestAnimationFrame(() => strip.querySelector(".sel")?.scrollIntoView({ inline: "center", block: "nearest" }));
  const ul = box.querySelector(".cal-legend");
  for (const p of data.phases) {
    const li = document.createElement("li");
    if (p.start <= data.week.monday && data.week.monday <= p.end) li.className = "cur";
    li.innerHTML = `<span><span class="ph-dot ph-${p.type}"></span></span><span></span>`;
    li.firstChild.append(`${p.label}${p.sport ? " " + SPORT_SHORT[p.sport].toLowerCase() : ""}${p.event && p.type === "affutage" ? " · " + p.event : ""}`);
    li.lastChild.textContent = `${dayMonth(p.start)} → ${dayMonth(p.end)} · ${p.weeks} sem.`;
    ul.append(li);
  }
  ul.append(Object.assign(document.createElement("li"), { className: "hint", textContent: "Cases pâles: semaines allégées. Touche une semaine pour la voir." }));
}

function renderWeek(data) {
  const box = $("coach-week");
  const w = data.week;
  const first = data.calendar[0]?.monday, last = data.calendar.at(-1)?.monday;
  const all = w.days.flatMap((d) => d.sessions).filter((s) => s.role !== "epreuve");
  const planned = all.reduce((t, s) => t + s.minutes, 0);
  const done = all.reduce((t, s) => t + (s.done?.minutes || 0), 0);
  const dplus = all.filter((s) => s.sport === "trail").reduce((t, s) => t + (s.elevation_m || 0), 0);
  box.innerHTML = `<div class="week-nav"><button type="button" aria-label="Semaine précédente">‹</button>
    <b>Semaine du ${dayMonth(w.monday)}</b><button type="button" aria-label="Semaine suivante">›</button></div>
    <p class="week-sum"></p><div class="days"></div>`;
  box.querySelector(".week-sum").textContent = `Prévu ${mins(planned)}` + (dplus ? ` · ${fmt(dplus)} m D+` : "") +
    (w.monday <= data.today ? ` · fait ${mins(done)}` : "");
  const [prev, next] = box.querySelectorAll(".week-nav button");
  prev.disabled = w.monday <= first;
  next.disabled = w.monday >= last;
  prev.onclick = () => renderCoachPlan(shiftWeek(w.monday, -1));
  next.onclick = () => renderCoachPlan(shiftWeek(w.monday, 1));
  const days = box.querySelector(".days");
  for (const d of w.days) {
    const row = document.createElement("div");
    row.className = "plan-day" + (d.day === data.today ? " today" : "");
    row.innerHTML = `<div class="pd-label"><b></b><small></small></div><div class="pd-list"></div>`;
    row.querySelector("b").textContent = dayShort(d.day);
    row.querySelector("small").textContent = d.max_min ? mins(d.max_min) + " dispo" : "repos";
    const list = row.querySelector(".pd-list");
    if (!d.sessions.length) list.append(Object.assign(document.createElement("span"), { className: "pd-rest", textContent: "Repos" }));
    for (const s of d.sessions) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `ps st-${s.status}`;
      b.innerHTML = `<div class="ps-top"><span class="ps-name"></span><span class="role r-${s.role}"></span></div>
        <div class="ps-top"><span class="ps-meta"></span><span class="st s-${s.status}"></span></div>`;
      b.querySelector(".ps-name").textContent = `${SPORT_ICON[s.sport] || ""} ${s.event || s.name}`;
      b.querySelector(".role").textContent = ROLE[s.role];
      const meta = [mins(s.minutes)];
      if (s.elevation_m) meta.push(`${fmt(Math.round(s.elevation_m))} m D+`);
      if (s.done) meta.push(`fait ${mins(s.done.minutes)}${s.done.km ? " · " + frNum(s.done.km) + " km" : ""}`);
      if (s.note) meta.push(s.note);
      b.querySelector(".ps-meta").textContent = meta.join(" · ");
      b.querySelector(".st").textContent = STATUS_S[s.status] || "";
      b.onclick = () => sessionDialog(s, d.day, data);
      list.append(b);
    }
    days.append(row);
  }
}

function sessionDialog(s, day, data) {
  const fields = [{ key: "info", type: "note", label: `${s.structure} Intensité ${s.intensity}${s.indoor ? ", faisable en intérieur" : ""}.` }];
  if (s.done) {
    fields.push({ key: "rpe", type: "number", label: "Ressenti (1 très facile, 10 maximal)", min: 1, max: 10, step: 1, value: s.done.rpe ?? "" });
    return ask({ title: `${s.name} · ${dayShort(day)}`, fields, submit: "Enregistrer le ressenti",
      onSubmit: async ({ rpe }) => { await setRpe(s.done.id, rpe); renderCoachPlan(); } });
  }
  const movable = s.role !== "epreuve" && s.status !== "faite" && day >= data.today;
  if (!movable) return ask({ title: `${s.name} · ${dayShort(day)}`, fields, submit: "OK", onSubmit: async () => {} });
  const options = data.week.days.filter((d) => d.day >= data.today).map((d) => ({ value: d.day, label: dayShort(d.day) }));
  fields.push({ key: "day", type: "choice", label: "Jour", value: day, options });
  fields.push({ key: "hint", type: "note", label: "Le coach garde 48 h entre deux séances dures pour les jambes." });
  ask({ title: `${s.name} · ${mins(s.minutes)}`, fields, submit: "Déplacer",
    onSubmit: async ({ day: to }) => {
      if (to === day) return;
      await api(`/api/coach/plan/sessions/${s.id}/move`, jsonSend("POST", { day: to }));
      renderCoachPlan();
    } });
}

function renderChanges(data) {
  const box = $("coach-changes");
  box.innerHTML = "<h3>Changements</h3>";
  data.changes.slice(0, 6).forEach((c, i) => {
    const row = document.createElement("div");
    row.className = "change";
    row.innerHTML = "<span></span><small></small>";
    row.firstChild.textContent = c.reason;
    row.querySelector("small").textContent = `${sinceText(c.created_at)} · version ${c.version}` +
      (c.status === "rejected" ? " · refusé" : "");
    if (i === 0 && data.plan.undoable && c.version === data.plan.version) {
      const b = Object.assign(document.createElement("button"), { type: "button", className: "link", textContent: "Annuler ce changement" });
      b.onclick = () => planAction("/api/coach/plan/undo");
      row.append(b);
    }
    box.append(row);
  });
}

async function planAction(url) {
  try {
    await api(url, { method: "POST" });
  } catch (err) {
    notice(err.message);
  }
  renderCoachPlan();
  renderCoachEvents();
}

async function setRpe(id, rpe) {
  await api(`/api/coach/activities/${id}`, jsonSend("PATCH", { rpe }));
}
function askRpe(id, value, name) {
  ask({
    title: `Ressenti · ${name}`,
    fields: [{ key: "rpe", type: "number", label: "De 1 (très facile) à 10 (maximal)", min: 1, max: 10, step: 1, value: value ?? "" },
      { key: "n", type: "note", label: "Sert à mesurer ta charge d'entraînement. Sans lui, le coach l'estime par la fréquence cardiaque." }],
    submit: "Enregistrer",
    onSubmit: async ({ rpe }) => { await setRpe(id, rpe); renderCoachHistory(); renderCoachPlan(); },
  });
}

// ---------- Session of the day (Jour screen, brique 3) ----------
// Shown only with the coach on and the day shown being today. Weather: Open-Meteo, from a position rounded to 0.1°.
const LEVEL_UI = { vert: "🟢 Feu vert", orange: "🟠 Séance facile", rouge: "🔴 Récupération", arret: "⛔ Stop" };
const PAIN_UI = { genou: "Genou", cheville: "Cheville", pied: "Pied", mollet: "Mollet", cuisse: "Cuisse", hanche: "Hanche",
  dos: "Dos", epaule: "Épaule", bras: "Bras", autre: "Autre" };
const TIME_CHOICES = [15, 30, 45, 60, 90, 120, 180, 240];
let todayData = null;
let todayForm = null;
let todayMore = false;

const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
function chipRow(options, current, onPick, label) {
  const row = el("div", "chips");
  row.setAttribute("role", "group");
  if (label) row.setAttribute("aria-label", label);
  for (const o of options) {
    const b = el("button", "chip", o.label);
    b.type = "button";
    b.classList.toggle("active", o.value === current);
    b.setAttribute("aria-pressed", o.value === current);
    b.onclick = () => onPick(o.value);
    row.append(b);
  }
  return row;
}
function toggleRow(text, checked, onChange) {
  const l = el("label", "switch-row");
  const inp = Object.assign(document.createElement("input"), { type: "checkbox", checked: !!checked });
  inp.setAttribute("role", "switch");
  inp.onchange = () => onChange(inp.checked);
  l.append(el("span", null, text), inp);
  return l;
}

async function renderToday(shownDay) {
  const box = $("today-coach");
  if (!me.show_coach || shownDay !== todayISO()) { box.hidden = true; return; }
  try {
    todayData = await api("/api/coach/today");
  } catch {
    box.hidden = true; // offline: the card needs the server
    return;
  }
  if (shownDay !== day) return;
  const p = todayData.profile, d = todayData.defaults;
  todayForm = { minutes: d.minutes, form: d.form, pain_zone: d.pain_zone, pain_strong: false, sick: false, alarm: false,
    home_trainer: p.home_trainer, treadmill: p.treadmill, light: p.light };
  todayMore = !!d.pain_zone;
  drawToday();
}

function drawToday() {
  const box = $("today-coach");
  box.hidden = false;
  box.innerHTML = "";
  const head = el("div", "today-head");
  head.append(el("div", "card-label", "🏃 Séance du jour"));
  box.append(head);
  const t = todayData;
  if (t.feedback_due) return drawFeedback(box, t.feedback_due);
  const r = t.reco;
  if (r && r.choice && r.choice !== "autre") return drawChosen(box, r);
  if (r && !r.choice) return drawAnswer(box, r);
  drawForm(box);
}

function drawForm(box) {
  const f = todayForm;
  const redraw = () => drawToday();
  const times = [...new Set([...TIME_CHOICES, f.minutes])].sort((a, b) => a - b);
  box.append(el("p", "hint", "Combien de temps as-tu ?"),
    chipRow(times.map((m) => ({ value: m, label: mins(m) })), f.minutes, (v) => { f.minutes = v; redraw(); }, "Temps disponible"));
  box.append(el("p", "hint", "Ta forme (1 épuisé, 5 au top)"),
    chipRow([1, 2, 3, 4, 5].map((v) => ({ value: v, label: String(v) })), f.form, (v) => { f.form = v; redraw(); }, "Forme"));
  const more = el("button", "link", todayMore ? "Moins" : "Plus (douleur, malade, matériel, météo)");
  more.type = "button";
  more.onclick = () => { todayMore = !todayMore; redraw(); };
  box.append(more);
  if (todayMore) {
    const m = el("div", "today-more");
    m.append(el("p", "hint", "Une douleur ?"),
      chipRow([{ value: null, label: "Aucune" }, ...Object.entries(PAIN_UI).map(([value, label]) => ({ value, label }))],
        f.pain_zone, (v) => { f.pain_zone = v; redraw(); }, "Zone de douleur"));
    if (f.pain_zone) m.append(toggleRow("Douleur forte ou depuis plusieurs jours", f.pain_strong, (v) => { f.pain_strong = v; }));
    m.append(toggleRow("Fièvre ou malade", f.sick, (v) => { f.sick = v; }),
      toggleRow("Douleur poitrine, malaise, essoufflement anormal", f.alarm, (v) => { f.alarm = v; }),
      el("p", "hint", "Aujourd'hui j'ai:"),
      toggleRow("Home trainer", f.home_trainer, (v) => { f.home_trainer = v; }),
      toggleRow("Tapis de course", f.treadmill, (v) => { f.treadmill = v; }),
      toggleRow("Lampe frontale", f.light, (v) => { f.light = v; }));
    const pos = todayData.profile.lat != null;
    const geo = el("button", "link", pos ? "📍 Position approximative enregistrée · mettre à jour" : "📍 Utiliser ma position approximative (météo)");
    geo.type = "button";
    geo.onclick = savePosition;
    m.append(geo, el("p", "hint", "Arrondie à environ 10 km, utilisée seulement pour la météo."));
    if (pos) {
      const off = el("button", "link", "Ne plus utiliser ma position");
      off.type = "button";
      off.onclick = () => saveProfile({ lat: null, lon: null });
      m.append(off);
    }
    const ta = Object.assign(document.createElement("textarea"), { rows: 2, placeholder: "Ou dis-le en une phrase: « 1 h, jambes lourdes, il pleut »" });
    ta.id = "today-text";
    const fill = el("button", "secondary", "Remplir depuis la phrase");
    fill.type = "button";
    fill.onclick = () => parseToday(ta.value, fill);
    m.append(ta, fill);
    box.append(m);
  }
  const go = el("button", "primary today-go", "Proposer une séance");
  go.type = "button";
  go.onclick = () => computeToday(go);
  box.append(go);
}

function saveProfile(change) {
  const p = { ...todayData.profile, home_trainer: todayForm.home_trainer, treadmill: todayForm.treadmill, light: todayForm.light, ...change };
  return api("/api/coach/profile", jsonPut(p)).then((np) => { todayData.profile = np; drawToday(); })
    .catch((err) => notice(err.message));
}
function savePosition() {
  if (!navigator.geolocation) return notice("Position indisponible sur cet appareil.");
  navigator.geolocation.getCurrentPosition(
    (g) => saveProfile({ lat: Math.round(g.coords.latitude * 10) / 10, lon: Math.round(g.coords.longitude * 10) / 10 }),
    () => notice("Position refusée ou indisponible: la séance sera proposée sans météo."),
    { enableHighAccuracy: false, maximumAge: 3600e3, timeout: 10e3 });
}

async function parseToday(text, btn) {
  if (text.trim().length < 2) return;
  btn.disabled = true;
  btn.textContent = "Lecture…";
  try {
    const p = await api("/api/coach/today/parse", jsonSend("POST", { text }));
    for (const k of ["minutes", "form", "pain_zone", "home_trainer"]) if (p[k] != null) todayForm[k] = p[k];
    for (const k of ["sick", "alarm", "pain_strong"]) todayForm[k] = todayForm[k] || p[k];
    todayMore = true;
    drawToday();
    const ta = $("today-text");
    if (ta) ta.value = text;
  } catch (err) {
    notice(err.message);
    btn.disabled = false;
    btn.textContent = "Remplir depuis la phrase";
  }
}

async function computeToday(btn) {
  btn.disabled = true;
  btn.textContent = "Calcul…";
  try {
    const f = todayForm;
    todayData.reco = await api("/api/coach/today", jsonSend("POST", { ...f, pain_zone: f.pain_zone || null }));
  } catch (err) {
    notice(err.message);
  }
  drawToday();  refreshNutrition();
}

function sessionLine(s) {
  return s.minutes ? `${s.name}, ${mins(s.minutes)}` : s.name;
}
function weatherBlock(r) {
  const w = el("div", "today-weather");
  const c = r.conditions;
  if (c && c.text) {
    const bits = [c.text];
    if (c.temp_c != null) bits.push(`${Math.round(c.temp_c)} °C` + (c.feels_c != null && Math.round(c.feels_c) !== Math.round(c.temp_c) ? ` (ressenti ${Math.round(c.feels_c)} °C)` : ""));
    if (c.gust_kmh) bits.push(`rafales ${Math.round(c.gust_kmh)} km/h`);
    w.append(el("p", null, "🌦️ " + bits.join(", ")));
  }
  for (const n of r.weather || []) w.append(el("p", "hint", n));
  if (c) {
    const a = Object.assign(el("a", "credit", "Weather data by Open-Meteo.com"), { href: "https://open-meteo.com/", target: "_blank", rel: "noopener" });
    w.append(a);
  }
  return w.children.length ? w : null;
}

function drawAnswer(box, r) {
  box.querySelector(".today-head").append(el("span", `level l-${r.level}`, LEVEL_UI[r.level] || ""));
  if (r.main) {
    const main = el("button", "today-main");
    main.type = "button";
    main.append(el("b", null, sessionLine(r.main)), el("span", null, r.main.structure));
    main.onclick = () => detailDialog(r.main);
    box.append(main);
  }
  if (r.reasons?.length) box.append(el("p", "today-why", "Pourquoi: " + r.reasons.join(" ")));
  if (r.advice) box.append(el("p", "today-advice", r.advice));
  if (r.indoor_version) box.append(el("p", "hint", `Si tu restes à l'intérieur: ${sessionLine(r.indoor_version).toLowerCase()}.`));
  if (r.alternative) box.append(el("p", "hint", `Sinon: ${sessionLine(r.alternative).toLowerCase()}.`));
  const wb = weatherBlock(r);
  if (wb) box.append(wb);
  const row = el("div", "today-actions");
  const btn = (text, choice, cls = "secondary") => {
    const b = el("button", cls, text);
    b.type = "button";
    b.onclick = () => chooseToday(r.id, choice);
    row.append(b);
  };
  if (r.main && r.main.type !== "repos") btn("Je la fais", "main", "primary");
  if (r.alternative) btn("L'alternative", "alternative");
  if (r.main && r.level !== "arret") btn("Autre chose", "autre");
  btn(r.main && r.main.type === "repos" ? "OK, repos" : "Repos", "repos");
  box.append(row);
  const redo = el("button", "link", "Changer mes réponses");
  redo.type = "button";
  redo.onclick = () => { todayData.reco = null; drawToday(); };
  box.append(redo);
}

async function chooseToday(id, choice) {
  try {
    todayData.reco = await api(`/api/coach/today/${id}/choice`, jsonSend("POST", { choice }));
  } catch (err) {
    notice(err.message);
  }
  drawToday();
  refreshNutrition();
}

// The goal and the nutrition advice follow the session chosen (server/coach/nutriday.py): reload them, not the card
function refreshNutrition() {
  if (tab === "day") loadDay({ keepToday: true }).catch(() => {});
}

function drawChosen(box, r) {
  const s = r.choice === "main" ? r.main : r.choice === "alternative" ? r.alternative : null;
  if (!s || r.choice === "repos") {
    box.append(el("p", null, "😴 Repos aujourd'hui. Bonne récupération."));
  } else {
    const main = el("button", "today-main");
    main.type = "button";
    main.append(el("b", null, "✓ " + sessionLine(s)), el("span", null, s.structure));
    main.onclick = () => detailDialog(s);
    box.append(main, el("p", "hint", "Après la séance, le coach te demandera ton ressenti une fois l'activité importée."));
  }
  const redo = el("button", "link", "Changer d'avis");
  redo.type = "button";
  redo.onclick = () => { todayData.reco = null; drawToday(); };
  box.append(redo);
}

function detailDialog(s) {
  const lines = [{ key: "st", type: "note", label: s.structure }];
  const facts = [s.minutes ? mins(s.minutes) : null, s.elevation_m ? `${Math.round(s.elevation_m)} m D+` : null,
    s.where === "interieur" ? "en intérieur" : s.where === "exterieur" ? "dehors" : null,
    s.intensity ? `intensité ${s.intensity}` : null].filter(Boolean);
  if (facts.length) lines.push({ key: "f", type: "note", label: facts.join(" · ") });
  if (s.zones?.length) lines.push({ key: "z", type: "note", label: "Sollicite: " + s.zones.join(", ").replaceAll("_", " ") });
  if (s.equipment?.length) lines.push({ key: "m", type: "note", label: "Matériel: " + s.equipment.join(", ").replaceAll("_", " ") });
  ask({ title: s.name, fields: lines, submit: "OK", onSubmit: async () => {} });
}

function drawFeedback(box, due) {
  const fb = { rpe: null, pain: null };
  const act = due.activity;
  box.append(el("p", null, `Comment s'est passée ta séance (${act.name || sessionLine(due.session)}, ${hm(act.duration_s)}) ?`));
  const draw = () => {
    box.querySelectorAll(".fb").forEach((n) => n.remove());
    const w = el("div", "fb");
    w.append(el("p", "hint", "Effort ressenti (1 très facile, 10 maximal)"),
      chipRow([1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((v) => ({ value: v, label: String(v) })), fb.rpe, (v) => { fb.rpe = v; draw(); }, "Effort ressenti"),
      el("p", "hint", "Une douleur ?"),
      chipRow([{ value: null, label: "Aucune" }, ...Object.entries(PAIN_UI).map(([value, label]) => ({ value, label }))],
        fb.pain, (v) => { fb.pain = v; draw(); }, "Douleur après la séance"));
    const send = el("button", "primary today-go", "Enregistrer");
    send.type = "button";
    send.disabled = !fb.rpe;
    send.onclick = async () => {
      try {
        const res = await api(`/api/coach/today/${due.id}/feedback`, jsonSend("POST", { rpe: fb.rpe, pain_zone: fb.pain }));
        todayData.feedback_due = res.feedback_due;
      } catch (err) {
        return notice(err.message);
      }
      drawToday();
    };
    w.append(send);
    box.append(w);
  };
  draw();
}

// ---------- Nutrition tied to training (brique 4) ----------
// The figures come from server/coach/nutrition.py; they are estimates, said as such.
function renderCoachNutri(t) {
  const line = $("planned-line");
  const show = t && !t.hide_numbers && t.planned_kcal >= 100; // a change under 100 kcal isn't shown
  line.hidden = !show;
  if (show) {
    const what = (t.planned || []).map((s) => `${mins(s.minutes)} de ${s.sport === "mtb" ? "vélo" : s.sport === "trail" ? "course" : s.sport}`).join(", ");
    line.textContent = `dont +${fmt(t.planned_kcal)} kcal séance prévue${what ? ` (${what})` : ""}, estimation`;
  }
  const box = $("coach-nutri");
  const lines = t ? [...(t.messages || []), ...(t.reasons || [])] : [];
  box.hidden = !lines.length;
  box.innerHTML = "";
  if (!lines.length) return;
  box.append(el("div", "card-label", "🍽️ Coach nutrition"));
  for (const m of lines) box.append(el("p", null, m));
}

async function renderNutritionSettings() {
  const box = $("coach-nutrition");
  let p;
  try {
    p = await api("/api/coach/nutrition/profile");
  } catch (err) {
    box.textContent = err.message;
    return;
  }
  box.innerHTML = "";
  box.append(el("p", "hint", "Avec le coach, l'objectif du jour inclut la séance prévue (estimation) et le déficit est limité " +
    "à 500 kcal ou 15 % de ta dépense, sans déficit la veille et le jour d'une séance clé ou longue, en affûtage et la semaine de l'épreuve."));
  const health = [p.pregnant && "grossesse", p.eating_disorder && "trouble alimentaire", p.diabetes && "diabète ou traitement de la glycémie"].filter(Boolean);
  box.append(el("p", null, health.length ? `Santé: ${health.join(", ")}.` : "Aucune information de santé enregistrée."));
  const row = el("div", "ce-actions");
  const b = (text, fn) => { const x = el("button", "link", text); x.type = "button"; x.onclick = fn; row.append(x); };
  b("Modifier", () => nutritionDialog(p));
  b("Exporter mes données", exportNutrition);
  b("Supprimer mes données nutrition", async () => {
    if (!(await confirmBox("Supprimer tes informations de santé et l'historique des objectifs du coach ?", { title: "Supprimer" }))) return;
    await api("/api/coach/nutrition", { method: "DELETE" });
    renderNutritionSettings();
    if (tab === "day") loadDay();
  });
  box.append(row);
}

function nutritionDialog(p) {
  const yesNo = [{ value: true, label: "Oui" }, { value: false, label: "Non" }];
  const fields = [];
  if (me.energy_source === "none") {
    fields.push({ key: "fixed_excludes_sport", type: "choice", label: "Ton objectif fixe exclut-il le sport ? (Oui: le coach ajoute la séance prévue)", value: p.fixed_excludes_sport, options: yesNo });
  }
  fields.push({ key: "n", type: "note", label: "Ces informations de santé servent uniquement à retirer les déficits ou les consignes de glucides. Elles restent sur ce serveur, tu peux les exporter ou les supprimer." },
    { key: "consent", type: "choice", label: "J'accepte que le coach enregistre ces informations", value: !!p.consent_at, options: yesNo },
    { key: "pregnant", type: "choice", label: "Grossesse", value: p.pregnant, options: yesNo },
    { key: "eating_disorder", type: "choice", label: "Trouble alimentaire (actuel ou passé)", value: p.eating_disorder, options: yesNo },
    { key: "diabetes", type: "choice", label: "Diabète ou traitement qui agit sur la glycémie", value: p.diabetes, options: yesNo });
  ask({
    title: "Nutrition et santé", fields, submit: "Enregistrer",
    onChange: (ui) => { for (const k of ["pregnant", "eating_disorder", "diabetes"]) ui[k].label.hidden = !ui.consent.get(); },
    onSubmit: async (v) => {
      await api("/api/coach/nutrition/profile", jsonPut({ fixed_excludes_sport: p.fixed_excludes_sport, ...v,
        pregnant: v.consent && v.pregnant, eating_disorder: v.consent && v.eating_disorder, diabetes: v.consent && v.diabetes }));
      renderNutritionSettings();
    },
  });
}

async function exportNutrition() {
  const data = await api("/api/coach/nutrition/export");
  const a = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })),
    download: "kcal-coach-nutrition.json",
  });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function fuelDialog(ev) {
  let f;
  try {
    f = await api(`/api/coach/events/${ev.id}/fuel`);
  } catch (err) {
    return notice(err.message);
  }
  const fields = [];
  const head = f.carbs_ok
    ? (f.carbs_gh ? `Pendant l'épreuve: ${f.text}, soit ${fmt(f.carbs_total_g)} g de glucides au total.` : "Effort court: pas de glucides nécessaires pendant.")
    : "Glucides: vois avec ton médecin (diabète ou traitement de la glycémie).";
  fields.push({ key: "h", type: "note", label: `${head} Eau: ${fmt(f.water_ml_h)} ml par heure (${frNum(f.water_total_ml / 1000)} l), à ajuster à la soif: ne bois pas au-delà.` });
  if (f.legs.length > 1) {
    fields.push({ key: "legs", type: "note", label: "Entre les ravitaillements: " + f.legs.map((l) =>
      `${mins(l.from_min)} → ${mins(l.to_min)}: ${f.carbs_gh ? `${l.carbs_g} g, ` : ""}${fmt(l.water_ml)} ml`).join(" · ") });
  } else if (f.carbs_gh) {
    fields.push({ key: "sl", type: "note", label: `Toutes les 30 min: environ ${f.slices[0].carbs_g} g de glucides et ${fmt(f.slices[0].water_ml)} ml d'eau.` });
  }
  fields.push({ key: "t", type: "note", label: `Testé sur ${f.tests.length} sortie${f.tests.length > 1 ? "s" : ""} longue${f.tests.length > 1 ? "s" : ""} sur ${f.tests_needed}. Le jour J, rien de nouveau.` },
    { key: "duration", type: "number", label: `Durée estimée${f.duration_set ? "" : " (d'après ton niveau)"}`, unit: "min", min: 30, max: 2880, step: 1, value: Math.round(f.duration_s / 60) },
    { key: "water", type: "number", label: "Eau par heure (400 à 800, selon la chaleur et ta soif)", unit: "ml", min: 400, max: 800, step: 50, value: f.water_ml_h },
    { key: "aid", type: "text", label: "Ravitaillements connus, en minutes depuis le départ (ex. 60, 150)", value: f.aid_min.length ? f.aid_min.join(", ") : "aucun" });
  const untested = f.long_outings.filter((a) => !f.tests.includes(a.id));
  if (untested.length) {
    fields.push({ key: "test", type: "choice", label: "J'ai testé ce plan sur:", value: null,
      options: [{ value: null, label: "Rien" }, ...untested.slice(0, 3).map((a) => ({ value: a.id, label: `${dayMonth(a.start.slice(0, 10))} · ${hm(a.duration_s)}` }))] });
  }
  ask({
    title: `🍌 Ravitaillement · ${ev.name}`, fields, submit: "Enregistrer",
    onSubmit: async (v) => {
      const aid = (v.aid.match(/\d+/g) || []).map(Number);
      const dur = Math.round(v.duration) === Math.round(f.estimated_s / 60) && !f.duration_set ? null : Math.round(v.duration);
      await api(`/api/coach/events/${ev.id}/fuel`, jsonPut({ duration_min: dur, water_ml_h: Math.round(v.water / 50) * 50, aid_min: aid }));
      if (v.test) await api(`/api/coach/events/${ev.id}/fuel/tests`, jsonSend("POST", { activity_id: v.test }));
    },
  });
}
