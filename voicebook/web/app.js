const $ = (s) => document.querySelector(s);

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 3500);
}

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
}

const btn = (text, onclick, className = "") => el("button", { textContent: text, className, onclick: async (ev) => {
  ev.preventDefault();
  try { await onclick(); } catch (e) { toast(e.message); }
} });
const fmtTime = (s) => s == null ? "?" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
let previewAudio = null;
function preview(url) {
  if (previewAudio) previewAudio.pause();
  previewAudio = new Audio(url + "?t=" + Date.now());
  previewAudio.play().catch(() => toast("Audio nicht verfügbar"));
}

// Tabs
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => {
  document.querySelectorAll("nav button, .tab").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); $("#tab-" + b.dataset.tab).classList.add("active");
  if (b.dataset.tab === "system") loadStatus();
  if (b.dataset.tab === "audio") loadAudio();
});

// --- Emotionen -------------------------------------------------------------
let emotions = [];
let voices = [];
const emoLabel = (id) => { const e = emotions.find((x) => x.id === id); return e ? `${e.emoji} ${e.label}` : id; };
const EMO_GROUPS = [["Grund (automatisch erkannt)", (e) => e.auto], ["Fein", (e) => !e.auto && !e.custom],
  ["Eigene", (e) => e.custom]];
function fillEmotions(s) {
  for (const [label, test] of EMO_GROUPS) {
    const list = emotions.filter(test);
    if (!list.length) continue;
    const g = el("optgroup", { label });
    for (const e of list) g.append(el("option", { value: e.id, textContent: `${e.emoji} ${e.label}` }));
    s.append(g);
  }
}
const emoSelect = (value, withAuto) => {
  const s = el("select");
  if (withAuto) s.append(el("option", { value: "", textContent: "automatisch" }));
  fillEmotions(s);
  s.value = value ?? ""; return s;
};

async function loadEmotions() {
  emotions = await api("GET", "/api/emotions");
  const ps = $("#phrase-emotion"); const keep = ps.value || "neutral";
  ps.replaceChildren(); fillEmotions(ps); ps.value = keep;
  const fb = $("#emotion-fallback"); fb.replaceChildren();
  for (const e of emotions.filter((e) => e.auto))
    fb.append(el("option", { value: e.id, textContent: `Ersatz: ${e.emoji} ${e.label}` }));
  const ul = $("#emotion-list"); ul.replaceChildren();
  for (const e of emotions) {
    const kind = e.auto ? "automatisch erkannt" : `manuell · Ersatz: ${emoLabel(e.fallback)}`;
    const li = el("li", {}, el("span", { className: "grow", textContent: `${e.emoji} ${e.label}` }),
      el("span", { className: "badge", textContent: kind }));
    if (e.custom) li.append(btn("Löschen", async () => { await api("DELETE", `/api/emotions/${e.id}`); loadAll(true); }, "danger"));
    ul.append(li);
  }
}

$("#emotion-form").onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    await api("POST", "/api/emotions", { label: $("#emotion-label").value,
      emoji: $("#emotion-emoji").value, fallback: $("#emotion-fallback").value });
    $("#emotion-label").value = ""; $("#emotion-emoji").value = ""; loadAll(true);
  } catch (e) { toast(e.message); }
};

// --- Stimmen ---------------------------------------------------------------
const openVoices = new Set();

