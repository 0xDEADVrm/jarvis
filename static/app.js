"use strict";
const $ = (s) => document.querySelector(s);
const state = {
  token: localStorage.getItem("jarvis_token"),
  conv: null,
  busy: false,
  speak: localStorage.getItem("jarvis_speak") === "1",
  wake: false,
  images: [],
};

/* ---------------------------------------------------------------- api */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + state.token, ...(opts.headers || {}) },
  });
  if (res.status === 401) { lock(); throw new Error("unauthorized"); }
  if (!res.ok) throw new Error(await res.text());
  return res;
}

/* ---------------------------------------------------------------- auth */
function lock() { localStorage.removeItem("jarvis_token"); state.token = null; show(); }
function show() {
  $("#login").hidden = !!state.token;
  $("#app").hidden = !state.token;
  if (state.token) { loadConversations(); loadInfo(); }
}
const PROVIDER_NAMES = { claude: "Claude", ollama: "Local (free)" };
async function loadInfo() {
  try {
    const info = await (await api("/api/info")).json();
    state.providers = info.providers;
    state.provider = localStorage.getItem("jarvis_provider") || info.default;
    if (!info.providers.some((p) => p.name === state.provider)) state.provider = info.default;
    const pick = $("#provider-pick"); pick.innerHTML = "";
    for (const p of info.providers) {
      const o = document.createElement("option"); o.value = p.name; o.textContent = `${PROVIDER_NAMES[p.name] || p.name} · ${p.model}`;
      pick.append(o);
    }
    pick.value = state.provider; pick.hidden = info.providers.length < 2;
    paintModel();
  } catch {}
}
function paintModel(providerName) {
  const p = (state.providers || []).find((x) => x.name === (providerName || state.provider));
  $("#model-label").textContent = p ? `${PROVIDER_NAMES[p.name] || p.name} · ${p.model}` : "";
}
$("#provider-pick").onchange = (e) => { state.provider = e.target.value; localStorage.setItem("jarvis_provider", state.provider); if (!state.conv) paintModel(); };
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#login-error").textContent = "";
  const res = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: $("#password").value }) });
  if (!res.ok) { $("#login-error").textContent = "Access denied."; return; }
  state.token = (await res.json()).token;
  localStorage.setItem("jarvis_token", state.token);
  show();
});
$("#logout").onclick = lock;

