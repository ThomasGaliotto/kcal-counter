// Coach tab (docs/coach): training history imported from Strava. Uses app.js helpers ($, api, fmt, plural, notice).
const SPORT_LABEL = { trail: "🏃 Course et trail", mtb: "🚵 Vélo et VTT", autre: "💪 Autres" };
const SHOWN = 20; // latest activities listed

const hm = (s) => {
  const m = Math.round(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`;
};
const sinceText = (iso) => new Date(iso).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

async function renderCoach() {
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