async function loadVoices() {
  voices = await api("GET", "/api/voices");
  const ul = $("#voice-list"); ul.replaceChildren();
  if (!voices.length) ul.append(el("li", { className: "hint" }, "Noch keine Stimmen. Unter „Aufnahme“ Discord mitschneiden."));
  for (const v of voices) {
    const name = el("input", { value: v.name, className: "grow" });
    name.onchange = async () => { await api("PATCH", `/api/voices/${v.id}`, { name: name.value }); loadAll(); };
    const confirm = btn(v.status === "confirmed" ? "Bestätigt" : "Bestätigen",
      async () => { await api("PATCH", `/api/voices/${v.id}`, { status: "confirmed" }); loadAll(); }, "ok");
    confirm.disabled = v.status === "confirmed";
    const del = btn("Löschen", async () => {
      if (!confirmDialog(`Stimme „${v.name}“ mit allen Clips löschen?`)) return;
      await api("DELETE", `/api/voices/${v.id}`); loadAll();
    }, "danger");
    const merge = el("select", { title: "Mit anderer Stimme zusammenführen" });
    merge.append(el("option", { value: "", textContent: "Zusammenführen mit…" }));
    for (const o of voices) if (o.id !== v.id) merge.append(el("option", { value: o.id, textContent: o.name }));
    merge.onchange = async () => {
      if (!merge.value) return;
      await api("POST", `/api/voices/${v.id}/merge`, { source: merge.value }); toast("Zusammengeführt"); loadAll();
    };
    const badge = el("span", { className: "badge " + v.status, textContent: v.status === "confirmed" ? "bestätigt" : "erkannt" });
    const src = v.source === "discord" ? "" : el("span", { className: "badge ingame", textContent: v.source === "ingame" ? "🎮 Ingame" : "🎮 + Discord",
      title: "Clips stammen aus Spiel-Aufnahmen. Vertonungen werden an den Klang der Vorlage angeglichen." });
    const emo = Object.entries(v.emotions).map(([k, n]) => `${emoLabel(k).split(" ")[0]} ${n}`).join("  ");
    const toggle = el("button", { className: "ghost", textContent: `${v.clips.length} Clips  ${emo}` });
    const clips = el("ul", { className: "clips" + (openVoices.has(v.id) ? " open" : "") });
    toggle.onclick = () => { clips.classList.toggle("open");
      clips.classList.contains("open") ? openVoices.add(v.id) : openVoices.delete(v.id); };
    v.clips.forEach((c, i) => {
      const sel = emoSelect(c.emotion, true);
      sel.onchange = async () => { await api("PATCH", `/api/voices/${v.id}/clips/${i}`, { emotion: sel.value || null }); loadAll(); };
      const auto = c.emotion_auto ? `erkannt: ${emoLabel(c.emotion_auto)} (${Math.round((c.emotion_score || 0) * 100)} %)` : "";
      clips.append(el("li", {}, btn("▶", () => preview(`/api/voices/${v.id}/clips/${i}/audio`), "ghost"),
        el("span", { className: "grow", textContent: `${(c.end - c.start).toFixed(1)} s  ${c.text || "(kein Text)"}` }),
        el("span", { className: "hint", textContent: auto }), sel,
        btn("✕", async () => { await api("DELETE", `/api/voices/${v.id}/clips/${i}`); loadAll(); }, "ghost")));
    });
    ul.append(el("li", {}, name, badge, src, toggle, merge, confirm, del, clips));
  }
  const sel = $("#phrase-voice"); const keep = sel.value;
  sel.replaceChildren(el("option", { value: "", textContent: "Stimme wählen" }));
  for (const v of voices.filter((v) => v.status === "confirmed"))
    sel.append(el("option", { value: v.id, textContent: v.name }));
  sel.value = keep;
}
const confirmDialog = (msg) => window.confirm(msg);

$("#btn-demo").onclick = async () => { await api("POST", "/api/voices/demo"); loadAll(); };

// --- Tastenkombis ------------------------------------------------------------
const MOD_CODES = ["ControlLeft", "ControlRight", "AltLeft", "AltRight", "ShiftLeft", "ShiftRight", "MetaLeft", "MetaRight"];
const pretty = (k) => (k || "").replace("Ctrl", "Strg").replace(/\+/g, " + ");

function recordHotkey(f, current, save) {
  f.readOnly = true; f.value = pretty(current());
  f.onfocus = () => { f.classList.add("rec"); f.value = "Kombi drücken…"; };
  f.onblur = () => { f.classList.remove("rec"); f.value = pretty(current()); };
  f.onkeydown = async (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    if (ev.code === "Escape") return f.blur();
    const mods = [ev.ctrlKey && "Ctrl", ev.altKey && "Alt", ev.shiftKey && "Shift", ev.metaKey && "Win"].filter(Boolean);
    if (!mods.length && ["Backspace", "Delete"].includes(ev.code)) { await save(null); return f.blur(); }
    if (MOD_CODES.includes(ev.code)) { f.value = pretty(mods.join("+")) + " + …"; return; }
    await save([...mods, ev.code].join("+")); f.blur();
  };
  f.onkeyup = (ev) => ev.preventDefault();
}

