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
      if (v.alternative) {
        const alt = card.querySelector(".ce-alt");
        const date = v.alternative.date && new Date(v.alternative.date + "T12:00:00").toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
        alt.textContent = `Alternative: une épreuve d'environ ${frNum(v.alternative.distance_km, 0)} km au même profil` +
          (date ? `, ou celle-ci à partir de ${date}.` : `. Avec tes disponibilités actuelles, même plus tard ce ne serait pas réaliste: il faudrait plus de temps par semaine.`) +
          " Tu peux garder cet objectif, le coach ne le bloque pas.";
        alt.hidden = false;
      }
    } else {
      card.querySelector(".ce-verdict").textContent = "Épreuve passée.";
    }
    if (ev.follow_up) renderFollowUp(card.querySelector(".ce-follow"), ev);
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
