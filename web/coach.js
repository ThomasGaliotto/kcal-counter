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

$("coach-availability").onclick = () => ask({
  title: "⏱️ Disponibilités",
  fields: [
    { key: "note", type: "note", label: "Le temps que tu peux consacrer chaque semaine à chaque sport, au maximum. 0 si tu ne le pratiques pas." },
    { key: "trail", type: "number", label: "Course et trail", unit: "h / sem.", min: 0, max: 40, step: 0.5, value: coachAvail.trail ?? 0 },
    { key: "mtb", type: "number", label: "Vélo et VTT", unit: "h / sem.", min: 0, max: 40, step: 0.5, value: coachAvail.mtb ?? 0 },
  ],
  submit: "Enregistrer",
  onSubmit: async ({ trail, mtb }) => {
    await api("/api/coach/availability", jsonPut({ trail: trail || null, mtb: mtb || null }));
    renderCoachLevel();
    renderCoachEvents();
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
    row.querySelector("span").textContent = when;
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
