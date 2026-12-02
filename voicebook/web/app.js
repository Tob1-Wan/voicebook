const $ = (s) => document.querySelector(s);

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 3000);
}

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
}

// Tabs
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => {
  document.querySelectorAll("nav button, .tab").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); $("#tab-" + b.dataset.tab).classList.add("active");
});

let voices = [];

let emotions = [];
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
    if (e.custom) {
      const del = el("button", { className: "danger", textContent: "Löschen" });
      del.onclick = async () => { await api("DELETE", `/api/emotions/${e.id}`); loadAll(true); };
      li.append(del);
    }
    ul.append(li);
  }
}
const openVoices = new Set();

async function loadVoices() {
  voices = await api("GET", "/api/voices");
  const ul = $("#voice-list"); ul.replaceChildren();
  if (!voices.length) ul.append(el("li", { className: "hint" }, "Noch keine Stimmen erkannt."));
  for (const v of voices) {
    const name = el("input", { value: v.name, className: "grow" });
    name.onchange = async () => { await api("PATCH", `/api/voices/${v.id}`, { name: name.value }); loadAll(); };
    const confirm = el("button", { className: "ok", textContent: v.status === "confirmed" ? "Bestätigt" : "Bestätigen",
      disabled: v.status === "confirmed" });
    confirm.onclick = async () => { await api("PATCH", `/api/voices/${v.id}`, { status: "confirmed" }); loadAll(); };
    const del = el("button", { className: "danger", textContent: "Löschen" });
    del.onclick = async () => { await api("DELETE", `/api/voices/${v.id}`); loadAll(); };
    const badge = el("span", { className: "badge " + v.status,
      textContent: v.status === "confirmed" ? "bestätigt" : "erkannt" });
    const emo = Object.entries(v.emotions).map(([k, n]) => `${emoLabel(k).split(" ")[0]} ${n}`).join("  ");
    const toggle = el("button", { className: "ghost", textContent: `${v.clips.length} Clips  ${emo}` });
    const clips = el("ul", { className: "clips" + (openVoices.has(v.id) ? " open" : "") });
    toggle.onclick = () => { clips.classList.toggle("open");
      clips.classList.contains("open") ? openVoices.add(v.id) : openVoices.delete(v.id); };
    v.clips.forEach((c, i) => {
      const play = el("button", { className: "ghost", textContent: "▶" });
      play.onclick = () => new Audio(`/api/voices/${v.id}/clips/${i}/audio`).play().catch(() => toast("Audio fehlt"));
      const sel = emoSelect(c.emotion, true);
      sel.onchange = async () => { await api("PATCH", `/api/voices/${v.id}/clips/${i}`, { emotion: sel.value || null }); loadAll(); };
      const auto = c.emotion_auto ? `erkannt: ${emoLabel(c.emotion_auto)} (${Math.round((c.emotion_score || 0) * 100)} %)` : "";
      clips.append(el("li", {}, play,
        el("span", { className: "grow", textContent: `${(c.end - c.start).toFixed(1)} s  ${c.text || ""}` }),
        el("span", { className: "hint", textContent: auto }), sel));
    });
    ul.append(el("li", {}, name, badge, toggle, confirm, del, clips));
  }
  const sel = $("#phrase-voice"); const keep = sel.value;
  sel.replaceChildren(el("option", { value: "", textContent: "Stimme wählen" }));
  for (const v of voices.filter((v) => v.status === "confirmed"))
    sel.append(el("option", { value: v.id, textContent: v.name }));
  sel.value = keep;
}

// --- Tastenkombis -------------------------------------------------------
const MOD_CODES = ["ControlLeft", "ControlRight", "AltLeft", "AltRight", "ShiftLeft", "ShiftRight", "MetaLeft", "MetaRight"];
const pretty = (k) => (k || "").replace("Ctrl", "Strg").replace("Win", "Win").replace(/\+/g, " + ");