function hotkeyField(p) {
  const f = el("input", { className: "hotkey", placeholder: "Kombi festlegen" });
  recordHotkey(f, () => p.hotkey, async (combo) => {
    try {
      const r = await api("PATCH", `/api/phrases/${p.id}`, { hotkey: combo });
      p.hotkey = r.hotkey; if (combo) toast(`Belegt: ${pretty(r.hotkey)}`);
    } catch (e) { toast(e.message); }
  });
  return f;
}

// --- Sätze -----------------------------------------------------------------
async function loadPhrases() {
  const list = await api("GET", "/api/phrases");
  const ul = $("#phrase-list"); ul.replaceChildren();
  if (!list.length) ul.append(el("li", { className: "hint" }, "Noch keine Sätze."));
  for (const p of list) {
    const voice = voices.find((v) => v.id === p.voice_id);
    const vsel = el("select");
    vsel.append(el("option", { value: "", textContent: "Stimme wählen" }));
    for (const v of voices) vsel.append(el("option", { value: v.id, textContent: v.name }));
    vsel.value = p.voice_id || "";
    vsel.onchange = async () => { await api("PATCH", `/api/phrases/${p.id}`, { voice_id: vsel.value || null }); loadPhrases(); };
    const emo = emoSelect(p.emotion || "neutral", false);
    const warn = el("span", { className: "warn" });
    const checkRef = async () => {
      if (!voice) return;
      const r = await api("GET", `/api/phrases/${p.id}/reference`);
      warn.textContent = r.clip_index === null ? "Stimme hat noch keine Clips"
        : r.exact ? "" : `kein ${emoLabel(p.emotion)}-Clip, nutzt ${emoLabel(r.emotion)}`;
    };
    emo.onchange = async () => { await api("PATCH", `/api/phrases/${p.id}`, { emotion: emo.value }); p.emotion = emo.value; loadPhrases(); };
    checkRef();
    const text = el("input", { value: p.text, className: "grow" });
    text.onchange = async () => { await api("PATCH", `/api/phrases/${p.id}`, { text: text.value }); loadPhrases(); };
    const state = !p.file ? el("span", { className: "stale", textContent: "nicht vertont" })
      : p.stale ? el("span", { className: "stale", textContent: "geändert, neu vertonen" }) : el("span");
    const render = btn(p.file ? "Neu vertonen" : "Vertonen", async () => {
      await api("POST", `/api/phrases/${p.id}/render`); toast("Wird vertont…"); pollJobs();
    });
    const listen = btn("▶ Anhören", () => preview(`/api/phrases/${p.id}/audio`), "ghost");
    const target = mode === "ingame" ? "im Spiel" : "in Discord";
    const play = btn(mode === "ingame" ? "Ins Spiel" : "In Discord", async () => { const r = await api("POST", `/api/phrases/${p.id}/play`);
      toast(r.playing ? `Spielt ${target}` : "Gestoppt"); }, "ghost");
    if (p.rendered && p.rendered.fx) listen.title = "Klang an die Vorlage angeglichen";
    listen.disabled = play.disabled = !p.file;
    ul.append(el("li", {}, text, vsel, emo, hotkeyField(p), render, listen, play,
      btn("Löschen", async () => { await api("DELETE", `/api/phrases/${p.id}`); loadPhrases(); }, "danger"),
      el("div", { style: "flex-basis:100%;display:flex;gap:1rem" }, state, warn)));
  }
}

$("#phrase-form").onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    await api("POST", "/api/phrases", { text: $("#phrase-text").value,
      voice_id: $("#phrase-voice").value || null, emotion: $("#phrase-emotion").value });
    $("#phrase-text").value = ""; loadPhrases();
  } catch (e) { toast(e.message); }
};

