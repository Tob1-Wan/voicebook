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
      textContent: `${v.status === "confirmed" ? "bestätigt" : "erkannt"} · ${v.clips.length} Clips` });
    ul.append(el("li", {}, name, badge, confirm, del));
  }
  const sel = $("#phrase-voice"); sel.replaceChildren(el("option", { value: "", textContent: "Stimme wählen" }));
  for (const v of voices.filter((v) => v.status === "confirmed"))
    sel.append(el("option", { value: v.id, textContent: v.name }));
}

async function loadPhrases() {
  const list = await api("GET", "/api/phrases");
  const ul = $("#phrase-list"); ul.replaceChildren();
  if (!list.length) ul.append(el("li", { className: "hint" }, "Noch keine Sätze."));
  for (const p of list) {
    const voice = voices.find((v) => v.id === p.voice_id);
    const render = el("button", { textContent: "Vertonen" });
    render.onclick = () => api("POST", `/api/phrases/${p.id}/render`).catch((e) => toast(e.message));
    const key = el("input", { value: p.hotkey || "", placeholder: "Taste", style: "max-width:7rem;flex:0" });
    key.onkeydown = (ev) => { ev.preventDefault(); key.value = [ev.ctrlKey && "Ctrl", ev.altKey && "Alt", ev.shiftKey && "Shift", ev.code].filter(Boolean).join("+"); };
    key.onchange = key.onblur = () => api("PATCH", `/api/phrases/${p.id}`, { hotkey: key.value || null });
    const del = el("button", { className: "danger", textContent: "Löschen" });
    del.onclick = async () => { await api("DELETE", `/api/phrases/${p.id}`); loadPhrases(); };
    ul.append(el("li", {}, el("span", { className: "grow", textContent: p.text }),
      el("span", { className: "badge", textContent: voice ? voice.name : "keine Stimme" }), key, render, del));
  }
}

async function loadStatus() {
  $("#status").textContent = JSON.stringify(await api("GET", "/api/status"), null, 2);
}

async function loadAll() { await loadVoices(); await loadPhrases(); }

$("#btn-demo").onclick = async () => { await api("POST", "/api/voices/demo"); loadAll(); };
$("#btn-capture").onclick = () => api("POST", "/api/capture/start").catch((e) => toast(e.message));
$("#phrase-form").onsubmit = async (ev) => {
  ev.preventDefault();
  await api("POST", "/api/phrases", { text: $("#phrase-text").value, voice_id: $("#phrase-voice").value || null });
  $("#phrase-text").value = ""; loadPhrases();
};

loadAll(); loadStatus();