function hotkeyField(p) {
  const f = el("input", { className: "hotkey", readOnly: true, value: pretty(p.hotkey), placeholder: "Kombi festlegen" });
  const save = async (combo) => {
    try {
      const r = await api("PATCH", `/api/phrases/${p.id}`, { hotkey: combo });
      p.hotkey = r.hotkey; f.value = pretty(r.hotkey); if (combo) toast(`Belegt: ${pretty(r.hotkey)}`);
    } catch (e) { toast(e.message); f.value = pretty(p.hotkey); }
    f.blur();
  };
  f.onfocus = () => { f.classList.add("rec"); f.value = "Kombi drücken…"; };
  f.onblur = () => { f.classList.remove("rec"); f.value = pretty(p.hotkey); };
  f.onkeydown = (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    if (ev.code === "Escape") return f.blur();
    if (!ev.ctrlKey && !ev.altKey && !ev.shiftKey && !ev.metaKey && ["Backspace", "Delete"].includes(ev.code)) return save(null);
    const mods = [ev.ctrlKey && "Ctrl", ev.altKey && "Alt", ev.shiftKey && "Shift", ev.metaKey && "Win"].filter(Boolean);
    if (MOD_CODES.includes(ev.code)) { f.value = pretty(mods.join("+")) + " + …"; return; }
    save([...mods, ev.code].join("+"));
  };
  f.onkeyup = (ev) => ev.preventDefault();
  return f;
}

async function loadPhrases() {
  const list = await api("GET", "/api/phrases");
  const ul = $("#phrase-list"); ul.replaceChildren();
  if (!list.length) ul.append(el("li", { className: "hint" }, "Noch keine Sätze."));
  for (const p of list) {
    const voice = voices.find((v) => v.id === p.voice_id);
    const render = el("button", { textContent: "Vertonen" });
    render.onclick = () => api("POST", `/api/phrases/${p.id}/render`).catch((e) => toast(e.message));
    const emo = emoSelect(p.emotion || "neutral", false);
    const warn = el("span", { className: "warn" });
    const checkRef = async () => {
      if (!voice) return;
      const r = await api("GET", `/api/phrases/${p.id}/reference`);
      warn.textContent = r.clip_index === null ? "Stimme hat noch keine Clips"
        : r.exact ? "" : `kein ${emoLabel(p.emotion)}-Clip, nutzt ${emoLabel(r.emotion)}`;
    };
    emo.onchange = async () => { await api("PATCH", `/api/phrases/${p.id}`, { emotion: emo.value }); p.emotion = emo.value; checkRef(); };
    checkRef();
    const key = hotkeyField(p);
    const del = el("button", { className: "danger", textContent: "Löschen" });
    del.onclick = async () => { await api("DELETE", `/api/phrases/${p.id}`); loadPhrases(); };
    ul.append(el("li", {}, el("span", { className: "grow", textContent: p.text }),
      el("span", { className: "badge", textContent: voice ? voice.name : "keine Stimme" }), emo, warn, key, render, del));
  }
}

async function loadStatus() {
  $("#status").textContent = JSON.stringify(await api("GET", "/api/status"), null, 2);
}

async function loadAll(reloadEmotions = false) {
  if (reloadEmotions || !emotions.length) await loadEmotions();
  await loadVoices(); await loadPhrases();
}

$("#emotion-form").onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    await api("POST", "/api/emotions", { label: $("#emotion-label").value,
      emoji: $("#emotion-emoji").value, fallback: $("#emotion-fallback").value });
    $("#emotion-label").value = ""; $("#emotion-emoji").value = ""; loadAll(true);
  } catch (e) { toast(e.message); }
};

$("#btn-demo").onclick = async () => { await api("POST", "/api/voices/demo"); loadAll(); };
$("#btn-capture").onclick = () => api("POST", "/api/capture/start").catch((e) => toast(e.message));
$("#phrase-form").onsubmit = async (ev) => {
  ev.preventDefault();
  await api("POST", "/api/phrases", { text: $("#phrase-text").value,
    voice_id: $("#phrase-voice").value || null, emotion: $("#phrase-emotion").value });
  $("#phrase-text").value = ""; loadPhrases();
};

loadAll(); loadStatus();