// --- Aufnahme, Aufnahmen, Aufgaben -----------------------------------------
let capturing = false;
async function loadCapture() {
  const s = await api("GET", "/api/capture");
  capturing = s.running;
  const b = $("#btn-rec");
  const ingame = s.mode === "ingame";
  b.textContent = s.running ? "Mitschnitt stoppen" : ingame ? "Spiel-Mitschnitt starten" : "Discord-Mitschnitt starten";
  b.classList.toggle("rec", s.running);
  const found = ingame ? (!s.game ? "kein Spiel gewählt" : s.game_pids.length ? `${s.game} gefunden` : `${s.game} läuft nicht`)
    : s.discord_pids.length ? "Discord gefunden" : "Discord läuft nicht";
  $("#rec-info").textContent = s.running ? `läuft · ${s.target || ""} · ${fmtTime(s.seconds)}`
    : !s.supported ? s.problem || "auf diesem System nicht möglich" : found;
  $("#rec-level").style.width = `${Math.min(100, s.level * 100)}%`;
}
$("#btn-rec").onclick = async () => {
  try {
    if (capturing) {
      const r = await api("POST", "/api/capture/stop");
      toast(r.saved ? (r.job ? "Gespeichert, wird ausgewertet" : "Gespeichert") : "Nichts aufgenommen");
      loadRecordings(); pollJobs();
    } else await api("POST", "/api/capture/start");
  } catch (e) { toast(e.message); }
  loadCapture();
};

async function loadRecordings() {
  const list = await api("GET", "/api/recordings");
  const ul = $("#rec-list"); ul.replaceChildren();
  if (!list.length) ul.append(el("li", { className: "hint" }, "Noch keine Aufnahmen."));
  for (const r of list) {
    const nsel = el("select", { title: "Weißt du, wie viele Leute sprechen, stell die Zahl ein: Dann teilt Voicebook genau in so viele Stimmen auf. Automatisch nutzt die Trennschärfe aus den Einstellungen." });
    nsel.append(el("option", { value: "", textContent: "Sprecher: automatisch" }));
    for (let k = 1; k <= 10; k++) nsel.append(el("option", { value: k, textContent: `${k} Sprecher` }));
    ul.append(el("li", {}, btn("▶", () => preview(`/api/recordings/${encodeURIComponent(r.name)}/audio`), "ghost"),
      el("span", { className: "grow", textContent: r.name }),
      r.ingame ? el("span", { className: "badge ingame", textContent: "🎮" }) : "",
      r.separated ? btn("▶ Stimmen", () => preview(`/api/recordings/${encodeURIComponent(r.name)}/voices_audio`), "ghost") : "",
      el("span", { className: "badge", textContent: `${fmtTime(r.seconds)} · ${r.mb} MB${r.analyzed ? " · ausgewertet" : ""}` }),
      nsel,
      btn(r.analyzed ? "Neu auswerten" : "Auswerten", async () => {
        const n = parseInt(nsel.value) || null;
        await api("POST", `/api/recordings/${encodeURIComponent(r.name)}/analyze`, n ? { n_speakers: n } : {}); pollJobs(); }),
      btn("Löschen", async () => {
        if (!confirmDialog(`Aufnahme ${r.name} löschen? Clips bleiben erhalten.`)) return;
        await api("DELETE", `/api/recordings/${encodeURIComponent(r.name)}`); loadRecordings(); }, "danger")));
  }
}

let jobTimer = null;
const seenDone = new Set();
async function pollJobs() {
  const jobs = await api("GET", "/api/jobs");
  const ul = $("#job-list"); ul.replaceChildren();
  const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
  for (const j of jobs.slice(0, 8)) {
    const txt = j.status === "error" ? `Fehler: ${j.error}` : j.message;
    ul.append(el("li", {}, el("span", { className: "grow", textContent: j.title }),
      el("span", { className: "badge" + (j.status === "done" ? " confirmed" : ""), textContent: txt }),
      el("div", { className: "progress" }, el("div", { style: `width:${Math.round(j.progress * 100)}%` }))));
    if ((j.status === "done" || j.status === "error") && !seenDone.has(j.id)) {
      if (seenDone.size || jobTimer) {
        toast(`${j.title}: ${txt}`);
        loadAll(); loadRecordings();
      }
      seenDone.add(j.id);
    }
  }
  if (!jobs.length) ul.append(el("li", { className: "hint" }, "Keine."));
  updateQueue(jobs);
  clearTimeout(jobTimer);
  jobTimer = active.length ? setTimeout(pollJobs, 1000) : null;
}