/* ---------------------------------------------------------------- markdown (safe subset) */
function esc(s) { return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
    .replace(/(^|\W)_([^_\n]+)_(?=\W|$)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
}
function md(src) {
  const out = []; const parts = esc(src).split(/```/);
  parts.forEach((part, i) => {
    if (i % 2) { out.push("<pre><code>" + part.replace(/^[\w+-]*\n/, "") + "</code></pre>"); return; }
    let list = null; let para = [];
    const flush = () => { if (para.length) { out.push("<p>" + inline(para.join("<br>")) + "</p>"); para = []; } };
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    const lines = part.split("\n");
    for (let j = 0; j < lines.length; j++) {
      const line = lines[j]; let m;
      if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[j + 1] || "")) {
        flush(); close();
        const row = (l, t) => "<tr>" + l.trim().slice(1, -1).split("|").map((c) => `<${t}>${inline(c.trim())}</${t}>`).join("") + "</tr>";
        let html = "<table>" + row(line, "th"); j += 2;
        while (j < lines.length && /^\s*\|.*\|\s*$/.test(lines[j])) html += row(lines[j++], "td");
        j--; out.push(html + "</table>"); continue;
      }
      if ((m = line.match(/^(#{1,6})\s+(.*)/))) { flush(); close(); const n = Math.min(m[1].length + 1, 4); out.push(`<h${n}>${inline(m[2])}</h${n}>`); }
      else if ((m = line.match(/^\s*[-*•]\s+(.*)/))) { flush(); if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; } out.push("<li>" + inline(m[1]) + "</li>"); }
      else if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { flush(); if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; } out.push("<li>" + inline(m[1]) + "</li>"); }
      else if (!line.trim()) { flush(); close(); }
      else { close(); para.push(line); }
    }
    flush(); close();
  });
  return out.join("");
}

/* ---------------------------------------------------------------- conversations */
async function loadConversations() {
  const list = await (await api("/api/conversations")).json();
  const box = $("#conv-list"); box.innerHTML = "";
  for (const c of list) {
    const row = document.createElement("div");
    row.className = "conv" + (c.id === state.conv ? " active" : "");
    const t = document.createElement("button"); t.className = "title";
    t.textContent = (c.source === "voice" ? "🎙 " : "") + c.title;
    t.onclick = () => { paintModel(c.provider); openConversation(c.id); };
    const d = document.createElement("button"); d.className = "del"; d.textContent = "✕"; d.title = "Delete";
    d.onclick = async () => { if (!confirm("Delete this chat?")) return; await api("/api/conversations/" + c.id, { method: "DELETE" }); if (state.conv === c.id) newChat(); loadConversations(); };
    row.append(t, d); box.append(row);
  }
}
async function openConversation(id) {
  state.conv = id; $("#sidebar").classList.remove("open");
  const msgs = await (await api("/api/conversations/" + id)).json();
  clearMessages();
  for (const m of msgs) {
    if (m.role === "user") addMessage("user", m.display.replace(/^\[[^\]]*\]\n/, ""));
    else addMessage("assistant", m.display);
  }
  loadConversations();
}
function newChat() { state.conv = null; paintModel(); clearMessages(); $("#empty").hidden = false; $("#sidebar").classList.remove("open"); loadConversations(); $("#input").focus(); }
function clearMessages() { $("#messages").querySelectorAll(".msg").forEach((e) => e.remove()); $("#empty").hidden = true; }
$("#new-chat").onclick = newChat;
$("#menu").onclick = () => $("#sidebar").classList.toggle("open");

function addMessage(role, text, images = []) {
  $("#empty").hidden = true;
  const el = document.createElement("div"); el.className = "msg " + role;
  for (const img of images) { const i = document.createElement("img"); i.className = "thumb"; i.src = `data:${img.media_type};base64,${img.data}`; el.append(i); }
  if (role === "assistant") el.innerHTML += md(text); else el.append(document.createTextNode(text));
  $("#messages").append(el); scrollDown(); return el;
}
function scrollDown() { const m = $("#messages"); m.scrollTop = m.scrollHeight; }

/* ---------------------------------------------------------------- send */
async function send(text, { voice = false } = {}) {
  text = text.trim();
  if (!text || state.busy) return;
  state.busy = true; setOrb("busy");
  const images = state.images; state.images = []; renderAttachments();
  addMessage("user", text, images);
  const el = addMessage("assistant", ""); el.classList.add("cursor");
  let full = "";
  try {
    const res = await api("/api/chat", { method: "POST", body: JSON.stringify({ text, conversation_id: state.conv, images, voice, provider: state.provider }) });
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.type === "conversation") { if (!state.conv) { state.conv = ev.id; loadConversations(); } }
        else if (ev.type === "text") { full += ev.text; el.innerHTML = md(full); setStatus(""); scrollDown(); }
        else if (ev.type === "status") setStatus(ev.text);
        else if (ev.type === "error") addMessage("error", ev.text);
      }
    }
  } catch (err) { if (err.message !== "unauthorized") addMessage("error", "Connection problem: " + err.message); }
  el.classList.remove("cursor"); setStatus("");
  if (!full) el.remove();
  state.busy = false; setOrb(state.wake ? "listening" : "");
  if (full && (state.speak || voice)) speak(full);
  loadConversations();
}
function setStatus(t) { const s = $("#status"); s.textContent = t; s.hidden = !t; }
function setOrb(mode) { const o = $("#orb"); o.classList.toggle("busy", mode === "busy"); o.classList.toggle("listening", mode === "listening"); }

const input = $("#input");
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); const t = input.value; input.value = ""; autosize(); send(t); });
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); $("#composer").requestSubmit(); }
});
function autosize() { input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; }
input.addEventListener("input", autosize);
document.querySelectorAll(".chips button").forEach((b) => (b.onclick = () => send(b.textContent)));

/* ---------------------------------------------------------------- images (camera on phones) */
$("#file").addEventListener("change", async (e) => {
  for (const f of [...e.target.files].slice(0, 5 - state.images.length)) state.images.push(await shrink(f));
  e.target.value = ""; renderAttachments();
});
function shrink(file) { // resize to <=1600px JPEG so phone photos upload fast
  return new Promise((ok, fail) => {
    const img = new Image(); img.onerror = fail;
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas"); c.width = img.width * k; c.height = img.height * k;
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      ok({ media_type: "image/jpeg", data: c.toDataURL("image/jpeg", 0.85).split(",")[1] });
      URL.revokeObjectURL(img.src);
    };
    img.src = URL.createObjectURL(file);
  });
}
function renderAttachments() {
  const box = $("#attachments"); box.innerHTML = "";
  state.images.forEach((im, i) => {
    const d = document.createElement("div"); d.className = "att";
    d.innerHTML = `<img src="data:${im.media_type};base64,${im.data}" alt=""><button type="button">✕</button>`;
    d.querySelector("button").onclick = () => { state.images.splice(i, 1); renderAttachments(); };
    box.append(d);
  });
}

/* ---------------------------------------------------------------- voice out */
function plain(text) {
  return text.replace(/```[\s\S]*?```/g, " (code omitted) ").replace(/https?:\/\/\S+/g, "").replace(/[*_#`>|]/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");
}
let voicePick = null;
function pickVoice() {
  const vs = speechSynthesis.getVoices();
  voicePick = vs.find((v) => /Daniel|Arthur|Google UK English Male|en-GB/i.test(v.name + v.lang)) || vs.find((v) => v.lang.startsWith("en")) || null;
}
if ("speechSynthesis" in window) { pickVoice(); speechSynthesis.onvoiceschanged = pickVoice; }
function speak(text) {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const chunks = plain(text).match(/[^.!?\n]+[.!?]*/g) || [];
  pauseWake(true);
  chunks.forEach((c, i) => {
    const u = new SpeechSynthesisUtterance(c.trim()); if (voicePick) u.voice = voicePick; u.rate = 1.03;
    if (i === chunks.length - 1) u.onend = () => pauseWake(false);
    speechSynthesis.speak(u);
  });
  if (!chunks.length) pauseWake(false);
}
$("#speak-toggle").onclick = () => {
  state.speak = !state.speak; localStorage.setItem("jarvis_speak", state.speak ? "1" : "0");
  if (!state.speak) speechSynthesis.cancel(); else speechSynthesis.speak(new SpeechSynthesisUtterance("")); // unlock audio on iOS
  paintToggles();
};
function paintToggles() {
  $("#speak-toggle").textContent = state.speak ? "🔊" : "🔈"; $("#speak-toggle").classList.toggle("on", state.speak);
  $("#wake-toggle").classList.toggle("on", state.wake);
}

/* ---------------------------------------------------------------- voice in */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let pttRec = null;
$("#mic").onclick = () => {
  if (!SR) { alert("Voice input isn't supported in this browser. On iPhone, open Jarvis in Safari or use the keyboard's 🎤 dictation key."); return; }
  if (pttRec) { pttRec.stop(); return; }
  speechSynthesis.cancel(); pauseWake(true);
  const r = new SR(); pttRec = r; r.lang = navigator.language || "en-US"; r.interimResults = true; r.continuous = false;
  let finalText = "";
  r.onresult = (e) => { let t = ""; for (const res of e.results) t += res[0].transcript; input.value = t; autosize(); if (e.results[e.results.length - 1].isFinal) finalText = t; };
  r.onend = () => { pttRec = null; $("#mic").classList.remove("listening"); pauseWake(false); const t = finalText || input.value; if (t.trim()) { input.value = ""; autosize(); send(t, { voice: true }); } };
  r.onerror = () => {};
  $("#mic").classList.add("listening"); r.start();
};

// Hands-free wake word: "Jarvis, what's the weather?" (best in Chrome/Edge on laptops & Android; Safari varies)
let wakeRec = null, wakePaused = false, awaitingCommand = false;
function startWake() {
  if (!SR || !state.wake || wakePaused || wakeRec) return;
  const r = new SR(); wakeRec = r; r.lang = navigator.language || "en-US"; r.continuous = true; r.interimResults = false;
  r.onresult = (e) => {
    const said = e.results[e.results.length - 1][0].transcript.trim();
    const m = said.match(/\b(?:hey |ok |okay )?jarvis\b[\s,.!?]*(.*)/i);
    if (awaitingCommand && said) { awaitingCommand = false; send(said, { voice: true }); return; }
    if (!m) return;
    if (m[1].trim()) send(m[1].trim(), { voice: true });
    else { awaitingCommand = true; speak("Yes?"); }
  };
  r.onend = () => { wakeRec = null; if (state.wake && !wakePaused) setTimeout(startWake, 300); };
  r.onerror = (e) => { if (e.error === "not-allowed") { state.wake = false; paintToggles(); alert("Microphone permission denied."); } };
  try { r.start(); setOrb("listening"); } catch { wakeRec = null; }
}
function pauseWake(p) {
  wakePaused = p;
  if (p && wakeRec) { wakeRec.onend = () => { wakeRec = null; }; wakeRec.abort(); wakeRec = null; }
  if (!p) startWake();
}
$("#wake-toggle").onclick = () => {
  if (!SR) { alert("Hands-free mode needs a browser with speech recognition (Chrome, Edge, Safari)."); return; }
  state.wake = !state.wake; paintToggles();
  if (state.wake) { if (!state.speak) { state.speak = true; localStorage.setItem("jarvis_speak", "1"); paintToggles(); } startWake(); }
  else { pauseWake(true); wakePaused = false; setOrb(""); }
};

/* ---------------------------------------------------------------- memory, TV */
$("#show-memories").onclick = async () => {
  const list = await (await api("/api/memories")).json();
  const ul = $("#memory-list"); ul.innerHTML = list.length ? "" : "<li class='muted'>Nothing yet.</li>";
  for (const m of list) {
    const li = document.createElement("li"); const s = document.createElement("span"); s.textContent = m.text;
    const b = document.createElement("button"); b.textContent = "Forget";
    b.onclick = async () => { await api("/api/memories/" + m.id, { method: "DELETE" }); li.remove(); };
    li.append(s, b); ul.append(li);
  }
  $("#memory-dialog").showModal();
};
$("#show-devices").onclick = () => {
  $("#dev-url").textContent = location.origin; $("#dev-token").textContent = state.token;
  $("#devices-dialog").showModal();
};
$("#copy-token").onclick = () => navigator.clipboard?.writeText(state.token).then(() => ($("#copy-token").textContent = "Copied ✓"));
$("#show-siri").onclick = () => {
  const o = location.origin;
  $("#siri-mac-cmd").textContent = `curl -fsSLO ${o}/siri/install-on-mac.sh && bash install-on-mac.sh ${o} ${state.token}`;
  $("#siri-url").textContent = o + "/api/siri";
  $("#siri-auth").textContent = "Bearer " + state.token;
  $("#brief-url").textContent = o + "/api/briefing";
  $("#siri-dialog").showModal();
};
document.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => {
  navigator.clipboard?.writeText($("#" + b.dataset.copy).textContent).then(() => { const t = b.textContent; b.textContent = "Copied ✓"; setTimeout(() => (b.textContent = t), 1500); });
}));
$("#briefing").onclick = async () => {
  if (state.busy) return;
  state.busy = true; setOrb("busy"); clearMessages(); $("#sidebar").classList.remove("open");
  const el = addMessage("assistant", ""); el.classList.add("cursor"); setStatus("Preparing your briefing…");
  try {
    const r = await (await api("/api/briefing", { method: "POST", body: JSON.stringify({ source: "app" }) })).json();
    state.conv = r.conversation_id; el.classList.remove("cursor"); el.innerHTML = md(r.reply);
    if (state.speak) speak(r.reply);
  } catch (err) { el.remove(); if (err.message !== "unauthorized") addMessage("error", "Briefing failed: " + err.message); }
  setStatus(""); state.busy = false; setOrb(state.wake ? "listening" : ""); loadConversations();
};
function setTV(on) { document.body.classList.toggle("tv", on); localStorage.setItem("jarvis_tv", on ? "1" : "0"); }
$("#toggle-tv").onclick = () => setTV(!document.body.classList.contains("tv"));
const looksLikeTV = /SMART-TV|SmartTV|Tizen|Web0S|webOS|AFT|CrKey|BRAVIA|Android TV|GoogleTV|AppleTV/i.test(navigator.userAgent);
setTV(new URLSearchParams(location.search).has("tv") || localStorage.getItem("jarvis_tv") === "1" || looksLikeTV);

/* ---------------------------------------------------------------- boot */
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
paintToggles(); show();