// --- Warteschlange (Popup unten rechts) ---------------------------------------
// Der Server liefert je Aufgabe eine Schätzung (estimate_s, aus Textlänge und bisherigen
// Vertonungszeiten), die bisherige Laufzeit (elapsed_s) und die Wartezeit bis zum Start (wait_s).
// Dazwischen rechnet die Seite selbst weiter, damit der Balken flüssig läuft.
const queue = { jobs: [], at: 0, finished: new Map(), rows: new Map(), tick: null };
const isActive = (j) => j.status === "queued" || j.status === "running";
const fmtDur = (s) => s < 60 ? `${Math.max(1, Math.round(s))} s`
  : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")} min`;
// Bis 90 % linear nach Schätzung, danach langsam gegen 99 %, falls es länger dauert
const estFraction = (elapsed, est) => { const e = elapsed / Math.max(est, 0.1);
  return e < 0.9 ? e : 0.9 + 0.09 * (1 - Math.exp(-(e - 0.9) * 4)); };
const queueText = (j) => (j.kind === "render" ? "🔊 " : "🎙 ") + j.title.replace(/^Vertonen: /, "");

function updateQueue(jobs) {
  const now = Date.now();
  const before = new Set(queue.jobs.map((j) => j.id));
  for (const j of jobs)
    if (!isActive(j) && before.has(j.id)) queue.finished.set(j.id, { ...j, until: now + (j.status === "error" ? 8000 : 4000) });
  queue.jobs = jobs.filter(isActive).sort((a, b) => a.created - b.created);
  queue.at = now;
  drawQueue();
}

function drawQueue() {
  const now = Date.now(); const dt = (now - queue.at) / 1000;
  for (const [id, f] of queue.finished) if (f.until < now) queue.finished.delete(id);
  const items = [...queue.finished.values(), ...queue.jobs];
  const box = $("#queue"); const ul = $("#queue-list");
  box.classList.toggle("hidden", !items.length);
  document.body.classList.toggle("queue-open", !!items.length);
  let total = 0;
  const keep = new Set();
  for (const j of items) {
    keep.add(j.id);
    let row = queue.rows.get(j.id);
    if (!row) {
      row = { li: el("li"), text: el("div", { className: "q-text" }), state: el("span"), eta: el("span"),
        bar: el("div") };
      row.li.append(row.text, el("div", { className: "q-info" }, row.state, row.eta), el("div", { className: "q-bar" }, row.bar));
      queue.rows.set(j.id, row);
    }
    row.text.textContent = queueText(j); row.text.title = j.title;
    let frac = 0; let state = ""; let eta = "";
    if (j.status === "done") { frac = 1; state = "fertig ✓"; }
    else if (j.status === "error") { frac = 1; state = `Fehler: ${j.error || ""}`; }
    else if (j.status === "running") {
      const elapsed = j.elapsed_s + dt; const left = j.estimate_s - elapsed;
      frac = estFraction(elapsed, j.estimate_s);
      if (j.kind !== "render") frac = Math.max(frac, j.progress);
      state = j.kind === "render" ? (j.meta && j.meta.cold && elapsed < j.estimate_s * 0.7 ? "lädt KI-Modell…" : "vertont…") : j.message;
      eta = left > 0.5 ? `noch ~${fmtDur(left)}` : "gleich fertig…";
      total = Math.max(total, left);
    } else {
      const wait = Math.max(0, j.wait_s - dt);
      state = "wartet"; eta = `Start in ~${fmtDur(wait)} · dauert ~${fmtDur(j.estimate_s)}`;
      total = Math.max(total, wait + j.estimate_s);
    }
    row.li.className = j.status; row.state.textContent = state; row.eta.textContent = eta;
    row.bar.style.width = `${Math.round(Math.min(1, frac) * 1000) / 10}%`;
    ul.append(row.li);  // hängt in Reihenfolge an (verschiebt vorhandene Zeilen)
  }
  for (const [id, row] of queue.rows) if (!keep.has(id)) { row.li.remove(); queue.rows.delete(id); }
  const n = queue.jobs.length;
  const what = queue.jobs.every((j) => j.kind === "render") ? (n === 1 ? "Satz" : "Sätze") : (n === 1 ? "Aufgabe" : "Aufgaben");
  $("#queue-title").textContent = n ? `Warteschlange · ${n} ${what}${total > 0.5 ? ` · ~${fmtDur(total)}` : ""}`
    : "Warteschlange · fertig";
  if (items.length && !queue.tick) queue.tick = setInterval(drawQueue, 250);
  if (!items.length && queue.tick) { clearInterval(queue.tick); queue.tick = null; }
}
$("#queue").classList.toggle("folded", localStorage.getItem("queueFolded") === "1");
$("#queue-fold").textContent = localStorage.getItem("queueFolded") === "1" ? "+" : "–";
$("#queue-head").onclick = () => {
  const folded = $("#queue").classList.toggle("folded");
  localStorage.setItem("queueFolded", folded ? "1" : "0"); $("#queue-fold").textContent = folded ? "+" : "–";
};

// --- Ausgabe / Einstellungen -------------------------------------------------
let cfg = {};
async function loadAudio() {
  cfg = await api("GET", "/api/settings");
  const f = $("#audio-form");
  let devs = { inputs: [], outputs: [], cable: null };
  try { devs = await api("GET", "/api/audio/devices"); } catch (e) { toast(e.message); }
  const fill = (name, list, empty) => {
    const s = f.elements[name]; s.replaceChildren(el("option", { value: "", textContent: empty }));
    for (const d of list) s.append(el("option", { value: d, textContent: d }));
    s.value = cfg[name] || "";
  };
  fill("mic_device", devs.inputs, "System-Standard");
  fill("output_device", devs.outputs, devs.cable ? `automatisch (${devs.cable})` : "automatisch (kein Kabel gefunden!)");
  fill("monitor_device", devs.outputs, "nicht mithören");
  fill("ingame_output_device", devs.outputs, "wie Discord");
  for (const k of ["mic_gain", "clip_gain", "monitor_gain", "speaker_threshold", "language", "tts_model", "gpu_idle_unload_s",
    "voice_fx", "separation_model"])
    f.elements[k].value = cfg[k];
  f.elements.router_autostart.value = String(cfg.router_autostart);
  f.elements.auto_analyze.value = String(cfg.auto_analyze);
  recordHotkey(f.elements.stop_hotkey, () => cfg.stop_hotkey, async (combo) => {
    try { cfg = await api("PUT", "/api/settings", { stop_hotkey: combo }); toast("Stopp-Kombi gespeichert"); }
    catch (e) { toast(e.message); }
  });
  loadRouter();
}
$("#audio-form").onsubmit = async (ev) => {
  ev.preventDefault();
  const f = ev.target.elements;
  const data = {};
  for (const k of ["mic_device", "output_device", "monitor_device", "ingame_output_device", "language", "tts_model",
    "voice_fx", "separation_model"]) data[k] = f[k].value || null;
  for (const k of ["mic_gain", "clip_gain", "monitor_gain", "speaker_threshold", "gpu_idle_unload_s"]) data[k] = parseFloat(f[k].value);
  data.router_autostart = f.router_autostart.value === "true";
  data.auto_analyze = f.auto_analyze.value === "true";
  data.tts_model = data.tts_model || "auto";
  data.language = data.language || "German";
  data.voice_fx = data.voice_fx || "auto";
  data.separation_model = data.separation_model || "htdemucs";
  try { cfg = await api("PUT", "/api/settings", data); toast("Gespeichert"); loadRouter(); } catch (e) { toast(e.message); }
};

let routerOn = false;
function showKi(k) {
  const pill = $("#ki-pill");
  pill.textContent = !k.running ? "KI aus (GPU frei)" : k.busy ? "KI rechnet" : `KI geladen, frei in ${k.unload_in_s} s`;
  pill.className = "pill" + (k.running ? " on" : "");
  pill.style.cursor = k.running && !k.busy ? "pointer" : "";
}
$("#ki-pill").onclick = async () => {
  try { showKi(await api("POST", "/api/ki/unload")); toast("GPU freigegeben"); } catch (e) { toast(e.message); }
};

async function loadRouter() {
  const st = await api("GET", "/api/status");
  showKi(st.ki);
  document.body.classList.toggle("linux", st.platform === "linux");
  $("#hotkey-note").textContent = st.hotkeys.note || "";
  const s = st.router;
  routerOn = s.running;
  const pill = $("#router-pill");
  pill.textContent = s.running ? "Ausgabe an" : s.error ? "Ausgabe: Fehler" : "Ausgabe aus";
  pill.className = "pill" + (s.running ? " on" : s.error ? " err" : "");
  pill.title = s.error || "";
  $("#btn-router").textContent = s.running ? "Ausgabe stoppen" : "Ausgabe starten";
  $("#router-info").textContent = s.running && s.devices
    ? `${mode === "ingame" ? "🎮 " : ""}Mikro: ${s.devices.mic || "-"} → ${s.devices.output}${s.devices.monitor ? ` · Mithören: ${s.devices.monitor}` : ""}`
    : s.error || "";
}
$("#btn-router").onclick = async () => {
  try { await api("POST", routerOn ? "/api/audio/stop" : "/api/audio/start"); } catch (e) { toast(e.message); }
  loadRouter();
};
$("#btn-stopclips").onclick = () => api("POST", "/api/audio/stop_clips").catch((e) => toast(e.message));

async function loadStatus() {
  $("#status").textContent = JSON.stringify(await api("GET", "/api/status"), null, 2);
}

// --- Discord / Ingame ---------------------------------------------------------
let mode = "discord";
function showMode(m) {
  mode = m;
  document.body.classList.toggle("mode-ingame", m === "ingame");
  document.querySelectorAll("#mode-switch button").forEach((b) => b.classList.toggle("active", b.dataset.mode === m));
}
document.querySelectorAll("#mode-switch button").forEach((b) => b.onclick = async () => {
  if (capturing) return toast("Erst den laufenden Mitschnitt stoppen");
  try {
    const s = await api("PUT", "/api/settings", { mode: b.dataset.mode });
    showMode(s.mode);
    toast(s.mode === "ingame" ? "Ingame: Spiel-Audio aufnehmen, Soundboard in den Ingame-Voicechat" : "Discord-Modus");
    if (s.mode === "ingame") loadGameApps();
    loadCapture(); loadPhrases(); loadRouter();
  } catch (e) { toast(e.message); }
});

async function saveGame(exe) {
  try { const s = await api("PUT", "/api/settings", { game_process: exe || null }); $("#game-exe").value = s.game_process || ""; loadCapture(); }
  catch (e) { toast(e.message); }
}
async function loadGameApps() {
  const s = await api("GET", "/api/settings");
  $("#game-exe").value = s.game_process || "";
  $("#game-separate").checked = s.separate_game_audio !== false;
  let apps = [];
  try { apps = await api("GET", "/api/capture/apps"); } catch (e) { /* Liste ist nur eine Hilfe */ }
  const sel = $("#game-apps");
  sel.replaceChildren(el("option", { value: "", textContent: apps.length ? "Programm mit Ton wählen…" : "keine Programme mit Ton gefunden" }));
  for (const a of apps) sel.append(el("option", { value: a.exe, textContent: a.discord ? `${a.exe} (Discord)` : a.exe }));
  sel.value = apps.some((a) => a.exe === s.game_process) ? s.game_process : "";
  $("#game-list").replaceChildren(...apps.map((a) => el("option", { value: a.exe })));
}
$("#game-apps").onchange = () => { if ($("#game-apps").value) saveGame($("#game-apps").value); };
$("#game-exe").onchange = () => saveGame($("#game-exe").value.trim());
$("#btn-apps").onclick = () => loadGameApps();
$("#game-separate").onchange = async () => {
  try { await api("PUT", "/api/settings", { separate_game_audio: $("#game-separate").checked }); } catch (e) { toast(e.message); }
};

async function loadAll(reloadEmotions = false) {
  if (reloadEmotions || !emotions.length) await loadEmotions();
  await loadVoices(); await loadPhrases();
}

api("GET", "/api/status").then((s) => { $("#version").textContent = "v" + s.version; showMode(s.mode || "discord");
  if (s.mode === "ingame") loadGameApps(); loadPhrases(); });
loadAll(); loadCapture(); loadRecordings(); pollJobs(); loadRouter();
setInterval(() => { if (capturing || document.querySelector("#tab-capture.active")) loadCapture(); }, 1000);
setInterval(loadRouter, 3000);
