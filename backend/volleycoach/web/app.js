"use strict";

const app = document.getElementById("app");
const HISTORY_KEY = "spikecoach.history";
// 기술별 안내. ready=false는 '준비 중'으로 보여 준다
const SKILLS = {
  spike: { name: "스파이크", ready: true, hint: "5~15초, 스파이크 한 번 · 200MB 이하",
    tips: [["사이드라인 밖, 때리는 팔 쪽에서", " 네트와 나란히 바라보게 (오른손잡이는 선수 오른쪽)"],
      ["도움닫기 방향과 직각", " 선수가 화면을 가로질러 네트로 달려가게"],
      ["전신과 머리 위 여유", " 발끝부터 점프해서 뻗은 손끝까지 화면에 들어오게"],
      ["도움닫기부터 착지까지", " 한 번의 스파이크"]],
    span: "도움닫기부터 착지까지" },
  serve: { name: "서브", ready: true, hint: "5~15초, 서브 한 번 · 200MB 이하",
    tips: [["서브하는 선수 옆, 때리는 팔 쪽에서", " 엔드라인과 나란히 바라보게 (오른손잡이는 선수 오른쪽)"],
      ["서브 방향과 직각", " 공이 화면을 가로질러 날아가게"],
      ["전신과 토스 높이", " 발끝부터 토스한 공 높이까지 화면에 들어오게"],
      ["토스 전부터 팔로스루까지", " 한 번의 서브 (점프 서브는 착지까지)"]],
    span: "토스부터 팔로스루까지" },
  receive: { name: "리시브·디그", ready: true, hint: "5~15초, 공 받기 한 번 · 200MB 이하",
    tips: [["선수의 바로 옆에서", " 공이 오는 방향과 직각으로 (정면·대각선은 무릎 각도가 틀려져요)"],
      ["전신이", " 발끝부터 머리까지, 앞으로 뻗은 팔까지 화면에 들어오게"],
      ["공이 오기 전부터 받은 뒤까지", " 준비 자세 → 받기 → 마무리 한 번"],
      ["다른 선수가 가리지 않게", " 카메라와 선수 사이를 비워 두기"]],
    span: "준비 자세부터 마무리까지", arms: "노란 선이 두 팔(플랫폼)이에요." },
  block: { name: "블로킹", ready: true, hint: "5~15초, 블로킹 한 번 · 200MB 이하",
    tips: [["네트 기둥 바깥에서", " 네트를 따라 바라보게 (선수 옆모습)"],
      ["전신과 네트 위", " 발끝부터 네트 위로 뻗은 손끝까지 화면에 들어오게"],
      ["준비 자세부터 착지까지", " 한 번의 블로킹"],
      ["네트 기둥·심판대가 가리지 않게", " 조금 비켜서 찍기"]],
    span: "준비 자세부터 착지까지", arms: "노란 선이 두 팔이에요." },
  toss: { name: "토스", ready: true, hint: "5~15초, 토스 한 번 · 200MB 이하",
    tips: [["토스 방향과 직각인 옆쪽에서", " 공이 화면을 가로질러 날아가게 (세터 옆모습)"],
      ["전신과 머리 위", " 발끝부터 머리 위로 뻗은 손끝까지 (가까이서 찍어 다리가 잘리지 않게)"],
      ["공이 오기 전부터 보낸 뒤까지", " 준비 → 받기 → 팔 뻗기 한 번"],
      ["카메라 고정", " 삼각대나 벤치 위에 세워서"]],
    span: "준비부터 팔 뻗기까지", arms: "노란 선이 두 팔이에요." },
};
// 모든 기술 공통 촬영 요령
const COMMON_TIPS = [
  ["카메라 높이는 허리~가슴(약 1m)", " 관중석처럼 위에서 내려다보면 무릎·팔 각도가 틀려져요"],
  ["5~8m 거리, 가로 화면", " 선수가 화면 높이의 1/3~2/3 크기로"],
  ["60fps 설정", " 휴대폰 카메라 설정에서 60fps로 찍으면 타점을 더 정확하게 잡아요"],
  ["고정해서, 줌 없이", " 삼각대·벤치에 세우고 카메라를 따라 움직이지 않기"],
  ["밝은 곳에서", " 창문(역광)을 등지지 않게"],
];
// 위에서 본 촬영 위치 그림. 좌표는 240x150 상자 기준
const SHOT_PLAN = {
  spike: { line: [20, 25, 220, 25, "네트"], player: [110, 105], move: [110, 140, 110, 55, "도움닫기"], cam: [215, 95] },
  serve: { line: [20, 70, 220, 70, "엔드라인"], player: [100, 100], move: [100, 100, 100, 20, "서브 방향"], cam: [215, 100] },
  receive: { line: [20, 15, 220, 15, "네트 쪽"], player: [150, 105], move: [150, 30, 150, 85, "공"], cam: [30, 105] },
  block: { line: [40, 60, 200, 60, "네트"], player: [130, 75], move: null, cam: [15, 60], note: "제자리 점프" },
  toss: { line: [20, 25, 220, 25, "네트"], player: [170, 45], move: [160, 45, 50, 45, "토스 방향"], cam: [170, 135] },
};
function shotPlan(k) {
  const p = SHOT_PLAN[k]; if (!p) return null;
  const [x1, y1, x2, y2, lab] = p.line, [px, py] = p.player, [cx, cy] = p.cam;
  const mv = p.move ? `<line x1="${p.move[0]}" y1="${p.move[1]}" x2="${p.move[2]}" y2="${p.move[3]}" class="sp-move" marker-end="url(#sp-arr)"/>` +
    `<text x="${(p.move[0] + p.move[2]) / 2 + 6}" y="${(p.move[1] + p.move[3]) / 2 - 4}" class="sp-t">${p.move[4]}</text>` : "";
  const svg = `<svg viewBox="0 0 240 150" role="img" aria-label="위에서 본 촬영 위치">
    <defs><marker id="sp-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" class="sp-head"/></marker></defs>
    <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="sp-line"/><text x="${x2}" y="${y1 - 5}" text-anchor="end" class="sp-t">${lab}</text>
    ${mv}
    <line x1="${cx}" y1="${cy}" x2="${px}" y2="${py}" class="sp-sight"/>
    <circle cx="${px}" cy="${py}" r="8" class="sp-player"/><text x="${px}" y="${py + 22}" text-anchor="middle" class="sp-t">선수${p.note ? " · " + p.note : ""}</text>
    <rect x="${cx - 9}" y="${cy - 7}" width="18" height="14" rx="3" class="sp-cam"/><text x="${cx}" y="${cy - 11}" text-anchor="middle" class="sp-t">📷</text>
  </svg>`;
  const box = el("figure", { class: "shot-plan" });
  box.innerHTML = svg + `<figcaption>위에서 본 그림 · 점선이 카메라가 바라보는 방향(선수의 옆모습)</figcaption>`;
  return box;
}
const SKILL_KEY = "spikecoach.skill";
const PLAYER_KEY = "spikecoach.player";
const COACH_KEY = "spikecoach.coachcode";
const currentPlayer = () => (localStorage.getItem(PLAYER_KEY) || "").trim();
const JERSEY_KEY = "spikecoach.jersey";
const currentJersey = () => (localStorage.getItem(JERSEY_KEY) || "").replace(/[^0-9]/g, "").slice(0, 2);
const skillOf = (k) => SKILLS[k] || SKILLS.spike;
const SPIKE_ORDER = [{ key: "load", label: "도약 준비" }, { key: "takeoff", label: "도약" }, { key: "contact", label: "타점" }, { key: "landing", label: "착지" }];
// 결과의 동작 단계 [키, "1. 이름"] (예전 결과에는 phase_order가 없어 스파이크 순서를 쓴다)
const phasesOf = (report) => (report.phase_order || SPIKE_ORDER).map((p, i) => [p.key, `${i + 1}. ${p.label}`]);
const STATUS_TEXT = { good: "좋음", ok: "보통", improve: "개선 필요", unknown: "측정 불가" };
const KEEP_LOCAL = 60;   // 이 기기에 보관할 결과 수
let pollTimer = null;
let objectUrls = [];
let session = { needs_code: false, ok: true, max_upload_mb: 200 };

class NeedCode extends Error {}

async function api(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options });
  let body = {};
  try { body = await res.json(); } catch {}
  if (res.status === 401 && session.needs_code) throw new NeedCode();
  return { res, body };
}

// ---------- 작은 도우미 ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
const fromTemplate = (id) => document.getElementById(id).content.cloneNode(true);

function history() {
  try { return JSON.parse(localStorage.getItem(HISTORY_KEY)) || []; } catch { return []; }
}
function remember(id, skill) {
  const old = history().find((h) => h.id === id);
  const list = history().filter((h) => h.id !== id);
  list.unshift({ id, at: old?.at || Date.now(), skill: skill || old?.skill || "spike",
    player: old ? old.player || "" : currentPlayer() });
  for (const old of list.slice(KEEP_LOCAL)) localDel(old.id);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, KEEP_LOCAL)));
}
function forget(id) {
  localStorage.setItem(HISTORY_KEY, JSON.stringify(history().filter((h) => h.id !== id)));
  localDel(id);
}

// ---------- 이 기기에 결과 보관 (IndexedDB): 서버가 꺼지거나 결과가 지워져도 다시 볼 수 있다 ----------
function idb() {
  return new Promise((ok, no) => {
    const r = indexedDB.open("spikecoach", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("results", { keyPath: "id" });
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
}
async function idbDo(mode, fn) {
  const db = await idb();
  return new Promise((ok, no) => {
    const tx = db.transaction("results", mode);
    const req = fn(tx.objectStore("results"));
    tx.oncomplete = () => ok(req.result);
    tx.onerror = () => no(tx.error);
  });
}
const localGet = (id) => idbDo("readonly", (st) => st.get(id)).catch(() => undefined);
const localDel = (id) => idbDo("readwrite", (st) => st.delete(id)).catch(() => {});

async function saveLocal(id, body) {
  const images = {};
  for (const name of new Set(Object.values(body.report.images || {}))) {
    const r = await fetch(`api/jobs/${id}/images/${name}`, { credentials: "same-origin" });
    if (r.ok) images[name] = await r.blob();
  }
  const motion = body.report.motion?.file;
  if (motion) {
    const r = await fetch(`api/jobs/${id}/media/${motion}`, { credentials: "same-origin" });
    const blob = r.ok ? await r.blob() : null;
    if (blob && blob.size > 1000 && (blob.type || "video/mp4").startsWith("video/")) images[motion] = blob;
  }
  const at = history().find((h) => h.id === id)?.at || Date.now();
  await idbDo("readwrite", (st) => st.put({ id, at, report: body.report, coach: body.coach, images }));
}

// ---------- 라우팅: #/ 또는 #/job/<id> ----------
function route() {
  clearTimeout(pollTimer);
  stopCamera();
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  window.scrollTo(0, 0);
  objectUrls.forEach((u) => URL.revokeObjectURL(u));
  objectUrls = [];
  const m = location.hash.match(/^#\/job\/([0-9a-f]{32})$/);
  if (m) return showJob(m[1]).catch(handleError);    // 이 기기에 저장된 결과는 코드 없이도 열림
  if (location.hash === "#/coach") return showCoach().catch(handleError);
  if (location.hash === "#/records") return showRecords().catch(handleError);
  if (location.hash === "#/match" && (!session.needs_code || session.ok)) return showMatchHome();
  if (location.hash === "#/camera" && (!session.needs_code || session.ok)) return showCamera().catch(handleError);
  const sh = location.hash.match(/^#\/s\/([A-Za-z0-9_-]{20,40})$/);
  if (sh) return showShared(sh[1]).catch(handleError);       // 공유 링크는 접속 코드 없이 열림
  if (session.needs_code && !session.ok) return showLogin();
  showHome();
}

function handleError(e) {
  if (e instanceof NeedCode) { session.ok = false; return showLogin(); }
  console.error(e);
  showError("문제가 생겼어요. 잠시 후 다시 시도해 주세요.");
}

// ---------- 접속 코드 ----------
function showLogin() {
  app.replaceChildren(fromTemplate("tpl-login"));
  const form = document.getElementById("login-form"), err = document.getElementById("login-error");
  document.getElementById("code").focus();
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    const { res, body } = await fetch("api/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: document.getElementById("code").value }),
    }).then(async (r) => ({ res: r, body: await r.json().catch(() => ({})) }))
      .catch(() => ({ res: { ok: false }, body: { error: "서버에 연결하지 못했어요." } }));
    if (res.ok) { session.ok = true; route(); }
    else { err.textContent = body.error || "접속 코드가 맞지 않아요."; err.hidden = false; }
  });
}
window.addEventListener("hashchange", route);

// ---------- 첫 화면 ----------
function currentSkill() {
  const k = localStorage.getItem(SKILL_KEY);
  return SKILLS[k]?.ready ? k : "spike";
}

// 기술 고르기: 고른 기술에 맞게 촬영 안내를 바꾼다
function renderSkillPicker() {
  const box = document.getElementById("skills");
  const paint = () => {
    const k = currentSkill(), info = SKILLS[k];
    box.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
    document.getElementById("dz-hint").textContent = info.hint;
    document.getElementById("guide-title").textContent = `${info.name}, 이렇게 찍으면 정확해요`;
    document.getElementById("guide-tips").replaceChildren(...info.tips.map(([b, t]) => el("li", {}, el("b", {}, b), t)));
    document.getElementById("guide-plan").replaceChildren(...[shotPlan(k)].filter(Boolean));
    document.getElementById("guide-common").replaceChildren(...COMMON_TIPS.map(([b, t]) => el("li", {}, el("b", {}, b), t)));
  };
  box.replaceChildren(...Object.entries(SKILLS).map(([k, info]) =>
    el("button", { class: `chip ${info.ready ? "" : "soon"}`, type: "button", "data-k": k, disabled: !info.ready,
      onclick: () => { localStorage.setItem(SKILL_KEY, k); paint(); } },
      info.name, info.ready ? null : el("small", {}, " 준비 중"))));
  paint();
}

function showHome() {
  app.replaceChildren(fromTemplate("tpl-home"));
  renderSkillPicker();
  const player = document.getElementById("player");
  player.value = currentPlayer();
  player.addEventListener("input", () => localStorage.setItem(PLAYER_KEY, player.value.trim()));
  const jersey = document.getElementById("jersey");
  jersey.value = currentJersey();
  jersey.addEventListener("input", () => {
    jersey.value = jersey.value.replace(/[^0-9]/g, "").slice(0, 2);
    localStorage.setItem(JERSEY_KEY, jersey.value);
  });
  const input = document.getElementById("file");
  const zone = document.getElementById("dropzone");
  input.addEventListener("change", () => input.files[0] && upload(input.files[0]));
  document.getElementById("camera-btn").addEventListener("click", () => { location.hash = "#/camera"; });
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault(); zone.classList.remove("drag");
    if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]);
  });

  const items = history();
  if (items.length) {
    document.getElementById("history").hidden = false;
    document.getElementById("history-list").replaceChildren(...items.map((h) =>
      el("li", {}, el("a", { href: `#/job/${h.id}` },
        el("span", {}, h.player ? el("b", {}, `${h.player} · `) : null, `${h.name || skillOf(h.skill).name} 분석`),
        el("span", { class: "muted small" }, new Date(h.at).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" }))))));
  }
}

const CLIP_SEC = 15;          // 서버가 분석하는 최대 길이
const fmtTime = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;

// 영상 길이 알아내기 (브라우저가 못 읽는 형식이면 null)
function videoDuration(file) {
  return new Promise((resolve) => {
    const v = document.createElement("video");
    const url = URL.createObjectURL(file);
    const done = (d) => { URL.revokeObjectURL(url); resolve(d); };
    v.preload = "metadata"; v.muted = true;
    v.onloadedmetadata = () => done(Number.isFinite(v.duration) ? v.duration : null);
    v.onerror = () => done(null);
    setTimeout(() => done(null), 8000);
    v.src = url;
  });
}

async function upload(file) {
  const err = document.getElementById("upload-error") || el("p");
  const limit = session.max_upload_mb || 200;
  if (!file.type.startsWith("video/") && !/\.(mp4|mov|m4v|webm|avi|3gp|mkv)$/i.test(file.name)) {
    err.textContent = "영상 파일만 올릴 수 있어요."; err.hidden = false; return;
  }
  const dur = await videoDuration(file);
  if (dur && dur > CLIP_SEC + 1) return showTrim(file, dur);       // 긴 영상: 분석할 구간부터 고른다
  if (file.size > limit * 1024 * 1024 && !(window.VideoDecoder && window.VideoEncoder)) {
    err.textContent = `영상이 너무 커요. ${limit}MB 이하로 올리거나, 보고 싶은 장면만 잘라서 올려 주세요.`; err.hidden = false; return;
  }
  return send(file, 0);             // 큰 영상은 send가 먼저 이 기기에서 줄여 본다
}

// ---------- 앱에서 바로 찍기: 촬영 가이드 + 셀프 타이머 ----------
const REC_MAX = 60;           // 최대 녹화 길이(초). 15초보다 길면 찍은 뒤 구간을 고른다
let camStream = null, camRec = null;
function stopCamera() {
  if (camRec && camRec.state !== "inactive") { camRec.onstop = null; camRec.stop(); }
  camRec = null;
  if (camStream) camStream.getTracks().forEach((t) => t.stop());
  camStream = null;
}
const GUIDE_TEXT = {
  spike: "선수 옆(때리는 팔 쪽)에서, 도움닫기가 화면을 가로지르게",
  serve: "서브하는 선수 옆(때리는 팔 쪽)에서, 공이 화면을 가로질러 날아가게",
  receive: "선수 바로 옆에서, 공이 오는 방향과 직각으로",
  block: "네트 기둥 바깥에서 네트를 따라, 선수 옆모습이 보이게",
  toss: "토스 방향과 직각인 옆쪽에서, 세터 옆모습이 보이게",
};

async function showCamera() {
  const k = currentSkill(), info = skillOf(k);
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    // 카메라를 직접 못 쓰는 브라우저: 휴대폰 기본 카메라 앱으로 찍기
    const input = el("input", { type: "file", accept: "video/*", capture: "environment", hidden: true,
      onchange: (e) => e.target.files[0] && upload(e.target.files[0]) });
    app.replaceChildren(el("section", { class: "card" }, el("h2", {}, "📹 영상 찍기"),
      el("p", {}, "이 브라우저에서는 앱 안에서 바로 찍을 수 없어 휴대폰 카메라로 찍어요."),
      input, el("div", { class: "actions" }, el("button", { class: "btn", type: "button", onclick: () => input.click() }, "카메라 열기"),
        el("a", { class: "btn ghost", href: "#/" }, "취소"))));
    return;
  }
  const video = el("video", { autoplay: true, playsinline: true, muted: true, class: "cam-video" });
  video.muted = true;
  const info1 = el("span", { class: "cam-info" });
  const timer = el("div", { class: "cam-timer", hidden: true });
  const status = el("p", { class: "muted small cam-status" });
  const portrait = el("div", { class: "cam-rotate", hidden: true }, "📱↻ 휴대폰을 가로로 돌리면 더 넓게 찍혀요");
  let selfDelay = Number(localStorage.getItem("spikecoach.selftimer") || 0);
  const delayBtns = [0, 5, 10].map((d) => el("button", { class: `chip ${d === selfDelay ? "on" : ""}`, type: "button", onclick: (e) => {
    selfDelay = d; localStorage.setItem("spikecoach.selftimer", d);
    e.currentTarget.parentElement.querySelectorAll(".chip").forEach((c) => c.classList.toggle("on", c === e.currentTarget));
  } }, d ? `${d}초 뒤 시작` : "바로 시작"));
  const recBtn = el("button", { class: "rec-btn", type: "button", "aria-label": "녹화 시작" });
  const stage = el("div", { class: "cam-stage" }, video,
    el("div", { class: "cam-guide" },
      el("div", { class: "cam-box" }, el("span", {}, "선수 전신이 이 안에")),
      el("div", { class: "cam-floor" }, el("span", {}, "발 높이")),
      el("div", { class: "cam-level" })),
    info1, timer);
  app.replaceChildren(el("section", { class: "card camera" },
    el("h2", {}, `📹 ${info.name} 찍기`),
    el("p", { class: "cam-tip" }, el("b", {}, GUIDE_TEXT[k] || ""), " · 카메라는 허리~가슴 높이에 고정"),
    stage, portrait,
    el("div", { class: "cam-controls" }, el("div", { class: "chips" }, delayBtns), recBtn),
    status,
    el("div", { class: "actions" }, el("a", { class: "btn ghost", href: "#/" }, "취소"))));

  try {
    camStream = await navigator.mediaDevices.getUserMedia({ audio: false, video: {
      facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 }, frameRate: { ideal: 60 } } });
  } catch (e) {
    status.textContent = e.name === "NotAllowedError"
      ? "카메라 권한이 거부됐어요. 브라우저 주소창의 자물쇠(🔒) → 권한에서 카메라를 허용해 주세요."
      : "카메라를 열지 못했어요. 다른 앱이 카메라를 쓰고 있지 않은지 확인해 주세요.";
    status.classList.add("error");
    recBtn.disabled = true;
    return;
  }
  if (location.hash !== "#/camera") return stopCamera();     // 기다리는 동안 다른 화면으로 나감
  video.srcObject = camStream;
  video.addEventListener("loadedmetadata", () => {          // 화면 틀을 실제 카메라 비율에 맞춘다(세로 촬영 포함)
    if (video.videoWidth && video.videoHeight) stage.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
  });
  const st = camStream.getVideoTracks()[0].getSettings();
  info1.textContent = `${st.width || "?"}×${st.height || "?"} · ${Math.round(st.frameRate || 0) || "?"}fps`;
  if (st.frameRate && st.frameRate < 50) status.textContent = `이 카메라는 60fps를 지원하지 않아 ${Math.round(st.frameRate)}fps로 찍어요.` +
    (st.frameRate < 25 ? " 빠른 동작이 흐리게 찍힐 수 있어 밝은 곳에서 찍어 주세요." : " 분석에는 문제없어요.");
  const orient = () => { portrait.hidden = !(window.innerHeight > window.innerWidth && ["spike", "serve"].includes(k)); };
  orient(); window.addEventListener("resize", orient);

  let recording = false, countdown = null;
  const mime = ["video/mp4;codecs=avc1", "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((t) => MediaRecorder.isTypeSupported(t));
  const startRec = () => {
    const parts = [];
    camRec = new MediaRecorder(camStream, { mimeType: mime, videoBitsPerSecond: 12_000_000 });
    camRec.ondataavailable = (e) => e.data.size && parts.push(e.data);
    const t0 = performance.now();
    camRec.onstop = () => {
      const type = (mime || "video/webm").split(";")[0];
      const file = new File(parts, `volley-${Date.now()}.${type.endsWith("mp4") ? "mp4" : "webm"}`, { type });
      stopCamera();
      showRecorded(file, (performance.now() - t0) / 1000);
    };
    camRec.start(500);
    recording = true; recBtn.classList.add("on"); recBtn.setAttribute("aria-label", "녹화 멈추기");
    timer.hidden = false;
    const tick = () => {
      if (!recording) return;
      const t = (performance.now() - t0) / 1000;
      timer.textContent = `● ${t.toFixed(0)}초`;
      if (t >= REC_MAX) return stop();
      requestAnimationFrame(tick);
    };
    tick();
    status.textContent = `동작 한 번이 끝나면 다시 눌러 멈추세요. (최대 ${REC_MAX}초)`;
    status.classList.remove("error");
  };
  const stop = () => { recording = false; if (camRec && camRec.state !== "inactive") camRec.stop(); };
  recBtn.addEventListener("click", () => {
    if (recording) return stop();
    if (countdown) { clearInterval(countdown); countdown = null; timer.hidden = true; recBtn.classList.remove("wait"); return; }
    if (!selfDelay) return startRec();
    let left = selfDelay;
    timer.hidden = false; timer.textContent = `${left}`; recBtn.classList.add("wait");
    countdown = setInterval(() => {
      left -= 1;
      if (left > 0) { timer.textContent = `${left}`; return; }
      clearInterval(countdown); countdown = null; recBtn.classList.remove("wait");
      if (location.hash === "#/camera" && camStream) startRec();
    }, 1000);
  });
}

// 찍은 영상 확인: 다시 보기 → 분석하기 / 다시 찍기 / 기기에 저장
function showRecorded(file, sec) {
  const url = URL.createObjectURL(file); objectUrls.push(url);
  const save = el("a", { class: "btn ghost", href: url, download: file.name }, "⬇ 기기에 저장");
  app.replaceChildren(el("section", { class: "card camera" },
    el("h2", {}, "찍은 영상 확인"),
    el("video", { src: url, controls: true, playsinline: true, autoplay: true, muted: true, loop: true, class: "trim-video" }),
    el("p", { class: "muted small" }, `${sec.toFixed(1)}초 · ${(file.size / 1024 / 1024).toFixed(1)}MB`,
      sec > CLIP_SEC + 1 ? ` · ${CLIP_SEC}초보다 길어서 다음 화면에서 분석할 구간을 골라요.` : ""),
    el("div", { class: "actions" },
      el("button", { class: "btn", type: "button", onclick: () => upload(file) }, "이 영상 분석하기"),
      el("button", { class: "btn ghost", type: "button", onclick: () => { location.hash === "#/camera" ? showCamera().catch(handleError) : (location.hash = "#/camera"); } }, "↺ 다시 찍기"),
      save),
    el("p", { class: "muted small" }, "앱에서 찍은 영상은 휴대폰 갤러리에 자동으로 저장되지 않아요. 남겨 두려면 '기기에 저장'을 눌러 주세요.")));
}

// ---------- 긴 영상(경기 영상 등): 분석할 15초 구간 고르기 ----------
function showTrim(file, dur) {
  const limit = (session.max_upload_mb || 200) * 1024 * 1024;
  const url = URL.createObjectURL(file); objectUrls.push(url);
  const len = Math.min(CLIP_SEC, dur);
  const maxStart = Math.max(0, dur - len);
  let start = 0;
  const video = el("video", { src: url, controls: true, playsinline: true, muted: true, preload: "auto", class: "trim-video" });
  video.muted = true;
  const range = el("input", { type: "range", min: 0, max: maxStart.toFixed(1), step: 0.1, value: 0, class: "trim-range", "aria-label": "구간 시작" });
  const label = el("p", { class: "trim-label" });
  const bar = el("div", { class: "trim-bar" }, el("span"));
  const set = (t, seek = true) => {
    start = Math.min(maxStart, Math.max(0, Math.round(t * 10) / 10));
    range.value = start;
    label.replaceChildren(el("b", {}, `${fmtTime(start)} ~ ${fmtTime(start + len)}`), ` (${len.toFixed(0)}초)`);
    bar.firstChild.style.left = `${(start / dur) * 100}%`;
    bar.firstChild.style.width = `${(len / dur) * 100}%`;
    if (seek) video.currentTime = start;
  };
  range.addEventListener("input", () => set(Number(range.value)));
  let previewEnd = null;
  video.addEventListener("timeupdate", () => {
    if (previewEnd != null && video.currentTime >= previewEnd) { video.pause(); previewEnd = null; }
  });
  const big = file.size > limit;
  app.replaceChildren(el("section", { class: "card trim" },
    el("h2", {}, "✂ 분석할 구간 고르기"),
    el("p", { class: "muted small" }, `영상이 ${fmtTime(dur)}로 길어요. 한 번에 ${CLIP_SEC}초까지 분석할 수 있어요. `,
      "영상을 재생하다가 ", el("b", {}, "보고 싶은 동작(공을 때리거나 받는 순간)에서 멈추고"), " '이 장면으로'를 누르세요."),
    video,
    el("div", { class: "trim-row" },
      el("button", { class: "btn", type: "button", onclick: () => set(video.currentTime - 5, false) }, "📍 이 장면으로"),
      el("button", { class: "btn ghost", type: "button", onclick: () => { set(start); previewEnd = start + len; video.play().catch(() => {}); } }, "▶ 구간 미리보기")),
    bar, range, label,
    el("div", { class: "trim-row" },
      el("button", { class: "btn ghost small", type: "button", onclick: () => set(start - 1) }, "◀ 1초"),
      el("button", { class: "btn ghost small", type: "button", onclick: () => set(start + 1) }, "1초 ▶")),
    el("p", { class: "muted small" }, "'이 장면으로'를 누르면 멈춘 장면 5초 전부터 잡아서, 도움닫기·준비 동작까지 들어가요.",
      big ? " 영상이 커서 이 기기에서 고른 구간만 잘라 올려요(구간 길이만큼 재생하며 잘라요)." : ""),
    el("p", { class: "error", id: "trim-error", hidden: true }),
    el("div", { class: "actions" },
      el("button", { class: "btn", type: "button", onclick: async (e) => {
        e.currentTarget.disabled = true; video.pause();
        if (!big) return send(file, start);
        try {
          const small = await shrinkInBrowser(file, start, len).catch(() => null);   // 빠른 방법 먼저
          if (small) { small.prepared = true; return send(small, 0, start); }
          const cut = await cutInBrowser(file, start, len);
          cut.prepared = true;
          send(cut, 0, start);
        }
        catch (x) {
          const m = document.getElementById("trim-error");
          if (m) { m.textContent = x.message || "구간을 자르지 못했어요."; m.hidden = false; e.target.disabled = false; }
          else showError(x.message || "구간을 자르지 못했어요.", "구간을 자르지 못했어요");
        }
      } }, "이 구간 분석하기"),
      el("a", { class: "btn ghost", href: "#/", onclick: () => showHome() }, "취소"))));
  set(0);
}

// 큰 영상: 업로드 전에 브라우저에서 고른 구간만 다시 녹화해 작은 파일로 만든다
async function cutInBrowser(file, start, len) {
  if (!window.MediaRecorder) throw new Error("이 브라우저는 영상 자르기를 지원하지 않아요. 크롬에서 열거나, 장면만 잘라서 올려 주세요.");
  app.replaceChildren(fromTemplate("tpl-progress"));
  setProgress("고른 구간 자르는 중…", 0.01);
  const v = el("video", { playsinline: true, muted: true, class: "trim-video" });
  v.muted = true;
  const note = document.getElementById("progress-note");
  note.hidden = false; note.textContent = "고른 구간을 재생하면서 잘라요. 화면을 끄거나 다른 앱으로 옮기지 말아 주세요.";
  note.after(v);
  const url = URL.createObjectURL(file); objectUrls.push(url);
  const wait = (ev) => new Promise((ok, bad) => { v.addEventListener(ev, ok, { once: true }); v.addEventListener("error", () => bad(new Error("이 기기에서 열 수 없는 영상이에요. 장면만 잘라서 올려 주세요.")), { once: true }); });
  v.src = url; await wait("loadedmetadata");
  v.currentTime = start; await wait("seeked");
  const cap = v.captureStream || v.mozCaptureStream;
  if (!cap) throw new Error("이 브라우저는 영상 자르기를 지원하지 않아요. 크롬에서 열거나, 장면만 잘라서 올려 주세요.");
  const mime = ["video/mp4;codecs=avc1", "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((t) => MediaRecorder.isTypeSupported(t));
  const stream = cap.call(v);
  const parts = [];
  const rec = new MediaRecorder(new MediaStream(stream.getVideoTracks().length ? stream.getVideoTracks() : stream.getTracks()),
    { mimeType: mime, videoBitsPerSecond: 10_000_000 });
  rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
  const stopped = new Promise((ok) => { rec.onstop = ok; });
  await v.play();
  rec.start(500);
  await new Promise((ok) => {
    const tick = () => {
      const t = v.currentTime - start;
      setProgress(`고른 구간 자르는 중… ${Math.min(100, Math.round((t / len) * 100))}%`, 0.01 + 0.04 * Math.min(1, t / len));
      if (t >= len || v.ended) { v.pause(); ok(); } else requestAnimationFrame(tick);
    };
    tick();
  });
  rec.stop(); await stopped;
  v.remove();
  const type = (mime || "video/webm").split(";")[0];
  return new File(parts, `clip.${type.endsWith("mp4") ? "mp4" : "webm"}`, { type });
}

// 같은 선수·같은 기술의 지난 기록 요약(최근 3개): AI 코치가 성장·반복 과제를 말할 때 쓴다
async function pastSummary(skill) {
  const player = currentPlayer();
  const list = history().filter((h) => (h.player || "") === player && (h.skill || "spike") === skill).slice(0, 3);
  const out = [];
  for (const h of list) {
    const d = await localGet(h.id);
    if (!d?.report) continue;
    out.push({ date: new Date(h.at).toISOString().slice(0, 10),
      metrics: (d.report.metrics || []).map(({ key, name, value, unit, status }) => ({ key, name, value, unit, status })),
      issues: (d.coach?.improvements || []).map((i) => i.title) });
  }
  return out;
}

// ---------- 올리기 전에 이 기기에서 영상 줄이기 ----------
// 고른 구간만 잘라내고(프레임 정확, fps 그대로), 1080p보다 크면 1080p로 줄인다. 4K 60fps 15초(약 100MB)가
// 10~20MB로 줄어 업로드가 빨라지고 서버도 덜 기다린다. 기기가 지원하지 않거나 실패하면 원본을 그대로 올린다.
const SHRINK_SIDE = 1920;
const SHRINK_MB = 40;          // 이보다 작고 자를 필요도 줄일 필요도 없으면 그대로 올린다
let mediabunny = null;
async function shrinkInBrowser(file, start, len) {
  if (!window.VideoDecoder || !window.VideoEncoder) return null;
  mediabunny ||= await import("./vendor/mediabunny.min.mjs");
  const mb = mediabunny;
  const input = new mb.Input({ source: new mb.BlobSource(file), formats: mb.ALL_FORMATS });
  try {
    const track = await input.getPrimaryVideoTrack();
    if (!track) return null;
    const dur = await input.computeDuration();
    const w = track.displayWidth, h = track.displayHeight;
    const end = Math.min(dur, start + len);
    const resize = Math.max(w, h) > SHRINK_SIDE;
    const trim = start > 0.05 || dur > end + 0.5;
    const heavy = file.size > SHRINK_MB * 1024 * 1024;
    if (!resize && !trim && !heavy) return null;
    const scale = resize ? SHRINK_SIDE / Math.max(w, h) : 1;
    const even = (v) => Math.max(2, Math.round(v / 2) * 2);
    // 자르기만 하면 다시 압축하지 않고 그대로 복사(빠르고 화질 그대로). 줄이거나 너무 크면 다시 압축
    const video = resize || heavy ? { width: even(w * scale), codec: "avc", bitrate: mb.QUALITY_HIGH, forceTranscode: true } : {};
    const output = new mb.Output({ format: new mb.Mp4OutputFormat({ fastStart: "in-memory" }), target: new mb.BufferTarget() });
    const conv = await mb.Conversion.init({ input, output, video, audio: { discard: true }, trim: { start, end }, showWarnings: false });
    if (!conv.isValid || conv.discardedTracks.some((d) => d.track.type === "video")) return null;
    app.replaceChildren(fromTemplate("tpl-progress"));
    const note = document.getElementById("progress-note");
    note.hidden = false;
    note.textContent = resize ? `영상을 ${even(w * scale)}×${even(h * scale)}로 줄여서 올려요. 업로드가 훨씬 빨라져요.` : "고른 구간만 잘라서 올려요.";
    conv.onProgress = (p) => setProgress(`이 기기에서 영상 준비 중… ${Math.round(p * 100)}%`, 0.005 + 0.01 * p);
    await conv.execute();
    const buf = output.target.buffer;
    if (!buf || buf.byteLength < 1000) return null;
    const out = new File([buf], "clip.mp4", { type: "video/mp4" });
    return out.size < file.size ? out : null;
  } finally {
    input.dispose?.();
  }
}

async function send(file, start, sourceStart = 0) {
  if (!file.prepared) {
    const small = await shrinkInBrowser(file, start, CLIP_SEC).catch((e) => { console.warn("shrink failed", e); return null; });
    if (small) {
      small.prepared = true;
      return send(small, 0, start || sourceStart);
    }
    file.prepared = true;
  }
  const limit = session.max_upload_mb || 200;
  if (file.size > limit * 1024 * 1024) return showError(`영상이 너무 커요. ${limit}MB 이하로 올려 주세요.`);
  app.replaceChildren(fromTemplate("tpl-progress"));
  try {
    // 큰 영상도 올라가도록 4MB씩 나눠 보내고, 끊기면 받은 곳부터 이어서 보낸다
    let { res, body } = await api("api/uploads", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: file.name || "video.mp4", size: file.size, skill: currentSkill(), start_sec: start, source_start: sourceStart, number: currentJersey(),
        past: await pastSummary(currentSkill()).catch(() => []) }),
    });
    if (!res.ok) return showError(body.error || "업로드를 시작하지 못했어요.");
    const id = body.upload_id, chunk = body.chunk_size;
    let offset = 0, failures = 0;
    while (offset < file.size) {
      setProgress(`업로드 중… ${Math.round((offset / file.size) * 100)}%`, (offset / file.size) * 0.05);
      try {
        ({ res, body } = await api(`api/uploads/${id}?offset=${offset}`, {
          method: "PUT", headers: { "Content-Type": "application/octet-stream" },
          body: file.slice(offset, offset + chunk),
        }));
      } catch (e) {
        if (e instanceof NeedCode) throw e;
        res = { ok: false, status: 0 };
      }
      if (res.ok) { offset = body.received; failures = 0; }
      else if (res.status === 409 && typeof body.received === "number") offset = body.received;
      else if (res.status === 0 && ++failures < 5) await new Promise((r) => setTimeout(r, 1500 * failures));
      else return showError(body.error || "업로드가 끊겼어요. 인터넷 연결을 확인하고 다시 올려 주세요.");
    }
    ({ res, body } = await api(`api/uploads/${id}/complete`, { method: "POST" }));
    if (!res.ok) return showError(body.error || "업로드를 마치지 못했어요.");
    remember(body.job_id, currentSkill());
    location.hash = `#/job/${body.job_id}`;
  } catch (e) { handleError(e); }
}

// ---------- 진행 / 결과 ----------
function setProgress(stage, frac) {
  const s = document.getElementById("stage"), b = document.getElementById("bar");
  if (!s || !b) return;
  s.textContent = stage;
  b.style.width = `${Math.max(2, Math.round(frac * 100))}%`;
  b.parentElement.setAttribute("aria-valuenow", Math.round(frac * 100));
}
function showError(msg, title = "분석하지 못했어요") {
  if (!document.getElementById("progress-error")) app.replaceChildren(fromTemplate("tpl-progress"));
  document.getElementById("stage").textContent = title;
  const e = document.getElementById("progress-error");
  e.textContent = msg; e.hidden = false;
  document.getElementById("progress-note").hidden = true;
  document.querySelector(".bar").hidden = true;
  document.getElementById("progress-back").hidden = false;
}

async function showJob(id) {
  const saved = await localGet(id);
  if (saved) {
    renderResult(id, saved, true);
    refreshCoach(id, saved);
    return;
  }
  if (!document.getElementById("stage")) app.replaceChildren(fromTemplate("tpl-progress"));
  let body;
  try {
    const r = await api(`api/jobs/${id}`);
    body = r.body;
    if (r.res.status === 404) {
      const kept = await localGet(`m:${id}`);       // 경기 분석: 이 기기에 저장해 둔 결과가 있으면 그걸 보여 준다
      if (kept?.match) {
        renderMatch(id, { kind: "match", state: "done", match: kept.match, can_rerender: false, highlight_missing: !!kept.match.highlight });
        app.prepend(el("p", { class: "error" }, "서버에서 이 경기 결과가 지워져서, 이 기기에 저장해 둔 결과를 보여 드려요. 보기만 되고 고치기·모음 영상은 안 돼요."));
        return;
      }
      forget(id); forgetMatch(id); return showError("분석 결과를 찾을 수 없어요. 서버에서 지워진 결과예요.");
    }
    if (!r.res.ok) throw new Error();
  } catch (e) {
    if (e instanceof NeedCode) throw e;
    pollTimer = setTimeout(() => showJob(id).catch(handleError), 3000);
    return setProgress("서버 응답을 기다리는 중…", 0.05);
  }
  if (body.kind === "match") {
    if (body.match && (body.state === "done" || body.match.highlight_pending)) {   // 점수는 먼저
      // 서버가 다시 시작돼 결과를 잃어도 다시 볼 수 있게 이 기기에도 저장
      idbDo("readwrite", (st) => st.put({ id: `m:${id}`, at: Date.now(), match: body.match })).catch(() => {});
      renderMatch(id, body);
      if (body.persistent === false) app.prepend(el("p", { class: "error" },
        "⚠ 서버의 결과 보관 폴더(Cloud Storage)가 연결되어 있지 않아요. 서버가 다시 시작되면 결과가 지워질 수 있어요(이 기기에는 저장돼요)."));
      return;
    }
    if (body.state === "error") return showError(body.error);
    if (body.settings && !document.getElementById("m-live") && ["uploading", "queued", "running"].includes(body.state)) {
      app.append(matchLiveCard({ us: "우리팀", them: "상대팀", our_side: "near", set_no: null, ...body.settings }, id).el);
    }
    const note = document.getElementById("progress-note");
    if (note) note.textContent = "한 세트 영상은 분석에 5~10분 걸려요. 이 화면을 닫아도 '경기 분석' 탭의 '최근 경기 분석'에서 다시 볼 수 있어요.";
    const waitingM = body.state === "queued" && body.queue_position > 0 ? ` (앞에 ${body.queue_position}개 대기)` : "";
    setProgress(`${body.stage || "분석 준비 중"}…${waitingM}`, 0.05 + (body.progress || 0) * 0.95);
    pollTimer = setTimeout(() => showJob(id).catch(handleError), 2000);
    return;
  }
  if (body.state === "done") {
    const notice = body.error;               // 고정밀 재분석이 실패해 기존 결과를 그대로 보여 주는 경우
    delete body.error;
    let stored = true;
    try { await saveLocal(id, body); } catch (e) { stored = false; console.warn("이 기기에 저장하지 못함", e); }
    const list = history(), h = list.find((x) => x.id === id);
    if (h && body.report?.skill_name && h.name !== body.report.skill_name) {     // 최근 분석 목록에 '플로터 서브' 등으로 표시
      h.name = body.report.skill_name; h.skill = body.report.skill || h.skill;
      localStorage.setItem(HISTORY_KEY, JSON.stringify(list));
    }
    renderResult(id, { ...body, at: h?.at }, stored);
    if (notice) app.prepend(el("p", { class: "error" }, `고정밀 다시 분석에 실패해 기존 결과를 보여 드려요. ${notice}`));
    return;
  }
  if (body.state === "error") return showError(body.error);
  if (body.state === "choose") return renderChoose(id, body.candidates || [], body.scenes || [], body.error, body.skill, body.guess, body.wide, body.target);
  const waiting = body.state === "queued" && body.queue_position > 0 ? ` (앞에 ${body.queue_position}개 대기)` : "";
  setProgress(`${body.stage || "분석 중"}…${waiting}`, 0.05 + (body.progress || 0) * 0.95);
  pollTimer = setTimeout(() => showJob(id).catch(handleError), 1000);
}

// 이 기기에 저장된 결과도 코치가 나중에 남긴 코멘트·영상, 내 평가가 보이도록 개선점만 새로 받아 온다
async function refreshCoach(id, saved) {
  try {
    const r = await api(`api/jobs/${id}`);
    const fresh = r.res.ok && r.body.state === "done" ? r.body.coach : null;
    if (!fresh || JSON.stringify(fresh.improvements) === JSON.stringify(saved.coach.improvements)) return;
    saved.coach = fresh;
    await idbDo("readwrite", (st) => st.put(saved));
    if (location.hash === `#/job/${id}`) { const y = window.scrollY; renderResult(id, saved, true); window.scrollTo(0, y); }
  } catch {}
}

// ---------- 선수 고르기: 여러 명이 찍혔을 때 ----------
let chosenSkill = null;     // 선수 고르는 화면에서 정한 기술

// 분석할 기술 표시·바꾸기 + 영상 동작이 다른 기술로 보이면 안내
function skillBar(skill, guess, onChange) {
  const bar = el("div", { class: "skill-bar" });
  const paint = () => {
    const cur = chosenSkill || skill;
    const mismatch = guess && !(guess.fits || []).includes(cur);
    bar.replaceChildren(...[
      el("p", { class: "pick-title" }, "분석할 기술: ", el("b", {}, skillOf(cur).name),
        el("span", { class: "muted small" }, " — 다르면 아래에서 바꿔 주세요")),
      el("div", { class: "chips skills" }, Object.entries(SKILLS).map(([k, info]) =>
        el("button", { class: `chip ${k === cur ? "on" : ""}`, type: "button", "data-skill": k,
          onclick: () => { chosenSkill = k; paint(); onChange(k); } }, info.name))),
      mismatch ? el("div", { class: "guess" },
        el("p", {}, "🤔 이 영상은 ", el("b", {}, guess.name), " 동작으로 보여요. ", guess.reason),
        el("div", {},
          el("button", { class: "btn", type: "button", onclick: () => { chosenSkill = guess.skill; paint(); onChange(guess.skill); } },
            `${guess.name}(으)로 분석하기`),
          el("button", { class: "btn ghost", type: "button", onclick: () => { guess = null; paint(); } },
            `${skillOf(cur).name} 그대로`))) : null,
    ].filter(Boolean));
  };
  paint();
  return bar;
}

async function sendChoice(id, payload) {
  const precise = document.getElementById("precise")?.checked || false;
  const { res, body } = await api(`api/jobs/${id}/choose`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...payload, precise, ...(chosenSkill ? { skill: chosenSkill } : {}) }),
  });
  if (!res.ok) throw new Error(body.error || "선택하지 못했어요. 다시 해 주세요.");
  if (chosenSkill) remember(id, chosenSkill);
  app.replaceChildren(fromTemplate("tpl-progress"));
  setProgress("선택한 선수를 분석하는 중…", 0.86);
  pollTimer = setTimeout(() => showJob(id).catch(handleError), 800);
}

function renderChoose(id, candidates, scenes, failed, skill, guess, wide = false, target = null) {
  if (renderChoose.lastId !== id) chosenSkill = null;     // 다른 영상이면 새로 시작
  renderChoose.lastId = id;
  const sk = skillOf(chosenSkill || skill);
  const bar = skillBar(skill, guess, () => {
    const t = document.getElementById("choose-what");
    if (t) t.textContent = skillOf(chosenSkill).name;
  });
  const img = (name) => `api/jobs/${id}/images/${name}`;
  const err = el("p", { class: "error", hidden: true });
  // 방금 고른 선수를 끝까지 따라가지 못했으면, 다시 고를 수 있게 이 화면으로 돌아온다
  const failNote = failed ? el("p", { class: "error" }, "⚠ ", failed,
    " 🔍 고정밀 모드를 켜고 다시 해 봐도 좋아요.") : null;
  const pick = async (n, button) => {
    document.querySelectorAll(".cand").forEach((b) => { b.disabled = true; });
    button.classList.add("picked");
    try {
      await sendChoice(id, { candidate: n - 1 });
    } catch (e) {
      if (e instanceof NeedCode) return handleError(e);
      document.querySelectorAll(".cand").forEach((b) => { b.disabled = false; b.classList.remove("picked"); });
      err.textContent = e.message; err.hidden = false;
    }
  };
  const manual = scenes.length ? renderManualPick(id, scenes) : null;
  const wideNote = wide ? el("p", { class: "wide-note" }, "🏟 ", el("b", {}, "풀샷 영상"),
    "이라 선수가 작게 찍혀, 고해상도로 확대해서 선수를 찾았어요. 고른 선수는 자동으로 고정밀 분석해요(1~2분).") : null;
  const found = target ? candidates.find((c) => c.number === target) : null;
  const numberNote = !target ? null : found
    ? el("p", { class: "wide-note" }, "🔢 등번호 ", el("b", {}, `${target}번`), `을 읽어 후보 ${found.n}(으)로 찾았어요. 맞는지 사진으로 확인해 주세요.`)
    : el("p", { class: "wide-note" }, "🔢 등번호 ", el("b", {}, `${target}번`),
      "을 찾지 못했어요. 등이 보이는 장면이 짧거나 번호가 작게 찍히면 못 읽을 수 있어요. 아래에서 직접 골라 주세요.");
  const preciseBox = wide ? null : el("label", { class: "precise" },
    el("input", { type: "checkbox", id: "precise" }),
    el("span", {}, el("b", {}, "🔍 고정밀 모드"), " — 선수가 작거나 팔이 잘 안 잡히는 영상에 써 보세요. 더 정확하지만 시간이 1.5~2배 걸려요."));
  if (!candidates.length) {
    return app.replaceChildren(el("section", { class: "card choose" },
      el("h2", {}, "선수를 직접 지정해 주세요"), bar, failNote, wideNote, numberNote,
      el("p", { class: "muted small" }, "자동으로 선수를 찾지 못했어요. 장면을 넘겨 선수가 잘 보이는 장면에서 선수 몸을 눌러 주세요."),
      preciseBox, manual));
  }
  const manualCard = manual ? el("section", { class: "card choose", hidden: !failed }, manual) : null;
  const toggle = manual && !failed ? el("button", { class: "btn ghost manual-toggle", type: "button", onclick: () => {
    manualCard.hidden = false; toggle.hidden = true;
    manualCard.scrollIntoView({ behavior: "smooth", block: "start" });
  } }, "원하는 선수가 없어요 → 직접 지정하기") : null;
  app.replaceChildren(...[
    el("section", { class: "card choose" },
      el("h2", {}, candidates.length === 1 ? "이 선수를 분석할까요?" : "분석할 선수를 골라 주세요"),
      bar,
      failNote,
      wideNote,
      numberNote,
      candidates.length === 1
        ? el("p", { class: "muted small" }, "맞으면 선수 사진을 누르세요. 다른 선수라면 아래 ", el("b", {}, "직접 지정하기"), "를 눌러 주세요.")
        : el("p", { class: "muted small" }, `영상에서 ${candidates.length}명을 찾았어요. `, el("b", { id: "choose-what" }, sk.name), "를 한 선수를 누르세요. ",
          el("b", {}, "추천"), "은 점프와 팔 동작을 보고 고른 선수예요."),
      el("button", { class: "overview", type: "button", onclick: () => openViewer(img("people.jpg"), "번호가 붙은 사람이 후보예요") },
        el("img", { src: img("people.jpg"), alt: "후보 선수 위치" })),
      preciseBox,
      el("div", { class: "cands" }, candidates.map((c) =>
        el("button", { class: `cand ${c.recommended ? "rec" : ""}`, type: "button", onclick: (e) => pick(c.n, e.currentTarget) },
          el("img", { src: img(c.image), alt: `${c.n}번 선수` }),
          el("span", { class: "cand-label" }, `후보 ${c.n}`, c.recommended ? el("span", { class: "badge rec" }, "추천") : null,
            c.number ? el("span", { class: "badge jersey" }, `등번호 ${c.number}`) : null),
          el("span", { class: "muted small" }, `${Number(c.time_sec).toFixed(1)}초에 ${c.touch ? "🏐 공 터치" : "점프"}`)))),
      err,
      toggle),
    manualCard,
  ].filter(Boolean));
}

// 직접 지정: 장면을 넘기며 선수가 잘 보이는 장면에서 선수 몸을 누른다
function renderManualPick(id, scenes) {
  const firstTouch = scenes.findIndex((s) => s.touch);
  let k = firstTouch >= 0 ? firstTouch : Math.floor(scenes.length / 2), mark = null;
  const picture = el("img", { alt: "장면", draggable: "false" });
  const dot = el("span", { class: "tap-dot", hidden: true });
  const time = el("span", { class: "scene-time" });
  const go = el("button", { class: "btn", type: "button", disabled: true }, "이 선수 분석하기");
  const err = el("p", { class: "error", hidden: true });
  const show = () => {
    picture.src = `api/jobs/${id}/images/${scenes[k].image}`;
    time.textContent = `${k + 1} / ${scenes.length} 장면 · ${scenes[k].time_sec}초${scenes[k].touch ? " · 🏐 공 맞은 순간(빨간 원)" : ""}`;
    mark = null; dot.hidden = true; go.disabled = true;
  };
  const stage = el("div", { class: "tap-stage", onclick: (e) => {
    const r = picture.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    mark = { x, y };
    dot.style.left = `${x * 100}%`; dot.style.top = `${y * 100}%`; dot.hidden = false; go.disabled = false;
  } }, picture, dot);
  const step = (d) => { k = (k + d + scenes.length) % scenes.length; show(); };
  go.addEventListener("click", async () => {
    go.disabled = true; err.hidden = true;
    try {
      await sendChoice(id, { frame: scenes[k].frame, x: Number(mark.x.toFixed(4)), y: Number(mark.y.toFixed(4)) });
    } catch (e) {
      if (e instanceof NeedCode) return handleError(e);
      go.disabled = false; err.textContent = e.message; err.hidden = false;
    }
  });
  show();
  return el("div", { class: "manual" },
    el("h3", {}, "직접 지정하기"),
    el("p", { class: "muted small" }, "① ◀ ▶ 로 장면을 넘겨 선수가 잘 보이는 장면을 고르고 ② 그 선수의 몸을 눌러 주세요."),
    firstTouch >= 0 ? el("p", { class: "muted small" }, "🏐 공을 따라가 공이 맞은 순간을 찾았어요. 빨간 원(공) 바로 옆에서 공을 친 선수를 누르면 돼요.") : null,
    stage,
    el("div", { class: "scene-nav" },
      el("button", { class: "btn ghost", type: "button", onclick: () => step(-1), "aria-label": "이전 장면" }, "◀"),
      time,
      el("button", { class: "btn ghost", type: "button", onclick: () => step(1), "aria-label": "다음 장면" }, "▶")),
    el("div", { class: "actions" }, go),
    err);
}

// ---------- 슬로우 모션 + 장면별 코멘트 ----------

function renderMotion(report, coach, src, serverSrc, editId = null) {
  const m = report.motion;
  if (!m || !src) return null;
  const fixBy = {};
  for (const imp of coach.improvements || []) for (const k of imp.covers?.length ? imp.covers : [imp.related_metric]) if (k) fixBy[k] = imp.how_to_fix;
  const cues = phasesOf(report)
    .map(([k, label]) => ({ k, label, f: report.phases?.[k]?.frame }))
    .filter((c) => c.f != null && c.f < m.frames)
    .sort((a, b) => a.f - b.f)
    .map((c) => ({ ...c, t: c.f / m.fps, items: [] }));
  const tol = 0.6 / m.fps;           // 영상 이동은 프레임 단위라 약간의 오차를 허용
  if (cues.length) {
    for (const mt of report.metrics) {
      if (mt.frame == null || mt.value == null || mt.status === "unknown") continue;
      const near = cues.reduce((b, c) => (Math.abs(c.f - mt.frame) < Math.abs(b.f - mt.frame) ? c : b), cues[0]);
      near.items.push(mt);
    }
  }

  const video = el("video", { src, playsinline: true, muted: true, preload: "auto" });
  video.muted = true;
  const videoErr = el("p", { class: "error", hidden: true });
  video.addEventListener("error", () => {
    // 기기에 저장된 영상이 깨졌으면 서버에서 다시 받아 본다. 그래도 안 되면 이유를 보여 준다
    if (serverSrc && video.src !== new URL(serverSrc, location.href).href) { video.src = serverSrc; video.load(); return; }
    const code = video.error?.code;
    videoErr.textContent = code === 4
      ? "이 브라우저에서 영상을 열지 못했어요(형식 문제). 크롬이나 엣지 최신 버전에서 열어 주세요. [코드 4]"
      : `영상을 불러오지 못했어요. 새로고침해 보세요. 오래된 결과면 서버에서 영상이 지워졌을 수 있어요. [코드 ${code ?? "?"}]`;
    videoErr.hidden = false;
  });
  const caption = el("div", { class: "caption" });
  const playBtn = el("button", { class: "btn", type: "button" }, "▶ 재생");
  const autoStop = el("input", { type: "checkbox", checked: true });
  let speed = 0.5, current = null, lastT = 0, resumeTimer = null, playFrom = 0, playErr = "", holding = false, playId = 0;

  const showCue = (c, hold = 0) => {
    current = c;
    holding = hold > 0;
    chips.forEach((b) => b.classList.toggle("on", b.dataset.k === c?.k));
    if (!c) { caption.replaceChildren(el("p", { class: "muted" }, "▶ 재생을 누르면 느리게 보면서 장면마다 코멘트를 보여 드려요.")); return; }
    caption.replaceChildren(
      hold ? el("p", { class: "cap-hold" }, `⏸ 장면 설명 중 — ${Math.round(hold / 1000)}초 뒤 이어서 재생해요`) : "",
      el("b", { class: "cap-title" }, c.label),
      c.items.length ? el("ul", {}, c.items.map((mt) => el("li", {},
        el("span", { class: `dot ${mt.status}` }), el("b", {}, mt.name), ` ${formatValue(mt)} · ${STATUS_TEXT[mt.status]}`,
        mt.confidence === "low" ? el("span", { class: "badge" }, "참고용") : null,
        mt.confidence === "3d" ? el("span", { class: "badge b3d" }, "3D 추정") : null,
        el("div", { class: "muted small" }, mt.feedback),
        fixBy[mt.key] ? el("div", { class: "cap-fix" }, "💡 ", fixBy[mt.key]) : null)))
        : el("p", { class: "muted small" }, "이 장면에서 잰 항목은 없어요. 자세를 눈으로 확인해 보세요."));
  };
  const seek = (c) => {
    playId++;
    clearTimeout(resumeTimer);
    video.pause();
    video.currentTime = c.t + tol / 2;
    lastT = c.t + tol;
    showCue(c);
  };
  const chips = cues.map((c) => el("button", { class: "chip", type: "button", "data-k": c.k, onclick: () => seek(c) }, c.label,
    (report.corrected || []).includes(c.k) ? el("span", { class: "badge fixed", title: "직접 고친 장면" }, "✏️") : null));
  const speeds = [0.25, 0.5, 1].map((v) => el("button", { class: `chip ${v === speed ? "on" : ""}`, type: "button", onclick: (e) => {
    speed = v; video.playbackRate = v;
    speeds.forEach((b) => b.classList.toggle("on", b === e.currentTarget));
  } }, v === 1 ? "보통" : `${v}배`));

  video.addEventListener("loadedmetadata", () => { video.playbackRate = speed; });
  video.addEventListener("play", () => { playBtn.textContent = "❚❚ 멈춤"; });
  video.addEventListener("pause", () => { playBtn.textContent = holding ? "▶ 이어서 재생" : "▶ 재생"; });
  video.addEventListener("ended", () => { playBtn.textContent = "↺ 다시 보기"; });
  video.addEventListener("timeupdate", () => {
    const t = video.currentTime;
    const crossed = cues.find((c) => lastT < c.t - tol && c.t - tol <= t);
    const active = [...cues].reverse().find((c) => c.t - tol <= t) || null;
    if (active !== current) showCue(active);
    // 중요한 장면에서 잠깐 멈춰 코멘트를 읽게 한다(재생을 누르자마자 멈추면 고장 같아 보이니 시작 직후는 건너뜀)
    if (crossed && autoStop.checked && !video.paused && crossed.t - playFrom > 0.3) {
      const wait = crossed.items.length ? 3000 : 1200;
      video.pause();
      video.currentTime = crossed.t + tol / 2;
      showCue(crossed, wait);
      playBtn.textContent = "▶ 이어서 재생";
      resumeTimer = setTimeout(() => play(), wait);
    }
    lastT = t;
  });
  const play = () => {
    clearTimeout(resumeTimer);
    const id = ++playId;
    videoErr.hidden = true;
    playFrom = video.currentTime;
    video.playbackRate = speed;
    playErr = "";
    video.play().catch((e) => { playErr = `${e.name}: ${e.message}`; });
    // 눌렀는데 영상이 움직이지 않으면 이유를 화면에 보여 준다(원인을 찾기 위한 정보)
    setTimeout(() => {
      if (id !== playId || video.currentTime > playFrom + 0.01 || holding || video.ended) return;
      videoErr.textContent = `재생이 시작되지 않았어요. 새로고침(Ctrl+Shift+R) 후 다시 눌러 보세요. ` +
        `[상태 ${video.paused ? "멈춤" : "재생"}/${video.readyState}/${video.networkState}${video.error ? `/오류${video.error.code}` : ""}${playErr ? ` · ${playErr}` : ""}]`;
      videoErr.hidden = false;
    }, 2000);
  };
  playBtn.addEventListener("click", () => {
    if (video.ended) { video.currentTime = 0; lastT = 0; }
    if (video.paused) play(); else { playId++; clearTimeout(resumeTimer); video.pause(); showCue(current); }
  });
  video.addEventListener("click", () => playBtn.click());
  showCue(null);
  const editor = editId ? momentEditor(editId, report, m, video, () => { playId++; clearTimeout(resumeTimer); }, caption) : null;

  return el("section", { class: "card motion" },
    el("h2", {}, "🎬 슬로우 모션"),
    el("p", { class: "muted small" }, `${(report.skill === "serve" && report.kind === "jump") ? "토스부터 착지까지" : skillOf(report.skill).span || "동작"} ${m.duration}초 구간이에요. 장면 버튼을 누르면 그 순간으로 이동해요.`),
    el("div", { class: "player" }, video),
    videoErr,
    editor,
    el("div", { class: "chips" }, chips),
    el("div", { class: "motion-controls" }, playBtn,
      el("div", { class: "chips" }, speeds),
      el("label", { class: "small" }, autoStop, " 장면마다 멈춤")),
    caption);
}

// ✏️ 장면 고치기: 슬로우 영상을 한 장면씩 넘겨 도약·타점·착지 등을 직접 정한다.
// 고친 장면은 정답 데이터로 모여 프로그램 정확도를 재고 고치는 데 쓰이고, 원본이 남아 있으면 그 장면으로 다시 계산한다.
function momentEditor(id, report, m, video, stopPlayback, caption) {
  const fps = report.video?.fps || m.fps;
  const known = Object.values(report.phases || {}).find((p) => p && p.frame != null && p.time_sec != null);
  if (!known) return null;
  const start = known.time_sec - known.frame / fps;                     // 슬로우 영상 첫 장면의 원래 영상 시각
  const keys = phasesOf(report).filter(([k]) => report.phases?.[k]?.frame != null || ["takeoff", "contact", "landing"].includes(k));
  const chosen = {};                                                    // 단계 → 슬로우 영상 장면 번호
  const frameNow = () => Math.min(m.frames - 1, Math.max(0, Math.floor(video.currentTime * m.fps + 1e-3)));
  const timeOf = (f) => Math.round((start + f / fps) * 1000) / 1000;
  const goFrame = (f) => {
    stopPlayback();
    video.pause();
    video.currentTime = (Math.min(m.frames - 1, Math.max(0, f)) + 0.5) / m.fps;
  };
  const now = el("b", {});
  const showNow = () => { now.textContent = `${frameNow() + 1} / ${m.frames}장면 · ${timeOf(frameNow()).toFixed(2)}초`; };
  video.addEventListener("timeupdate", showNow);
  video.addEventListener("seeked", showNow);

  const rows = keys.map(([k, label]) => {
    const auto = report.phases?.[k]?.frame;
    const val = el("span", { class: "muted small moment-val" });
    const look = el("button", { class: "chip ghost", type: "button", onclick: () => goFrame(chosen[k] ?? auto) }, "보기");
    const undo = el("button", { class: "chip ghost", type: "button", onclick: () => { delete chosen[k]; show(); } }, "되돌리기");
    const show = () => {
      const f = chosen[k] ?? auto;
      val.textContent = f == null ? "못 찾음" : `${timeOf(f).toFixed(2)}초${chosen[k] != null ? " ✏️" : ""}`;
      row.classList.toggle("changed", chosen[k] != null);
      look.hidden = f == null;
      undo.hidden = chosen[k] == null;
    };
    const row = el("div", { class: "moment-row" },
      el("span", { class: "moment-name" }, label.replace(/^\d+\. /, "")), val,
      el("button", { class: "chip", type: "button", onclick: () => { chosen[k] = frameNow(); show(); } }, "지금 장면"),
      look, undo);
    show();
    return row;
  });
  const keep = el("input", { type: "checkbox" });
  const msg = el("p", { class: "small", hidden: true });
  const save = el("button", { class: "btn", type: "button" }, "고친 장면으로 다시 계산");
  save.addEventListener("click", async () => {
    const moments = Object.fromEntries(Object.entries(chosen).map(([k, f]) => [k, timeOf(f)]));
    if (!Object.keys(moments).length) { msg.textContent = "먼저 고칠 장면에서 '지금 장면'을 눌러 주세요."; msg.hidden = false; return; }
    save.disabled = true;
    try {
      const { res, body } = await api(`api/jobs/${id}/moments`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ moments, keep_video: keep.checked }) });
      if (!res.ok) throw new Error(body.error || "저장하지 못했어요.");
      if (body.reanalyzing) {
        await localDel(id);              // 이 기기에 저장된 예전 결과 대신 새 결과를 받도록
        app.replaceChildren(fromTemplate("tpl-progress"));
        setProgress("고친 장면으로 다시 계산하는 중…", 0.86);
        pollTimer = setTimeout(() => showJob(id).catch(handleError), 800);
        return;
      }
      if (body.recomputed) {            // 원본은 지워졌지만 보관한 뼈대 좌표로 수치를 다시 계산했다
        await localDel(id);
        return showJob(id).catch(handleError);
      }
      msg.textContent = "✓ 고친 장면을 저장했어요. 이 결과는 원본 영상과 뼈대 좌표가 없어 수치는 다시 계산하지 못했지만, 정확도를 높이는 데 쓰여요.";
      msg.hidden = false;
    } catch (e) {
      if (e instanceof NeedCode) return handleError(e);
      msg.textContent = e.message; msg.hidden = false;
    }
    save.disabled = false;
  });
  const body = el("div", { class: "moment-body", hidden: true },
    el("p", { class: "muted small" }, "◀ ▶로 한 장면씩 넘겨, 맞는 장면에서 '지금 장면'을 누르세요. ",
      "타점은 손이 공에 닿는 순간, 도약은 마지막 발이 바닥에서 떨어지는 순간, 착지는 발이 처음 닿는 순간이에요."),
    el("div", { class: "motion-controls" },
      el("button", { class: "btn ghost", type: "button", onclick: () => goFrame(frameNow() - 1) }, "◀ 한 장면"),
      el("button", { class: "btn ghost", type: "button", onclick: () => goFrame(frameNow() + 1) }, "한 장면 ▶"), now),
    rows,
    el("label", { class: "small keep" }, keep, " 이 영상을 분석 정확도를 높이는 데 쓰도록 보관해도 좋아요 (선택, 다른 곳에 공개하지 않아요)"),
    el("div", {}, save), msg);
  const toggle = el("button", { class: "btn ghost", type: "button", onclick: () => {
    body.hidden = !body.hidden;
    caption.hidden = !body.hidden;           // 고치는 동안엔 장면 설명을 숨겨 영상과 버튼이 한 화면에 보이게
    toggle.textContent = body.hidden ? "✏️ 장면이 틀렸나요? 직접 고치기" : "닫기";
    if (!body.hidden) { goFrame(frameNow()); showNow(); }
  } }, "✏️ 장면이 틀렸나요? 직접 고치기");
  return el("div", { class: "moment-edit" }, toggle, body);
}

// 🔊 코칭 듣기: 휴대폰·PC에 들어 있는 음성으로 총평·고칠 점·다음 연습을 읽어 준다(무료, 인터넷 불필요)
function speakButton(coach) {
  if (!("speechSynthesis" in window)) return null;
  const text = [coach.summary,
    ...(coach.improvements || []).slice(0, 3).map((imp, i) => `${i + 1}번째 고칠 점, ${imp.title}. ${imp.how_to_fix}`),
    coach.focus_next_session ? `다음 연습에서는 ${coach.focus_next_session}` : ""]
    .filter(Boolean).join(" ").replace(/[()[\]→·*#]/g, " ");
  const btn = el("button", { class: "btn ghost speak", type: "button", "aria-label": "코칭 듣기" }, "🔊 듣기");
  btn.addEventListener("click", () => {
    const sy = window.speechSynthesis;
    if (sy.speaking) { sy.cancel(); btn.textContent = "🔊 듣기"; return; }
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "ko-KR"; u.rate = 1.0;
    const ko = sy.getVoices().find((v) => v.lang?.startsWith("ko"));
    if (ko) u.voice = ko;
    u.onend = u.onerror = () => { btn.textContent = "🔊 듣기"; };
    btn.textContent = "⏹ 멈추기";
    sy.speak(u);
  });
  return btn;
}

function formatValue(m) {
  const v = Number(m.value);
  if (m.unit.startsWith("°")) return `${Math.round(v)}°`;
  if (m.unit.startsWith("%")) return `${Math.round(v)}%`;
  if (m.unit.startsWith("초")) return `${v > 0 ? "+" : ""}${v.toFixed(2)}초`;
  if (m.unit.startsWith("몸통")) return `몸통 ×${v.toFixed(2)}`;
  return `${v} ${m.unit}`;
}

function openViewer(src, caption) {
  const d = document.getElementById("viewer");
  document.getElementById("viewer-img").src = src;
  document.getElementById("viewer-img").alt = caption;
  document.getElementById("viewer-caption").textContent = caption;
  d.showModal();
}

// ---------- 개선점 카드: 보이는 모습 → 원인 → 훈련 순서 → 영상 → 평가 ----------
const VIDEO_LABEL = { coach: "▶ 코치 추천", search: "▶ 유튜브 영상", shorts: "▶ 쇼츠로 짧게" };
const REASONS = { wrong: "내 동작과 맞지 않아요", unclear: "설명이 어려워요", other: "기타" };
function videoLinks(imp) {
  const vids = imp.videos?.length ? imp.videos
    : [{ kind: "search", title: imp.drill.youtube_search, url: `https://www.youtube.com/results?search_query=${encodeURIComponent(imp.drill.youtube_search)}` }];
  return el("div", { class: "videos" }, vids.map((v) =>
    el("a", { class: `btn yt ${v.kind}`, target: "_blank", rel: "noopener", href: v.url, title: v.title },
      VIDEO_LABEL[v.kind] || "▶ 영상", v.kind === "coach" ? el("span", { class: "vt" }, v.title) : null)));
}

function voteBox(id, imp, skill) {
  const key = imp.key || imp.related_metric;
  if (!key) return null;
  const box = el("div", { class: "vote" });
  const send = async (vote, reason = "", note = "") => {
    box.classList.add("busy");
    try {
      const { res, body } = await api(`api/jobs/${id}/feedback`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key, vote, reason, note, title: imp.title }),
      });
      if (!res.ok) throw new Error(body.error);
      imp.my_vote = vote;
      paint(vote === "up" ? "고마워요! 코치 학습에 반영할게요." : "알려 주셔서 고마워요. 코치가 확인하고 진단을 고칠게요.");
    } catch (e) {
      paint(e instanceof NeedCode ? "접속 코드를 다시 입력한 뒤 보내 주세요." : "지금은 보낼 수 없어요. 이 결과가 서버에서 지워졌을 수 있어요.");
    } finally { box.classList.remove("busy"); }
  };
  const paint = (msg) => {
    const done = imp.my_vote;
    box.replaceChildren(...[
      el("span", { class: "muted small" }, "이 진단이 내 동작과 맞나요?"),
      el("button", { class: `chip ${done === "up" ? "on" : ""}`, type: "button", onclick: () => send("up") }, "👍 맞아요"),
      el("button", { class: `chip ${done === "down" ? "on" : ""}`, type: "button", onclick: () => form() }, "👎 아니에요"),
      msg ? el("p", { class: "muted small thanks" }, msg) : null].filter(Boolean));
  };
  const form = () => {
    const sel = el("select", {}, Object.entries(REASONS).map(([k, v]) => el("option", { value: k }, v)));
    const note = el("textarea", { rows: 2, maxlength: 500, placeholder: "어떤 점이 다른가요? (선택) 예: 착지는 무릎을 굽혔어요" });
    box.replaceChildren(el("div", { class: "vote-form" }, sel, note,
      el("div", {}, el("button", { class: "btn", type: "button", onclick: () => send("down", sel.value, note.value) }, "보내기"),
        el("button", { class: "btn ghost", type: "button", onclick: () => paint() }, "취소"))));
  };
  paint();
  return box;
}

function renderFix(id, imp, i, skill, readOnly = false) {
  const all = imp.plan?.length ? imp.plan : imp.drill.steps;
  const dose = all.find((st) => st.startsWith("분량:"))?.slice(3).trim() || (imp.plan?.length ? "" : imp.drill.dose);
  const plan = all.filter((st) => !st.startsWith("분량:"));
  return el("article", { class: `fix ${imp.confidence === "low" ? "low" : ""}` },
    el("div", { class: "fix-head" },
      el("span", { class: "num" }, i + 1),
      el("h3", {}, imp.title, imp.confidence === "low" ? el("span", { class: "badge" }, "참고용") : null,
        imp.confidence === "3d" ? el("span", { class: "badge b3d" }, "3D 추정") : null,
        imp.covers?.length > 1 ? el("span", { class: "badge root" }, "원인 진단") : null)),
    el("p", {}, el("span", { class: "label" }, "지금 보이는 모습"), imp.problem),
    imp.cause ? el("p", { class: "cause" }, el("span", { class: "label" }, "🔎 원인으로 보이는 것"), imp.cause) : null,
    el("p", {}, el("span", { class: "label" }, "왜 중요한가"), imp.why_it_matters),
    el("div", { class: "cue" }, imp.how_to_fix),
    el("div", { class: "plan" },
      el("p", { class: "plan-title" }, "🏋 이렇게 훈련해 보세요", dose ? el("span", { class: "muted small" }, ` (${dose})`) : null),
      el("ol", {}, plan.map((st) => el("li", {}, st.replace(/^\d+단계:\s*/, ""))))),
    imp.check ? el("p", { class: "check" }, el("span", { class: "label" }, "✔ 나아졌는지 확인하는 법"), imp.check) : null,
    imp.myth ? el("p", { class: "myth" }, el("span", { class: "label" }, "⚠ 흔한 잘못된 교정"), imp.myth) : null,
    imp.coach_notes?.length ? el("div", { class: "coach-notes" },
      el("p", { class: "plan-title" }, "🧑‍🏫 코치 코멘트"), el("ul", {}, imp.coach_notes.map((n) => el("li", {}, n)))) : null,
    videoLinks(imp),
    readOnly ? null : voteBox(id, imp, skill));
}

// shared: 공유 링크로 연 결과(보기 전용). base: 사진·영상을 받아 올 서버 주소
function renderResult(id, data, stored = false, shared = null) {
  const { report, coach } = data;
  const base = shared ? `api/shared/${shared}` : `api/jobs/${id}`;
  const blobUrls = {};
  for (const [name, blob] of Object.entries(data.images || {})) {
    blobUrls[name] = URL.createObjectURL(blob);
    objectUrls.push(blobUrls[name]);
  }
  const img = (name) => blobUrls[name] || `${base}/images/${name}`;
  const when = data.at ? new Date(data.at).toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "short" }) : null;
  const arm = report.hitting_arm === "right" ? "오른팔" : "왼팔";
  const contactT = report.phases?.contact?.time_sec;

  const frames = phasesOf(report).filter(([k]) => report.images?.[k]).map(([k, label]) =>
    el("button", { class: "frame", type: "button", onclick: () => openViewer(img(report.images[k]), label) },
      el("img", { src: img(report.images[k]), alt: `${label} 장면`, loading: "lazy" }),
      el("span", {}, label, report.phases?.[k]?.time_sec != null ? ` · ${report.phases[k].time_sec}초` : "")));

  const fixes = coach.improvements.map((imp, i) => renderFix(id, imp, i, report.skill, !!shared));

  const metricRows = report.metrics.map((m) =>
    el("tr", {},
      el("th", {}, el("span", { class: `dot ${m.status}`, title: STATUS_TEXT[m.status] }), m.name,
        m.confidence === "low" ? el("span", { class: "badge" }, "참고용") : null,
        m.confidence === "3d" ? el("span", { class: "badge b3d", title: "옆이 아닌 방향의 영상이라 3D 자세 추정으로 계산 (±10~15°)" }, "3D 추정") : null),
      el("td", { class: "val" }, m.status === "unknown" || m.value === null ? "–" : formatValue(m)),
      el("td", { class: "muted small" }, m.reference)));

  const notes = [...(report.warnings || [])];

  app.replaceChildren(...[
    shared ? el("p", { class: "shared-note" }, "📩 공유받은 배구 분석 결과예요.") : null,
    !shared && report.guess && !(report.guess.fits || []).includes(report.skill || "spike") ? el("section", { class: "card guess" },
      el("p", {}, "🤔 이 영상은 ", el("b", {}, report.guess.name), " 동작으로 보여요. ", report.guess.reason,
        " 지금 결과는 ", el("b", {}, report.skill_name || skillOf(report.skill).name), " 기준이라 맞지 않을 수 있어요."),
      el("div", {},
        el("button", { class: "btn", type: "button", onclick: (e) => reanalyze(id, e.currentTarget, report.guess.skill) },
          `${report.guess.name}(으)로 다시 분석`),
        el("button", { class: "btn ghost", type: "button", onclick: (e) => e.currentTarget.closest(".guess").remove() }, "이대로 볼게요"))) : null,
    el("section", { class: "card summary" },
      el("h2", {}, "코치 총평", speakButton(coach)),
      el("p", {}, coach.summary),
      el("div", { class: "meta" }, el("b", {}, report.skill_name || skillOf(report.skill).name), skillOf(report.skill).arms ? "" : ` · 때리는 팔: ${arm}`, contactT != null ? ` · ${(report.phase_order || []).find((p) => p.key === "contact")?.label || "타점"} ${contactT}초` : "",
        report.ball_contact ? el("span", { class: "badge ball", title: "공이 손에 맞는 순간을 공 궤적으로 찾아 맞췄어요" }, "🏐 공 추적으로 확인") : "",
        report.clip_start ? ` · 원본 ${fmtTime(report.clip_start)}부터 (시각은 이 구간 기준)` : "",
        when ? ` · ${when}` : "", report.precise ? " · 🔍 고정밀" : "",
        stored ? el("span", { class: "saved" }, "✓ 이 기기에 저장됨") : null)),

    renderMotion(report, coach, report.motion ? (blobUrls[report.motion.file] || `${base}/media/${report.motion.file}`) : null,
      report.motion ? `${base}/media/${report.motion.file}` : null, shared ? null : id),

    frames.length || report.images_stale?.length ? el("section", { class: "card" },
      el("h2", {}, "동작 단계별 장면"),
      el("p", { class: "muted small" }, `${skillOf(report.skill).arms || "노란 선이 때리는 팔이에요."} 누르면 크게 볼 수 있어요.`),
      report.images_stale?.length ? el("p", { class: "small" }, "✏️ 고친 장면의 사진은 원본 영상이 지워져 새로 만들지 못했어요. 위 슬로우 영상의 장면 버튼으로 확인해 주세요.") : null,
      el("div", { class: "frames" }, frames)) : null,

    coach.strengths.length ? el("section", { class: "card" },
      el("h2", {}, "👍 잘하고 있는 점"),
      el("ul", { class: "strengths" }, coach.strengths.map((s) => el("li", {}, el("b", {}, s.title), s.detail)))) : null,

    fixes.length ? el("section", { class: "card" }, el("h2", {}, "🎯 개선할 점"),
      el("p", { class: "muted small" }, "지금 보이는 모습 → 그 원인 → 원인을 메우는 훈련 순서로 정리했어요. 영상 버튼을 누르면 유튜브에서 바로 볼 수 있어요."),
      fixes) : null,
    el("section", { class: "card growth", id: "growth", hidden: true }),

    el("section", { class: "card focus" }, el("h2", {}, "다음 연습 집중 포인트"), el("p", {}, coach.focus_next_session)),

    el("section", { class: "card" },
      el("h2", {}, "측정값"),
      el("table", { class: "metrics" },
        el("thead", {}, el("tr", {}, el("th", {}, "항목"), el("th", {}, "결과"), el("th", {}, "권장"))),
        el("tbody", {}, metricRows))),

    repsCard(report, shared || data.can_reanalyze === false ? null : id),

    filmingCard(report),

    notes.length || (!report.filming && coach.filming_tips.length) ? el("section", { class: "card" },
      el("h2", {}, "참고"),
      notes.length ? el("ul", { class: "notes" }, notes.map((n) => el("li", {}, "⚠ ", n))) : null,
      !report.filming && coach.filming_tips.length ? el("ul", { class: "notes camera", style: "margin-top:.5rem" },
        coach.filming_tips.map((t) => el("li", {}, "📷 ", t))) : null) : null,

    shared || report.precise || data.can_reanalyze === false ? null : el("section", { class: "card reanalyze" },
      el("p", {}, el("b", {}, "뼈대가 선수 몸과 잘 안 맞나요?"), " 고정밀 모델로 같은 선수를 다시 분석할 수 있어요. (분석 후 1시간 안에만 가능, 1~2분 걸려요)"),
      el("button", { class: "btn", type: "button", onclick: (e) => reanalyze(id, e.currentTarget) }, "🔍 고정밀로 다시 분석")),
    shared ? null : shareCard(id, report),
    el("div", { class: "actions" },
      el("button", { class: "btn ghost", type: "button", onclick: (e) => exportHtml(data, e.currentTarget) }, "⬇ 파일로 저장"),
      el("a", { class: "btn", href: "#/" }, shared ? "나도 영상 분석해 보기" : "새 영상 분석하기")),
  ].filter(Boolean));   // 빈 섹션(null)이 "null" 글자로 보이지 않게
  if (!shared) renderGrowth(id, data).catch(() => {});
}

// 한 영상에서 같은 기술을 여러 번 했을 때: 동작별 수치 비교
function repsCard(report, editId) {
  const r = report.reps;
  if (!r || !r.items || r.items.length < 2 || !r.metrics.length) return null;
  // 다른 동작을 골라 자세히 보기(사진·영상·장면 고치기를 그 동작 기준으로). 원본 영상이 남아 있을 때만
  const pick = (it) => editId && !it.primary ? el("button", {
    class: "btn small ghost", type: "button", title: "이 동작을 위에서 자세히 보고 장면을 고칠 수 있어요",
    onclick: (e) => reanalyze(editId, e.currentTarget, null, it.time_sec),
  }, "자세히") : null;
  const head = r.items.map((it) => el("th", { class: "small" }, `${it.index}번째`, it.primary ? " ★" : "",
    it.corrected ? " ✏️" : "", el("div", { class: "muted" }, `${it.time_sec}초`), pick(it)));
  const cell = (m, v) => v ? el("td", { class: "val" }, el("span", { class: `dot ${v.status}`, title: STATUS_TEXT[v.status] }),
    short({ ...m, value: v.value })) : el("td", { class: "val muted" }, "–");
  const short = (m) => formatValue(m).replace("몸통 ", "");      // 좁은 화면에 표가 들어가게
  const rows = r.metrics.map((m) => el("tr", {},
    el("th", {}, m.name),
    ...r.items.map((it) => cell(m, it.metrics[m.key])),
    el("td", { class: "val" }, short({ ...m, value: m.avg }))));
  const best = r.items.find((it) => it.index === r.best);
  const worst = r.worst ? r.items.find((it) => it.index === r.worst) : null;
  return el("section", { class: "card reps" },
    el("h2", {}, `여러 번 한 동작 비교 (${r.count}번)`),
    el("p", { class: "muted small" }, "이 영상에서 같은 동작을 여러 번 찾아 모두 쟀어요. ★ 표시가 위에서 자세히 본 동작이에요.",
      editId ? " '자세히'를 누르면 그 동작을 위에서 자세히 보고 장면도 고칠 수 있어요(분석 후 1시간 안)." : "",
      worst ? ` 가장 좋았던 건 ${best.index}번째(${best.time_sec}초), 가장 아쉬웠던 건 ${worst.index}번째(${worst.time_sec}초)예요.` : ""),
    el("div", { class: "scroll-x" }, el("table", { class: "metrics cmp" },
      el("thead", {}, el("tr", {}, el("th", {}, "항목"), ...head, el("th", { class: "small" }, "평균"))),
      el("tbody", {}, rows))));
}

// 이 영상이 분석하기 좋게 찍혔는지: 통과/고칠 점
function filmingCard(report) {
  const items = report.filming || [];
  if (!items.length) return null;
  const pass = items.filter((x) => x.ok).length;
  return el("section", { class: "card filming" },
    el("h2", {}, "📷 촬영 점검 ", el("span", { class: "muted small" }, `${pass}/${items.length} 통과`)),
    el("p", { class: "muted small" }, pass === items.length
      ? "분석하기 좋은 영상이에요. 다음에도 이렇게 찍어 주세요."
      : "아래를 고쳐서 찍으면 다음 분석이 더 정확해져요. 가장 중요한 건 '선수의 옆모습'이에요."),
    el("ul", { class: "film-list" }, items.map((x) =>
      el("li", { class: x.ok ? "ok" : "bad" }, el("span", { class: "mark" }, x.ok ? "✓" : "!"), el("b", {}, x.label), " ", x.text))));
}

// ---------- 결과 공유: 링크를 받은 사람은 접속 코드 없이 이 결과만 볼 수 있다 ----------
function shareCard(id, report) {
  const box = el("section", { class: "card share" });
  const name = report.skill_name || skillOf(report.skill).name;
  const idle = (msg) => box.replaceChildren(...[
    el("button", { class: "btn share-btn", type: "button", onclick: () => make() }, "🔗 결과 공유하기"),
    el("p", { class: "muted small" }, "링크를 받은 사람은 접속 코드 없이 이 분석 결과만 볼 수 있어요. 카톡·문자로 보내기 좋아요."),
    msg ? el("p", { class: "error" }, msg) : null].filter(Boolean));
  const make = async () => {
    box.classList.add("busy");
    try {
      const { res, body } = await api(`api/jobs/${id}/share`, { method: "POST" });
      if (!res.ok) throw new Error(body.error || "링크를 만들지 못했어요.");
      const url = `${location.origin}${location.pathname}#/s/${body.token}`;
      const input = el("input", { type: "text", readonly: true, value: url, onfocus: (e) => e.target.select() });
      const copied = el("span", { class: "muted small" });
      const copy = async () => {
        try { await navigator.clipboard.writeText(url); copied.textContent = " ✓ 복사했어요"; }
        catch { input.focus(); copied.textContent = " 길게 눌러 복사해 주세요"; }
      };
      box.replaceChildren(...[
        el("h2", {}, "🔗 공유 링크"),
        input,
        el("div", { class: "share-actions" },
          navigator.share ? el("button", { class: "btn", type: "button", onclick: () =>
            navigator.share({ title: `${name} 분석 결과`, text: `배구 코치 ${name} 분석 결과예요.`, url }).catch(() => {}) }, "📤 보내기") : null,
          el("button", { class: navigator.share ? "btn ghost" : "btn", type: "button", onclick: copy }, "📋 링크 복사"), copied),
        el("p", { class: "muted small" }, body.persistent
          ? "이 링크는 공유를 멈추기 전까지 계속 열려요."
          : "이 링크는 서버에 결과가 남아 있는 동안 열려요(최근 분석 50개)."),
        el("button", { class: "link", type: "button", onclick: async () => {
          if (!confirm("공유를 멈출까요? 이미 보낸 링크도 더 이상 열리지 않아요.")) return;
          await api(`api/jobs/${id}/share`, { method: "DELETE" }).catch(() => {});
          idle();
        } }, "공유 중지"),
      ].filter(Boolean));
      if (navigator.share) navigator.share({ title: `${name} 분석 결과`, url }).catch(() => {});
      else copy();
    } catch (e) {
      idle(e instanceof NeedCode ? "접속 코드를 다시 입력한 뒤 공유해 주세요." : "링크를 만들지 못했어요. 이 결과가 서버에서 지워졌을 수 있어요.");
    } finally { box.classList.remove("busy"); }
  };
  idle();
  return box;
}

async function showShared(token) {
  app.replaceChildren(fromTemplate("tpl-progress"));
  setProgress("공유받은 결과를 여는 중…", 0.5);
  const res = await fetch(`api/shared/${encodeURIComponent(token)}`);
  let body = {};
  try { body = await res.json(); } catch {}
  if (!res.ok) return showError(body.error || "결과를 열지 못했어요.", "결과를 열 수 없어요");
  renderResult(null, body, false, token);
}

// ---------- 성장 기록: 같은 선수·같은 기술의 지난 분석과 비교 ----------
const RANK = { improve: 0, ok: 1, good: 2 };
async function renderGrowth(id, data) {
  const list = history();
  const me = list.find((h) => h.id === id);
  const skill = data.report.skill || "spike", at = data.at || me?.at || Date.now();
  const player = me?.player || "";
  const past = list.filter((h) => h.id !== id && (h.skill || "spike") === skill && (h.player || "") === player && h.at < at)
    .sort((a, b) => b.at - a.at);
  const box = document.getElementById("growth");
  if (!box || !past.length) return;
  const prev = await localGet(past[0].id);
  if (!prev?.report) return;
  const before = Object.fromEntries(prev.report.metrics.map((m) => [m.key, m]));
  const better = [], worse = [];
  for (const m of data.report.metrics) {
    const b = before[m.key];
    if (!b || !(m.status in RANK) || !(b.status in RANK)) continue;
    if (RANK[m.status] > RANK[b.status]) better.push(m.name);
    else if (RANK[m.status] < RANK[b.status]) worse.push(m.name);
  }
  // 최근 분석들에서 계속 나온 진단: 꾸준히 훈련할 과제
  const keys = (c) => new Set((c?.improvements || []).map((i) => i.key || i.related_metric));
  const now = keys(data.coach);
  const olders = await Promise.all(past.slice(0, 3).map((h) => localGet(h.id)));
  const repeat = (data.coach.improvements || []).filter((imp) =>
    olders.filter((o) => keys(o?.coach).has(imp.key || imp.related_metric)).length >= 2);
  const fixed = (prev.coach?.improvements || []).filter((imp) => !now.has(imp.key || imp.related_metric));
  const d = new Date(past[0].at).toLocaleDateString("ko-KR", { month: "long", day: "numeric" });
  box.hidden = false;
  box.replaceChildren(...[
    el("h2", {}, "📈 지난번과 비교", player ? el("span", { class: "muted small" }, ` · ${player}`) : null),
    el("p", { class: "muted small" }, `${d} 분석(이 기기에 저장된 같은 기술 기록)과 비교했어요.`),
    better.length ? el("p", {}, "✅ 좋아진 항목: ", el("b", {}, better.join(", "))) : null,
    fixed.length ? el("p", {}, "🎉 지난번 개선점에서 빠진 것: ", el("b", {}, fixed.map((f) => f.title).join(", "))) : null,
    worse.length ? el("p", {}, "⚠ 나빠진 항목: ", el("b", {}, worse.join(", ")),
      el("span", { class: "muted small" }, " (촬영 각도가 달라도 차이가 날 수 있어요)")) : null,
    repeat.length ? el("p", {}, "🔁 계속 나오는 과제: ", el("b", {}, repeat.map((r) => r.title).join(", ")),
      " — 이 훈련을 1~2주 꾸준히 해 보세요.") : null,
    !better.length && !worse.length && !fixed.length && !repeat.length ? el("p", {}, "지난번과 비슷한 수준이에요. 위의 훈련을 꾸준히 이어 가세요.") : null,
  ].filter(Boolean));
}

// ---------- 내 기록(#/records): 선수·기술별 기록, 지표 추이 그래프, 두 기록 비교, 골라서 지우기 ----------
const fmtDate = (t) => new Date(t).toLocaleDateString("ko-KR", { year: "2-digit", month: "numeric", day: "numeric" });

async function showRecords(msg) {
  const list = history();
  if (!list.length) {
    return app.replaceChildren(el("section", { class: "card" }, el("h2", {}, "📈 내 기록"),
      el("p", { class: "muted" }, "아직 이 기기에 저장된 분석이 없어요. 영상을 분석하면 여기에 쌓여요."),
      el("a", { class: "btn", href: "#/" }, "영상 올리러 가기")));
  }
  const players = [...new Set(list.map((h) => h.player || ""))];
  const skills = [...new Set(list.map((h) => h.skill || "spike"))];
  const st = showRecords.state ||= { player: players[0], skill: skills[0], metric: null, picked: new Set() };
  if (!players.includes(st.player)) st.player = players[0];
  if (!skills.includes(st.skill)) st.skill = skills[0];
  const rows = list.filter((h) => (h.player || "") === st.player && (h.skill || "spike") === st.skill).sort((a, b) => a.at - b.at);
  const data = (await Promise.all(rows.map((h) => localGet(h.id)))).map((d, i) => ({ h: rows[i], d }));
  const rerender = () => showRecords().catch(handleError);

  const playerSel = el("select", { onchange: (e) => { st.player = e.target.value; st.metric = null; st.picked.clear(); rerender(); } },
    players.map((p) => el("option", { value: p, selected: p === st.player }, p || "(이름 없음)")));
  const skillSel = el("select", { onchange: (e) => { st.skill = e.target.value; st.metric = null; st.picked.clear(); rerender(); } },
    skills.map((k) => el("option", { value: k, selected: k === st.skill }, skillOf(k).name)));

  // 그래프: 숫자로 잰 항목 하나를 골라 날짜별로
  const series = {};
  for (const { h, d } of data) {
    for (const m of d?.report?.metrics || []) {
      if (m.value === null || m.status === "unknown" || !isFinite(Number(m.value))) continue;
      (series[m.key] ||= { name: m.name, unit: m.unit, m, pts: [] }).pts.push({ at: h.at, v: Number(m.value), m, id: h.id });
    }
  }
  const keys = Object.keys(series);
  if (!keys.includes(st.metric)) st.metric = keys.find((k) => series[k].pts.length >= 2) || keys[0] || null;
  const metricSel = keys.length ? el("select", { onchange: (e) => { st.metric = e.target.value; rerender(); } },
    keys.map((k) => el("option", { value: k, selected: k === st.metric }, `${series[k].name} (${series[k].pts.length}회)`))) : null;
  const chart = st.metric ? lineChart(series[st.metric]) : el("p", { class: "muted" }, "숫자로 잰 항목이 아직 없어요.");

  // 목록: 체크해서 비교·삭제
  const count = el("span", { class: "muted small" });
  const delBtn = el("button", { class: "btn danger", type: "button" }, "선택 삭제");
  const cmpBtn = el("button", { class: "btn ghost", type: "button" }, "두 기록 비교");
  const sync = () => {
    count.textContent = st.picked.size ? `${st.picked.size}개 선택` : "";
    delBtn.disabled = !st.picked.size;
    cmpBtn.disabled = st.picked.size !== 2;
  };
  const items = [...data].reverse().map(({ h, d }) => {
    const box = el("input", { type: "checkbox", checked: st.picked.has(h.id),
      onchange: (e) => { e.target.checked ? st.picked.add(h.id) : st.picked.delete(h.id); sync(); } });
    const issues = (d?.coach?.improvements || []).map((i) => i.title).slice(0, 2).join(", ");
    return el("li", { class: "rec-item" },
      el("label", { class: "rec-check" }, box),
      el("a", { href: `#/job/${h.id}` },
        el("b", {}, new Date(h.at).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" })),
        el("span", { class: "muted small" }, d ? (issues ? ` · 과제: ${issues}` : " · 개선점 없음") : " · 이 기기에 결과가 없어요(서버에서 열기)")));
  });
  const allBox = el("input", { type: "checkbox", onchange: (e) => {
    rows.forEach((h) => (e.target.checked ? st.picked.add(h.id) : st.picked.delete(h.id)));
    rerender();
  } });
  delBtn.addEventListener("click", async () => {
    const ids = [...st.picked];
    if (!confirm(`선택한 기록 ${ids.length}개를 지울까요?\n이 기기와 서버에 저장된 결과·사진이 모두 지워지고 되돌릴 수 없어요.`)) return;
    delBtn.disabled = true;
    let serverFail = 0;
    for (const id of ids) {
      forget(id);
      try {
        const r = await fetch(`api/jobs/${id}`, { method: "DELETE", credentials: "same-origin" });
        if (!r.ok && r.status !== 404) serverFail++;
      } catch { serverFail++; }
    }
    st.picked.clear();
    showRecords(serverFail ? `이 기기에서는 지웠어요. 서버 사본 ${serverFail}개는 지우지 못했어요(접속 코드가 필요하거나 분석 중이에요). 서버 사본은 보관 기간이 지나면 자동으로 지워져요.`
      : `${ids.length}개를 지웠어요.`).catch(handleError);
  });
  cmpBtn.addEventListener("click", () => {
    const two = data.filter(({ h }) => st.picked.has(h.id));
    document.getElementById("compare").replaceChildren(...compareView(two));
    document.getElementById("compare").hidden = false;
    document.getElementById("compare").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  sync();

  app.replaceChildren(
    el("section", { class: "card records" },
      el("h2", {}, "📈 내 기록"),
      msg ? el("p", { class: "notice" }, msg) : null,
      el("div", { class: "rec-filters" }, el("label", {}, "선수 ", playerSel), el("label", {}, "기술 ", skillSel)),
      el("p", { class: "muted small" }, "이 기기에 저장된 기록이에요(최근 ", KEEP_LOCAL, "개). 다른 폰·PC의 기록은 따로 저장돼요."),
      el("h3", {}, "항목별 변화"),
      metricSel, chart),
    el("section", { class: "card records" },
      el("div", { class: "rec-head" },
        el("label", { class: "rec-check" }, allBox, " 전체"), count,
        el("span", { class: "grow" }), cmpBtn, delBtn),
      el("ul", { class: "rec-list" }, items),
      el("p", { class: "muted small" }, "두 개를 고르면 나란히 비교할 수 있어요.")),
    el("section", { class: "card records", id: "compare", hidden: true }),
    el("p", { class: "center" }, el("a", { href: "#/" }, "← 처음으로")));
}

// 한 항목의 날짜별 값: 선 하나 + 점(평가 색), 점을 누르거나 올리면 값이 보이고 표로도 볼 수 있다
function lineChart(s) {
  const W = 360, H = 200, L = 40, R = 26, T = 12, B = 30;
  const pts = s.pts;
  const vs = pts.map((p) => p.v);
  let lo = Math.min(...vs), hi = Math.max(...vs);
  if (hi - lo < 1e-6) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.15; lo -= pad; hi += pad;
  const x = (i) => pts.length === 1 ? (L + W - R) / 2 : L + (i * (W - L - R)) / (pts.length - 1);
  const y = (v) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const NS = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs = {}, ...kids) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    kids.forEach((k) => n.append(k));
    return n;
  };
  const fmt = (v) => formatValue({ ...s.m, value: v });
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": `${s.name} 변화` });
  for (const t of [0, 0.5, 1]) {
    const v = lo + pad + t * (hi - lo - 2 * pad);
    g.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" }),
      svg("text", { x: L - 6, y: y(v) + 4, class: "tick", "text-anchor": "end" }, fmt(v).replace(/ .*/, "")));
  }
  if (pts.length > 1) g.append(svg("polyline", { points: pts.map((p, i) => `${x(i)},${y(p.v)}`).join(" "), class: "line" }));
  pts.forEach((p, i) => {
    const label = `${fmtDate(p.at)} · ${fmt(p.v)} · ${STATUS_TEXT[p.m.status] || ""}`;
    const dot = svg("circle", { cx: x(i), cy: y(p.v), r: 5, class: `pt ${p.m.status}` });
    const hit = svg("circle", { cx: x(i), cy: y(p.v), r: 16, class: "hit" }, svg("title", {}, label));
    g.append(dot, hit);
    if (i === 0 || i === pts.length - 1 || pts.length <= 4)
      g.append(svg("text", { x: x(i), y: H - 10, class: "tick",
        "text-anchor": pts.length > 1 && i === 0 ? "start" : pts.length > 1 && i === pts.length - 1 ? "end" : "middle" }, fmtDate(p.at)));
  });
  const last = pts[pts.length - 1], first = pts[0];
  const diff = pts.length > 1 ? last.v - first.v : null;
  return el("div", { class: "chart-wrap" }, g,
    el("p", { class: "muted small" },
      `기준: ${s.m.reference || "-"}. 점 색: `, el("span", { class: "dot good" }), "좋음 ", el("span", { class: "dot ok" }), "보통 ",
      el("span", { class: "dot improve" }), "개선 필요",
      diff !== null ? ` · 처음(${fmtDate(first.at)})보다 ${diff > 0 ? "+" : ""}${Number(diff.toFixed(2))}` : ""),
    el("details", {}, el("summary", {}, "표로 보기"),
      el("table", { class: "metrics" }, el("tbody", {}, pts.map((p) =>
        el("tr", {}, el("th", {}, fmtDate(p.at)), el("td", { class: "val" }, fmt(p.v)), el("td", { class: "muted small" }, STATUS_TEXT[p.m.status] || "")))))));
}

// 두 기록 나란히: 타점(또는 핵심) 장면 사진과 항목별 값
function compareView(two) {
  two.sort((a, b) => a.h.at - b.h.at);
  const [A, B] = two;
  const pic = ({ d }) => {
    const r = d?.report;
    const key = (r?.phase_order || []).map((p) => p.key).find((k) => k === "contact") || r?.phase_order?.[0]?.key || "contact";
    const blob = d?.images?.[r?.images?.[key]];
    if (!blob) return el("div", { class: "cmp-pic muted small" }, "사진 없음");
    const url = URL.createObjectURL(blob); objectUrls.push(url);
    return el("img", { class: "cmp-pic", src: url, alt: "핵심 장면", onclick: () => openViewer(url, "핵심 장면") });
  };
  const mA = Object.fromEntries((A.d?.report?.metrics || []).map((m) => [m.key, m]));
  const mB = Object.fromEntries((B.d?.report?.metrics || []).map((m) => [m.key, m]));
  const keys = [...new Set([...Object.keys(mA), ...Object.keys(mB)])];
  const cell = (m) => !m || m.value === null || m.status === "unknown" ? el("td", { class: "val" }, "–")
    : el("td", { class: "val" }, el("span", { class: `dot ${m.status}`, title: STATUS_TEXT[m.status] }), formatValue(m));
  const trend = (a, b) => {
    if (!a || !b || !(a.status in RANK) || !(b.status in RANK)) return el("td", {}, "");
    const d = RANK[b.status] - RANK[a.status];
    return el("td", {}, d > 0 ? "✅ 좋아짐" : d < 0 ? "⚠ 나빠짐" : "–");
  };
  return [
    el("h3", {}, "두 기록 비교"),
    el("div", { class: "cmp-pics" },
      el("figure", {}, pic(A), el("figcaption", {}, fmtDate(A.h.at), " (이전)")),
      el("figure", {}, pic(B), el("figcaption", {}, fmtDate(B.h.at), " (최근)"))),
    el("table", { class: "metrics cmp" },
      el("thead", {}, el("tr", {}, el("th", {}, "항목"), el("th", {}, fmtDate(A.h.at)), el("th", {}, fmtDate(B.h.at)), el("th", {}, ""))),
      el("tbody", {}, keys.map((k) => el("tr", {}, el("th", {}, (mA[k] || mB[k]).name), cell(mA[k]), cell(mB[k]), trend(mA[k], mB[k]))))),
    el("p", { class: "muted small" }, "촬영 각도·거리가 다르면 값이 달라질 수 있어요. 같은 자리에서 찍을수록 정확하게 비교돼요."),
  ];
}

// ---------- 코치 화면(#/coach): 전문 코멘트·추천 영상 입력, 사용자 평가 보기 ----------
async function coachApi(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options,
    headers: { ...(options.headers || {}), "X-Coach-Code": sessionStorage.getItem(COACH_KEY) || "" } });
  let body = {};
  try { body = await res.json(); } catch {}
  return { res, body };
}

async function showCoach(msg) {
  const { res, body } = await coachApi("api/coach/knowledge");
  if (res.status === 401 || res.status === 429) {
    const input = el("input", { type: "password", placeholder: "코치 코드", required: true });
    app.replaceChildren(el("section", { class: "card login" },
      el("h1", {}, "코치 화면"),
      el("p", { class: "muted" }, "코치 코드를 입력하세요. 따로 정하지 않았다면 접속 코드와 같아요."),
      el("form", { onsubmit: (e) => { e.preventDefault(); sessionStorage.setItem(COACH_KEY, input.value.trim()); showCoach(); } },
        input, el("button", { class: "btn", type: "submit" }, "들어가기")),
      body.error && sessionStorage.getItem(COACH_KEY) ? el("p", { class: "error" }, body.error) : null));
    return;
  }
  if (!res.ok) return showError(body.error || "코치 화면을 열지 못했어요.");
  const { catalog, items, stats, recent, reasons } = body;
  const title = {};
  for (const c of catalog) for (const it of c.items) title[it.key] = `${c.name} · ${it.title}`;
  const skillSel = el("select", {}, catalog.map((c) => el("option", { value: c.skill }, c.name)));
  const itemSel = el("select", {});
  const fill = () => itemSel.replaceChildren(...catalog.find((c) => c.skill === skillSel.value).items.map((it) =>
    el("option", { value: it.key }, `[${it.type}] ${it.title}`)));
  skillSel.addEventListener("change", fill); fill();
  const note = el("textarea", { rows: 3, maxlength: 500, placeholder: "전문 코멘트 (예: 이 증상은 대부분 마지막 스텝이 짧아서 나와요. 왼발-오른발 리듬부터 잡으세요)" });
  const vTitle = el("input", { type: "text", maxlength: 120, placeholder: "영상 제목 (선택)" });
  const vUrl = el("input", { type: "url", placeholder: "유튜브·쇼츠 링크 (선택) https://youtube.com/shorts/…" });
  const err = el("p", { class: "error", hidden: true });
  const add = async (e) => {
    e.preventDefault();
    const r = await coachApi("api/coach/knowledge", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: itemSel.value, note: note.value, video_title: vTitle.value, video_url: vUrl.value }) });
    if (!r.res.ok) { err.textContent = r.body.error || "저장하지 못했어요."; err.hidden = false; return; }
    showCoach("저장했어요. 이제부터 이 진단이 나오는 모든 결과에 함께 보여요.");
  };
  const del = async (key, eid) => {
    if (!confirm("이 항목을 지울까요?")) return;
    await coachApi(`api/coach/knowledge/${encodeURIComponent(key)}/${eid}`, { method: "DELETE" });
    showCoach("지웠어요.");
  };
  const saved = Object.entries(items).filter(([, es]) => es.length).map(([key, es]) =>
    el("div", { class: "kn" }, el("b", {}, title[key] || key),
      el("ul", {}, es.map((e) => el("li", {},
        e.note ? e.note : null, e.url ? el("a", { href: e.url, target: "_blank", rel: "noopener" }, ` ▶ ${e.title}`) : null,
        el("button", { class: "link", type: "button", onclick: () => del(key, e.id) }, "지우기"))))));
  const rows = Object.entries(stats).sort((a, b) => (b[1].down - b[1].up) - (a[1].down - a[1].up)).map(([key, s]) =>
    el("tr", {}, el("th", {}, title[key] || s.title || key), el("td", {}, `👍 ${s.up}`), el("td", {}, `👎 ${s.down}`),
      el("td", { class: "small muted" }, Object.entries(s.reasons).map(([r, n]) => `${reasons[r] || r} ${n}`).join(", "))));
  const lab = await coachApi("api/coach/labels").then((r) => (r.res.ok ? r.body : null)).catch(() => null);
  app.replaceChildren(...[
    el("section", { class: "card" },
      el("h1", {}, "🧑‍🏫 코치 화면"),
      el("p", { class: "muted small" }, "여기 남긴 코멘트와 영상은 같은 진단·항목이 나오는 모든 분석 결과에 바로 붙어요. ",
        "사용자들의 👍/👎 평가를 보고 자주 틀리는 진단을 알려 주시면 규칙을 고쳐 정확도를 높입니다."),
      body.persistent ? null : el("p", { class: "error" }, "⚠ 보관 폴더(Cloud Storage)가 연결되지 않아 서버가 다시 시작되면 코멘트·평가가 지워질 수 있어요. 안내서 4번(결과 보관)을 켜 주세요."),
      msg ? el("p", { class: "ok-msg" }, msg) : null),
    el("section", { class: "card" }, el("h2", {}, "코멘트·영상 추가"),
      el("form", { class: "coach-form", onsubmit: add }, skillSel, itemSel, note, vTitle, vUrl, err,
        el("button", { class: "btn", type: "submit" }, "저장"))),
    el("section", { class: "card" }, el("h2", {}, "저장된 코치 지식"), saved.length ? saved : el("p", { class: "muted" }, "아직 없어요.")),
    lab ? labelsCard(lab) : null,
    lab ? matchLabelsCard(lab) : null,
    el("section", { class: "card" }, el("h2", {}, "사용자 평가"),
      rows.length ? el("table", { class: "metrics" }, el("tbody", {}, rows)) : el("p", { class: "muted" }, "아직 평가가 없어요."),
      recent.filter((r) => r.note).length ? el("div", {}, el("h3", {}, "최근 의견"),
        el("ul", { class: "notes" }, recent.filter((r) => r.note).slice(0, 30).map((r) => el("li", {},
          r.vote === "up" ? "👍 " : "👎 ", el("b", {}, title[r.key] || r.title || r.key), ` — ${r.note} `,
          el("a", { href: `#/job/${r.job_id}`, class: "small" }, "결과 보기"))))) : null),
    el("div", { class: "actions" }, el("a", { class: "btn ghost", href: "#/" }, "처음으로")),
  ].filter(Boolean));
}

// 정답 데이터: 사용자가 결과 화면에서 고친 장면. 자동으로 찾은 장면이 얼마나 틀리는지(평균 오차) 보여 주고,
// 영상 보관에 동의한 것은 샘플 점검(samples/samples.json) 항목으로 내려받는다.
const MOMENT_NAMES = { load: "도약 준비", takeoff: "도약", peak: "최고점", contact: "타점/공 터치", landing: "착지",
  toss: "토스", follow: "팔로스루", ready: "준비 자세" };
function labelsCard(lab) {
  const errs = Object.entries(lab.errors || {});
  const download = () => {
    const blob = new Blob([JSON.stringify(lab.samples, null, 1)], { type: "application/json" });
    const a = el("a", { href: URL.createObjectURL(blob), download: "user-samples.json" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  };
  return el("section", { class: "card" },
    el("h2", {}, "📏 장면 정답 데이터"),
    el("p", { class: "muted small" }, `사용자가 결과 화면에서 직접 고친 장면 ${lab.count}건 · 영상 보관 동의 ${lab.samples.length}건. `,
      "자동으로 찾은 장면과 고친 장면의 차이가 프로그램 오차예요."),
    errs.length ? el("table", { class: "metrics" },
      el("thead", {}, el("tr", {}, el("th", {}, "장면"), el("th", {}, "건수"), el("th", {}, "평균 오차"), el("th", {}, "일찍 잡음"))),
      el("tbody", {}, errs.map(([k, e]) => el("tr", {}, el("th", {}, MOMENT_NAMES[k] || k), el("td", {}, `${e.n}`),
        el("td", { class: "val" }, `${e.mean.toFixed(2)}초`), el("td", {}, `${Math.round(e.early * 100)}%`)))))
      : el("p", { class: "muted" }, "아직 고친 장면이 없어요."),
    lab.items.length ? el("ul", { class: "notes" }, lab.items.slice(0, 20).map((r) => el("li", {},
      el("b", {}, Object.entries(r.moments || {}).map(([k, t]) => {
        const a = (r.auto || {})[k];
        return `${MOMENT_NAMES[k] || k} ${a != null ? `${a}→` : ""}${t}초`;
      }).join(", ")),
      r.video ? " · 🎞 영상 보관" : "", " ", el("a", { href: `#/job/${r.job_id}`, class: "small" }, "결과 보기")))) : null,
    lab.samples.length ? el("button", { class: "btn ghost", type: "button", onclick: download }, "⬇ 샘플 점검 항목 내려받기") : null);
}

// 경기 정답: 사용자가 고친 랠리·점수. 처음 자동 결과가 얼마나 틀렸는지(랠리 찾기·서브 쪽·득점 팀·점수 흐름)
function matchLabelsCard(lab) {
  const ms = lab.matches || [];
  const samples = lab.match_samples || [];
  const download = () => {
    const blob = new Blob([JSON.stringify({ samples }, null, 1)], { type: "application/json" });
    const a = el("a", { href: URL.createObjectURL(blob), download: "user-matches.json" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  };
  const sum = (k) => ms.reduce((n, m) => n + (m.eval ? (Array.isArray(m.eval[k]) ? m.eval[k].length : m.eval[k] || 0) : 0), 0);
  const found = sum("found");
  const pct = (a, b) => (b ? `${Math.round((100 * a) / b)}%` : "-");
  return el("section", { class: "card" },
    el("h2", {}, "🏐 경기 분석 정답 데이터"),
    el("p", { class: "muted small" }, `사용자가 랠리·점수를 고친 경기 ${ms.length}건 · 영상 보관 동의 ${samples.length}건. `,
      "고친 결과를 정답으로 보고, 처음 자동 결과가 얼마나 틀렸는지 세요."),
    ms.length ? el("table", { class: "metrics" }, el("tbody", {},
      el("tr", {}, el("th", {}, "랠리 찾음"), el("td", { class: "val" }, `${found}/${sum("truth")}`),
        el("td", { class: "small muted" }, `놓침 ${sum("missed")} · 가짜 ${sum("extra")}`)),
      el("tr", {}, el("th", {}, "서브 쪽"), el("td", { class: "val" }, pct(sum("side_ok"), found)), el("td", {})),
      el("tr", {}, el("th", {}, "득점 팀"), el("td", { class: "val" }, pct(found - sum("point_bad"), found)), el("td", {})),
      el("tr", {}, el("th", {}, "세트 점수 맞음"), el("td", { class: "val" }, `${ms.filter((m) => m.eval?.sets_ok).length}/${ms.length}`), el("td", {}))))
      : el("p", { class: "muted" }, "아직 고친 경기가 없어요."),
    ms.length ? el("ul", { class: "notes" }, ms.slice(0, 20).map((m) => el("li", { class: "small" },
      m.line || "비교할 자동 결과가 없어요", m.video ? " · 🎞 영상 보관" : "", " ",
      el("a", { href: `#/job/${m.job_id}`, class: "small" }, "결과 보기")))) : null,
    samples.length ? el("button", { class: "btn ghost", type: "button", onclick: download }, "⬇ 경기 점검 항목 내려받기") : null);
}

async function reanalyze(id, button, skill = null, focus = null) {
  button.disabled = true;
  try {
    const { res, body } = await api(`api/jobs/${id}/reanalyze`, skill || focus !== null
      ? { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(skill ? { skill } : { focus }) }
      : { method: "POST" });
    if (!res.ok) throw new Error(body.error || "다시 분석하지 못했어요.");
    await localDel(id);                  // 이 기기에 저장된 예전 결과 대신 새 결과를 받도록
    if (skill) remember(id, skill);
    app.replaceChildren(fromTemplate("tpl-progress"));
    setProgress(skill ? `${skillOf(skill).name}(으)로 다시 분석하는 중…`
      : focus !== null ? `${focus}초 동작을 자세히 분석하는 중…` : "고정밀로 다시 분석하는 중…", 0.86);
    pollTimer = setTimeout(() => showJob(id).catch(handleError), 800);
  } catch (e) {
    if (e instanceof NeedCode) return handleError(e);
    button.disabled = false;
    alert(e.message);
  }
}

// ---------- 파일로 저장: 사진까지 들어간 HTML 한 파일 (어느 기기에서나 브라우저로 열림, 카톡 등으로 공유 가능) ----------
function toDataUrl(src) {
  return fetch(src).then((r) => r.blob()).then((b) => new Promise((ok) => {
    const fr = new FileReader();
    fr.onload = () => ok(fr.result);
    fr.readAsDataURL(b);
  }));
}
async function exportHtml(data, button) {
  const label = button.textContent;
  button.disabled = true; button.textContent = "저장 중…";
  try {
    const css = await fetch("style.css").then((r) => r.text()).catch(() => "");
    const page = app.cloneNode(true);
    page.querySelectorAll(".actions, .saved, .motion, .reanalyze, .vote, .share, .shared-note, .guess, .filming").forEach((n) => n.remove());
    for (const im of page.querySelectorAll("img")) {
      im.src = await toDataUrl(im.src);
      im.removeAttribute("loading");
    }
    const d = new Date(data.at || Date.now());
    const pad = (n) => String(n).padStart(2, "0");
    const name = data.report?.skill_name || skillOf(data.report?.skill).name;
    const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}`;
    const html = `<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">` +
      `<meta name="viewport" content="width=device-width, initial-scale=1"><title>${name} 분석 ${stamp}</title>` +
      `<style>${css}</style></head><body><header class="topbar"><span class="brand">배구 코치 · ${name} 분석 결과</span></header>` +
      `<main>${page.innerHTML}</main></body></html>`;
    const a = el("a", { href: URL.createObjectURL(new Blob([html], { type: "text/html" })), download: `volley-coach_${data.report?.skill || "spike"}_${stamp}.html` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  } catch (e) {
    console.error(e);
    alert("파일로 저장하지 못했어요.");
  } finally {
    button.disabled = false; button.textContent = label;
  }
}

// ---------- 시작 ----------
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
fetch("api/session", { credentials: "same-origin" })
  .then((r) => r.json()).then((s) => { session = s; })
  .catch(() => {})
  .finally(route);

// =====================================================================
// 경기 분석: 세트 영상 → 랠리 나누기·점수 세기·랠리 모음 영상
// =====================================================================
const MATCH_KEY = "spikecoach.matches";
const MATCH_TEAMS_KEY = "spikecoach.matchTeams";
const MATCH_SIDE = 1280;           // 서버로 보낼 영상 크기(긴 쪽). 공을 찾기에 충분하고 업로드는 가볍다
const MATCH_BITRATE = 2_500_000;
const TEAM = { us: "우리", them: "상대" };

function matchHistory() {
  try { return JSON.parse(localStorage.getItem(MATCH_KEY)) || []; } catch { return []; }
}
function rememberMatch(id, info) {
  const old = matchHistory().find((h) => h.id === id) || {};
  const list = [{ ...old, ...info, id, at: old.at || Date.now() }, ...matchHistory().filter((h) => h.id !== id)];
  localStorage.setItem(MATCH_KEY, JSON.stringify(list.slice(0, 30)));
}
function forgetMatch(id) {
  localStorage.setItem(MATCH_KEY, JSON.stringify(matchHistory().filter((h) => h.id !== id)));
}
function matchTeams() {
  try { return { us: "", them: "", our_side: "near", ...JSON.parse(localStorage.getItem(MATCH_TEAMS_KEY)) }; }
  catch { return { us: "", them: "", our_side: "near" }; }
}

// 서버 score_rallies와 같은 규칙: 서브권을 가진 팀이 직전 랠리 득점 팀, 마지막 랠리는 세트가 끝나는 쪽
const setTarget = (setNo) => (setNo === 3 ? 15 : 21);   // 생활체육 9인제: 1·2세트 21점, 3세트 15점
const setOver = (a, b, target = 21) => Math.max(a, b) >= target && Math.abs(a - b) >= 2;
// 점수 상황: 세트 끝(21점 이상·2점 차) / 듀스(둘 다 20점 이상, 같거나 1점 차) / 세트 포인트(한 점이면 끝)
function pointLabel([a, b], target = 21) {
  if (setOver(a, b, target)) return "세트 끝";
  if (a >= target - 1 && b >= target - 1) return a === b ? "듀스" : "듀스 · 세트 포인트";
  if (setOver(a + 1, b, target) || setOver(a, b + 1, target)) return "세트 포인트";
  return "";
}

// 서버 score_rallies와 같은 규칙. 여러 세트 영상: 쉬는 시간으로 세트를 나누고(세트 끝 점수 뒤 75초 / 끝 가까운 점수에서 100초,
// 사용자가 고른 '여기부터 새 세트'), 세트마다 코트 교대, 마지막 세트(15점)는 8점에서 교대. 첫 세트 전 몸풀기는 뺀다
const SET_BREAK = 75, SET_BREAK_LOOSE = 100, SWITCH_AT = 8, SWITCH_PAUSE = 40, MIN_SET_RALLIES = 15, SET_EMPTY = 60;
const WARMUP_PEOPLE = 0.6, WARMUP_GAME_WHISTLES = 5, WARMUP_GAME_SHARE = 0.6, WARMUP_BREAK = 60;
// 코트 교대: a~b 사이에 코트가 need초 넘게 비었거나 카메라 쪽 팀 유니폼이 바뀌었나(서버 empty_between과 같음)
function emptyBetween(empty, a, b, need = SET_EMPTY) {
  return (empty || []).some((e) => (e.length > 2 || e[1] - e[0] >= need) && a - 1 <= e[0] && e[1] <= b + 1);
}
// 긴 휴식 앞 랠리들이 몸풀기였나(서버 looks_warmup과 같음)
function looksWarmup(seg, everything) {
  const people = (rs) => {
    const v = rs.filter((r) => r.on_court != null).map((r) => r.on_court).sort((x, y) => x - y);
    return v.length >= 3 ? v[Math.floor(v.length / 2)] : null;
  };
  const a = people(seg), b = people(everything);
  if (a == null || !b) {
    const heard = seg.filter((r) => r.heard?.serve).length;
    return !(heard >= WARMUP_GAME_WHISTLES && heard >= WARMUP_GAME_SHARE * seg.length);
  }
  return a < WARMUP_PEOPLE * b;
}
const peopleKnown = (seg) => seg.filter((r) => r.on_court != null).length >= 3;
// 세트 수를 알면: 몸풀기 뒤 랠리 사이가 가장 긴 곳들을 세트 사이로(서버 plan_sets와 같음)
function planSets(act, nSets, empty = null) {
  if (act.length < 2 || act[0].start == null) return [];
  const gaps = act.slice(0, -1).map((r, i) => [act[i + 1].start - r.end, i]);
  let w0 = 0;
  for (const [g, i] of gaps) {
    if (i + 1 > MIN_SET_RALLIES) break;
    if (g >= 60) { if (!looksWarmup(act.slice(w0, i + 1), act)) break; w0 = i + 1; }
  }
  const chosen = [];
  const cand = gaps.filter(([g, i]) => i >= w0 && g >= 40).map(([g, i]) => [emptyBetween(empty, act[i].end, act[i + 1].start) ? 1 : 0, g, i]);
  for (const [, g, i] of cand.sort((a, b) => b[0] - a[0] || b[1] - a[1] || b[2] - a[2])) {
    if (chosen.length >= nSets - 1) break;
    const bounds = [w0 - 1, ...[...chosen, i].sort((a, b) => a - b), act.length - 1];
    if (bounds.slice(1).every((b, k) => b - bounds[k] >= MIN_SET_RALLIES)) chosen.push(i);
  }
  return [...chosen.map((i) => act[i + 1].id), ...(w0 ? [act[w0].id] : [])];
}
// 세트마다 한 장면에 답한 서브 쪽으로 랠리들의 서브 쪽을 정한다(서버 with_layout과 같음)
function applyLayout(rallies, groups, answers) {
  if (!groups?.length || !answers || !Object.keys(answers).length) return rallies;
  const flip = { near: "far", far: "near" };
  const byId = Object.fromEntries(rallies.map((r) => [r.id, r]));
  const next = {};
  for (const g of groups) {
    const ans = answers[String(g.ask)];
    if (!flip[ans]) continue;
    const lay = {};
    for (const i of g.a) lay[i] = ans;
    for (const i of g.b) lay[i] = flip[ans];
    const seen = Object.keys(lay).filter((i) => byId[i]);
    if (!seen.length) continue;
    const inverted = seen.filter((i) => byId[i].serve_side === lay[i]).length * 2 < seen.length;
    for (const i of seen) next[i] = lay[i];
    for (const i of g.weak) if (byId[i]) next[i] = inverted ? flip[byId[i].serve_side] : byId[i].serve_side;
  }
  return rallies.map((r) => (r.id in next ? { ...r, serve_side: next[r.id], sure: true, by_layout: true } : r));
}
// fixedStarts: 득점 순서에 맞춘 결과면 세트 시작은 starts로만 정한다(서버 fixed_starts와 같음)
function scoreRallies(rallies, ourSide, overrides = {}, target = 21, firstSet = null, starts = [], nSets = null, swap = true, fixedStarts = false, missed = null, empty = null) {
  const flip = { near: "far", far: "near" };
  const act = rallies.filter((r) => overrides[String(r.id)] !== "skip");
  const autoSplit = !nSets;
  const startSet = new Set([...(starts || []).map(Number), ...(nSets && !fixedStarts ? planSets(act, nSets, empty) : [])]);
  const n0 = Number.isInteger(firstSet) ? firstSet : 1;
  let n = n0, tgt = Number.isInteger(firstSet) ? setTarget(n) : target;
  let side = ourSide, swapped = false, us = 0, them = 0, over = false, fresh = true, seg0 = 0, endedAny = false;
  const out = [];
  const missB = missed?.before || {}, missA = missed?.after || {};
  const addMissed = (pts) => {                  // 앱이 못 찾은 득점(득점 순서에 맞춘 결과)을 점수에 넣는다
    const got = (pts || []).filter((w) => w === "us" || w === "them");
    for (const w of got) {
      if (w === "us") us++; else them++;
      if (tgt === 15 && !swapped && Math.max(us, them) >= SWITCH_AT) { side = flip[side]; swapped = true; }
    }
    return got;
  };
  act.forEach((r, k) => {
    const pre = over ? [] : addMissed(missB[String(r.id)]);
    const team = (sd) => (sd === side ? "us" : "them");
    const server = pre.length ? pre[pre.length - 1]
      : fresh || !out.length ? team(r.serve_side) : (out[out.length - 1].winner || team(r.serve_side));
    fresh = false;
    const nxt = act[k + 1];
    const gap = nxt ? (nxt.start != null && r.end != null ? nxt.start - r.end : 0) : null;
    const finishing = setOver(us + 1, them, tgt) ? "us" : setOver(us, them + 1, tgt) ? "them" : null;
    const deciding = tgt === 15;
    const lead = Math.max(us, them);
    let changed = !!nxt && nxt.start != null && emptyBetween(empty, r.end, nxt.start);
    if (changed && deciding && !swapped && lead + 1 >= SWITCH_AT
        && !emptyBetween((empty || []).filter((e) => e.length === 2), r.end, nxt.start)) changed = false;   // 마지막 세트 8점 코트 교대
    let brk = null;
    if (nxt && !over && n < 5) {
      if (startSet.has(nxt.id)) brk = !endedAny && lead < tgt - 5 && n === n0 && !fixedStarts ? "warmup" : "manual";
      else if (!autoSplit || fixedStarts) brk = null;
      else if (changed && !endedAny && n === n0 && lead < 10 && looksWarmup(act.slice(seg0, k + 1), act)) brk = "warmup";
      else if (changed) brk = finishing ? "end" : "loose";
      else if (gap >= SET_BREAK && finishing) brk = "end";
      else if (gap >= SET_BREAK_LOOSE && lead >= tgt - 5) brk = "loose";
      else if (gap >= (peopleKnown(act.slice(seg0, k + 1)) ? WARMUP_BREAK : SET_BREAK_LOOSE)
               && !endedAny && n === n0 && lead < 10 && looksWarmup(act.slice(seg0, k + 1), act)) brk = "warmup";
    }
    const nextSide = (w) => {
      const [a, b] = w === "us" ? [us + 1, them] : [us, them + 1];
      return deciding && !swapped && Math.max(a, b) >= SWITCH_AT ? flip[side] : side;
    };
    let auto;
    if (!nxt || ["end", "manual", "loose"].includes(brk)) auto = finishing || (!nxt || us === them ? null : us > them ? "us" : "them");
    else if (brk === "warmup") auto = null;
    else if (over) auto = team(nxt.serve_side);
    else {
      let ok = ["us", "them"].filter((w) => (nxt.serve_side === nextSide(w) ? "us" : "them") === w);
      if (ok.length === 2) {
        const sw = ok.filter((w) => nextSide(w) !== side);
        ok = gap >= SWITCH_PAUSE ? sw : ok.filter((w) => !sw.includes(w));
      }
      auto = ok.length === 1 ? ok[0] : team(nxt.serve_side);
    }
    const fixed = overrides[String(r.id)];
    const winner = fixed === "us" || fixed === "them" ? fixed : auto;
    const before = [us, them], our = side;
    if (!over && winner === "us") us++;
    else if (!over && winner === "them") them++;
    if (!over && winner && deciding && !swapped && Math.max(us, them) >= SWITCH_AT) { side = flip[side]; swapped = true; }
    const row = { id: r.id, server, winner, auto, fixed: fixed === "us" || fixed === "them", before, after: [us, them],
      after_end: over, set: n, target: tgt, our };
    if (pre.length) row.missed_before = pre;
    const post = over ? [] : addMissed(missA[String(r.id)]);
    if (post.length) { row.missed_after = post; row.after = [us, them]; }
    out.push(row);
    const ended = setOver(us, them, tgt);
    over = over || ended;
    if (!brk && nxt && n < 5 && (startSet.has(nxt.id) || (autoSplit && over && (gap >= SET_BREAK || changed)))) brk = "end";
    if (brk === "warmup") {
      for (const x of out.slice(seg0)) Object.assign(x, { warmup: true, after_end: true, winner: null, after: [0, 0], before: [0, 0] });
      us = them = 0; over = false; fresh = true; seg0 = out.length; side = ourSide; swapped = false;
    } else if (brk) {
      if ((brk === "loose" || brk === "manual") && !ended) row.set_forced = true;
      if (brk === "manual") row.set_manual = true;
      row.set_end = true; endedAny = true;
      n++; tgt = setTarget(n); us = them = 0; over = false; fresh = true; seg0 = out.length;
      side = (n - n0) % 2 === 0 || !swap ? ourSide : flip[ourSide]; swapped = false;
    }
  });
  return out;
}
function setsOf(score) {
  const sets = new Map();
  for (const s of score) {
    const no = s.set || 1;
    if (!sets.has(no)) sets.set(no, { no, final: [0, 0], target: s.target || 21, forced: false });
    const d = sets.get(no);
    if (s.warmup) continue;
    if (!s.after_end) d.final = s.after;
    d.forced = d.forced || !!s.set_forced;
  }
  return [...sets.values()];
}

// 리시브 장면 시각: 서브 공(랠리의 첫 비행) 바로 뒤에 시작하는 비행이 있으면 그게 리시브, 없으면 서브 공이 끝난 순간
function receiveContact(r, flights) {
  const fl = flights.filter((f) => f[0] >= r.start - 0.5 && f[0] <= r.end).sort((a, b) => a[0] - b[0]);
  if (!fl.length) return { t: r.start + 1.5, pos: null };
  // 서버가 공을 튀기면 공이 서버 손으로 돌아와 같은 자리에서 다시 날기 시작한다: 그런 건 서브가 아니다
  const back = (f) => fl.some((g) => g !== f && g[0] > f[0] && g[0] <= f[0] + 1.5 && Math.hypot(g[2] - f[2], g[3] - f[3]) < 0.06);
  const sv = fl.find((f) => !back(f)) || fl[0];
  const nx = fl.find((f) => f !== sv && f[0] >= sv[1] - 0.1 && f[0] <= sv[1] + 0.8);
  return nx ? { t: nx[0], pos: [nx[2], nx[3]] } : { t: sv[1], pos: null };
}

// 추천 번호: 같은 코트 쪽에서 이미 고른 리시브 중 받은 자리가 가장 가까운 선수(9인제는 자리가 고정)
function suggestReceiver(c, our, known, far = 0.18) {
  if (!c?.pos) return null;
  let best = null, bd = far;
  for (const k of known) {
    if (k.no == null || k.no < 0 || !k.c?.pos || k.s.our !== our) continue;
    const d = Math.hypot(k.c.pos[0] - c.pos[0], k.c.pos[1] - c.pos[1]);
    if (d < bd) { bd = d; best = k.no; }
  }
  return best;
}

// 선수별 리시브 수와 그 랠리를 우리가 이긴 수(서브권 되찾기)
function receiveStats(known) {
  const by = {};
  for (const k of known) {
    if (k.no == null) continue;
    const x = by[k.no] || (by[k.no] = { no: k.no, n: 0, won: 0 });
    x.n++; if (k.s.winner === "us") x.won++;
  }
  return Object.values(by).sort((a, b) => (a.no === -1) - (b.no === -1) || b.n - a.n || a.no - b.no);
}

// "7 김효경, 2 박준홍" → [{no: 7, name: "김효경"}, ...]
function parseRoster(text) {
  const out = [], seen = new Set();
  for (const part of String(text).split(/[,，\n]+/)) {
    const mm = part.trim().match(/^#?(\d{1,2})\s*(?:번)?\s*(.*)$/);
    if (!mm) continue;
    const no = Number(mm[1]);
    if (seen.has(no)) continue;
    seen.add(no); out.push({ no, name: mm[2].trim().slice(0, 12) });
  }
  return out.slice(0, 30);
}

function matchStats(rallies, score) {
  const byId = Object.fromEntries(rallies.map((r) => [r.id, r]));
  const rows = score.filter((s) => !s.after_end && s.winner);
  const serveUs = rows.filter((s) => s.server === "us"), serveThem = rows.filter((s) => s.server === "them");
  const run = { us: 0, them: 0 };
  let cur = null, len = 0, lead = { us: 0, them: 0 };
  for (const s of rows) {
    len = s.winner === cur ? len + 1 : 1; cur = s.winner;
    run[cur] = Math.max(run[cur], len);
    const d = s.after[0] - s.after[1];
    if (d > 0) lead.us = Math.max(lead.us, d); else lead.them = Math.max(lead.them, -d);
  }
  const lens = rows.map((s) => byId[s.id]).filter(Boolean).map((r) => r.end - r.start);
  return {
    n: rows.length,
    breakUs: [serveUs.filter((s) => s.winner === "us").length, serveUs.length],
    sideOut: [serveThem.filter((s) => s.winner === "us").length, serveThem.length],
    run, lead,
    avgLen: lens.length ? lens.reduce((a, b) => a + b, 0) / lens.length : 0,
    longest: rows.length ? rows.map((s) => byId[s.id]).filter(Boolean).reduce((a, b) => (b.end - b.start > a.end - a.start ? b : a)) : null,
  };
}

// ---------- 경기 분석 첫 화면 ----------
function showMatchHome() {
  app.replaceChildren(fromTemplate("tpl-match"));
  const t = matchTeams();
  const save = () => localStorage.setItem(MATCH_TEAMS_KEY, JSON.stringify(t));
  for (const k of ["us", "them"]) {
    const inp = document.getElementById(`m-${k}`);
    inp.value = t[k];
    inp.addEventListener("input", () => { t[k] = inp.value.trim(); save(); });
  }
  let setNo = null;
  const setBox = document.getElementById("m-set");
  const paintSet = () => setBox.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", Number(b.dataset.n) === setNo));
  setBox.replaceChildren(...[1, 2, 3].map((n) => el("button", { class: "chip", type: "button", "data-n": n,
    onclick: () => { setNo = setNo === n ? null : n; paintSet(); } }, `${n}세트 (${setTarget(n)}점)`)));
  let setsTotal = null;
  const totBox = document.getElementById("m-sets");
  if (totBox) {
    const paintTot = () => totBox.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.t === String(setsTotal)));
    totBox.replaceChildren(...[[null, "모름"], [1, "1개"], [2, "2개"], [3, "3개"]].map(([v, label]) => el("button", { class: "chip", type: "button",
      "data-t": String(v), onclick: () => { setsTotal = v; paintTot(); } }, label)));
    paintTot();
  }
  const sideBox = document.getElementById("m-side");
  const paintSide = () => sideBox.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.s === t.our_side));
  sideBox.replaceChildren(...[["near", "카메라 가까운 쪽"], ["far", "카메라 먼 쪽 (네트 너머)"]].map(([s, label]) =>
    el("button", { class: "chip", type: "button", "data-s": s, onclick: () => { t.our_side = s; save(); paintSide(); } }, label)));
  paintSide();
  document.getElementById("m-hint").textContent = `한 세트든 경기 전체든 그대로 올리면 세트는 자동으로 나눠요 · 팀 이름은 올린 뒤에 적어도 돼요`;

  const err = document.getElementById("m-error");
  const go = (file) => {
    err.hidden = true;
    if (!file.type.startsWith("video/") && !/\.(mp4|mov|m4v|webm|avi|3gp|mkv)$/i.test(file.name)) {
      err.textContent = "영상 파일만 올릴 수 있어요."; err.hidden = false; return;
    }
    pickMatchRange(file, (trim, court, board, second) =>
      matchSend(file, { us: t.us || "우리팀", them: t.them || "상대팀", our_side: t.our_side, set_no: setNo, sets_total: setsTotal,
        ...(court ? { court } : {}), ...(board ? { board: board.boxes, board_sides: board.sides } : {}) }, trim, second).catch(handleError));
  };
  const input = document.getElementById("m-file"), zone = document.getElementById("m-drop");
  input.addEventListener("change", () => input.files[0] && go(input.files[0]));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("drag"); e.dataTransfer.files[0] && go(e.dataTransfer.files[0]); });

  const items = matchHistory();
  if (items.length) {
    document.getElementById("m-history").hidden = false;
    document.getElementById("m-history-list").replaceChildren(...items.map((h) =>
      el("li", {}, el("a", { href: `#/job/${h.id}` },
        el("span", {}, el("b", {}, `${h.us} vs ${h.them}`), h.set_no ? ` · ${h.set_no}세트` : "",
          h.sets ? ` · ${h.sets}세트 경기 · 세트 ${h.final[0]}:${h.final[1]}` : h.final ? ` · ${h.final[0]}:${h.final[1]}` : ""),
        el("span", { class: "muted small" }, new Date(h.at).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" }))))));
  }
}

// 올릴 구간 고르기: 경기 전 몸풀기·세트 끝난 뒤를 빼면 줄이기·올리기·분석이 모두 빨라진다
function pickMatchRange(file, done) {
  const url = URL.createObjectURL(file);
  let court = null, board = null, secondCam = null;
  const finish = (trim) => {
    const cam = secondCam?.get();
    if (cam && !cam.court2 && !cam.board
        && !confirm("두 번째 영상에 코트 모서리도 점수판 칸도 표시하지 않았어요. 이대로면 두 번째 영상은 호루라기 소리만 함께 써요. 이대로 올릴까요?")) return;
    URL.revokeObjectURL(url); secondCam?.close();
    done(trim, court, cam?.board || board, cam);
  };
  const video = el("video", { src: url, controls: true, playsinline: true, muted: true, preload: "metadata", class: "trim-video" });
  let start = 0, end = null;
  const label = el("p", { class: "trim-label" });
  const paint = () => {
    const len = (end ?? video.duration ?? 0) - start;
    label.textContent = `시작 ${fmtClock(start)} → 끝 ${end == null ? "영상 끝" : fmtClock(end)} · ${fmtClock(Math.max(0, len || 0))}`;
    cut.disabled = !(start > 0.5 || (end != null && end < video.duration - 0.5));
  };
  const cut = el("button", { class: "btn", type: "button", disabled: true, onclick: () => {
    if ((end ?? video.duration) - start < 60) return alert("구간이 너무 짧아요. 1분 넘게 골라 주세요.");
    finish({ start: Math.round(start * 100) / 100, end: Math.round((end ?? video.duration) * 100) / 100 });
  } }, "✂️ 이 구간만 올리기");
  video.addEventListener("loadedmetadata", paint);
  video.addEventListener("error", () => finish(null), { once: true });    // 이 브라우저에서 못 여는 영상: 통째로
  const mainBoard = boardPicker(video, (b) => { board = b; });
  app.replaceChildren(el("section", { class: "card trim" },
    el("h2", {}, "올릴 구간 고르기"),
    el("p", { class: "muted" }, "경기 시작 전 몸풀기나 세트가 끝난 뒤 장면이 길면 빼고 올려 주세요. 올리기와 분석이 그만큼 빨라져요. 첫 서브 조금 전에서 멈추고 '여기부터', 마지막 득점 조금 뒤에서 멈추고 '여기까지'를 눌러요."),
    video, label,
    el("div", { class: "trim-row" },
      el("button", { class: "btn ghost small", type: "button", onclick: () => {
        start = Math.min(video.currentTime, (end ?? video.duration) - 1); paint(); } }, "⏮ 여기부터"),
      el("button", { class: "btn ghost small", type: "button", onclick: () => {
        end = Math.max(video.currentTime, start + 1); if (end >= video.duration - 0.5) end = null; paint(); } }, "여기까지 ⏭"),
      el("button", { class: "btn ghost small", type: "button", onclick: () => { start = 0; end = null; paint(); } }, "↺ 처음부터 끝까지")),
    courtPicker(video, (c) => { court = c; }),
    mainBoard,
    (secondCam = secondPicker(mainBoard)).el,
    el("div", { class: "trim-row" }, cut,
      el("button", { class: "btn ghost", type: "button", onclick: () => finish(null) }, "전체 올리기"))));
  paint();
}

// 점수판 숫자 칸 감싸기: 숫자를 읽지 않고, 랠리 사이에 어느 칸이 바뀌었는지(=누가 득점)만 본다.
// 점수판이 작게 찍히니 먼저 점수판을 눌러 크게 본 뒤, 숫자 칸을 손가락으로 끌어 네모로 감싼다(1~2칸).
function boardPicker(video, onChange, opt = {}) {
  const zoomSize = opt.zoom || 0.08;            // 점수판 영상은 점수판이 크게 찍혀 덜 확대한다
  const canvas = el("canvas", { class: "court-canvas", hidden: true });
  const note = el("p", { class: "muted small" }, opt.note || "선택 사항이에요. 점수판이 화면에 보이면 득점 팀을 한 번 더 확인해요. 한 팀 숫자만 잘 보여도 돼요.");
  let frame = null, zoom = null, boxes = [], drag = null, sides = [];
  const who = el("div", {});
  // 칸마다 어느 코트 쪽 팀 점수인지(모르면 분석하며 맞춰 봄). 코트를 바꾸면 기록원도 점수판을 바꾸니 '쪽'으로 묻는다
  const paintWho = () => who.replaceChildren(...boxes.map((_, i) => el("div", { class: "fit-row" },
    el("span", { class: "small" }, `${i + 1}번 칸 (${i ? "하늘색" : "노란색"})은`),
    ...(opt.sides || [["near", "카메라 가까운 쪽 팀"], ["far", "먼 쪽 팀"], [null, "모름"]]).map(([v, label]) =>
      el("button", { class: `chip ${(sides[i] ?? null) === v ? "on" : ""}`, type: "button",
        onclick: () => { sides[i] = v; paintWho(); status(); } }, label)))));
  const view = () => {                          // 지금 캔버스에 보이는 영역(원본 비율)
    if (!zoom) return { x: 0, y: 0, w: 1, h: 1 };
    const w = zoom.s, h = zoom.s;               // 가로·세로 같은 비율만큼(화면 비율 유지)
    return { x: Math.min(1 - w, Math.max(0, zoom.cx - w / 2)), y: Math.min(1 - h, Math.max(0, zoom.cy - h / 2)), w, h };
  };
  const draw = () => {
    const g = canvas.getContext("2d"), W = canvas.width, H = canvas.height, v = view();
    g.imageSmoothingEnabled = !zoom;
    g.drawImage(frame, v.x * frame.width, v.y * frame.height, v.w * frame.width, v.h * frame.height, 0, 0, W, H);
    g.lineWidth = Math.max(2, W / 250);
    const toC = ([x0, y0, x1, y1]) => [(x0 - v.x) / v.w * W, (y0 - v.y) / v.h * H, (x1 - x0) / v.w * W, (y1 - y0) / v.h * H];
    [...boxes, ...(drag ? [drag] : [])].forEach((b, i) => {
      const [x, y, w, h] = toC(b);
      g.strokeStyle = i === 0 ? "#ffd600" : "#00e5ff"; g.strokeRect(x, y, w, h);
      g.fillStyle = g.strokeStyle; g.font = `bold ${Math.max(14, W / 28)}px sans-serif`; g.fillText(String(i + 1), x, y - 4);
    });
  };
  const status = () => {
    note.textContent = !zoom ? "점수판이 있는 곳을 눌러 주세요. 크게 보여 드려요."
      : boxes.length === 0 ? "숫자 칸 하나를 손가락으로 끌어서 네모로 감싸 주세요(사람이 자주 가리지 않는 칸이면 더 좋아요)."
      : boxes.length === 1 ? "✅ 한 칸 기억했어요. 상대 팀 숫자도 보이면 하나 더 감싸 주세요(없으면 이대로 두면 돼요)."
      : "✅ 두 칸 다 기억했어요. 아래에서 칸마다 어느 쪽 팀 점수인지 골라 주세요.";
    onChange(boxes.length ? { boxes: boxes.map((b) => b.map((v) => Math.round(v * 10000) / 10000)),
      sides: boxes.map((_, i) => sides[i] ?? null) } : null);
    paintWho();
  };
  const at = (e) => {
    const r = canvas.getBoundingClientRect(), v = view();
    return [v.x + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * v.w, v.y + Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) * v.h];
  };
  canvas.addEventListener("pointerdown", (e) => {
    if (!zoom) { const [x, y] = at(e); zoom = { cx: x, cy: y, s: zoomSize }; draw(); status(); return; }
    if (boxes.length >= 2) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    const p = at(e);
    drag = [...p, ...p];
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const [x, y] = at(e);
    drag[2] = x; drag[3] = y; draw();
  });
  canvas.addEventListener("pointerup", () => {
    if (!drag) return;
    const [a, b, c, d] = drag;
    drag = null;
    const box = [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)];
    if (box[2] - box[0] > 0.002 && box[3] - box[1] > 0.002) boxes.push(box);
    draw(); status();
  });
  const grab = () => {
    if (!video.videoWidth) return alert("영상이 아직 열리지 않았어요. 잠시 뒤에 눌러 주세요.");
    video.pause();
    frame = document.createElement("canvas");
    frame.width = video.videoWidth; frame.height = video.videoHeight;
    frame.getContext("2d").drawImage(video, 0, 0);
    const side = Math.min(1280, video.videoWidth);
    canvas.width = side; canvas.height = Math.round(side * video.videoHeight / video.videoWidth);
    zoom = null; boxes = []; sides = []; canvas.hidden = false; redo.hidden = false; start.hidden = true;
    draw(); status();
  };
  const start = el("button", { class: "btn ghost small", type: "button", onclick: grab }, "🔢 점수판 숫자 감싸기");
  const redo = el("button", { class: "btn ghost small", type: "button", hidden: true, onclick: grab }, "↺ 다시 하기");
  return el("div", { class: "court-pick" },
    el("h3", {}, opt.title || "점수판 알려 주기"),
    el("p", { class: "muted small" }, "점수판 숫자가 잘 보이는 장면에서 멈추고 아래 버튼을 눌러요."),
    el("div", { class: "trim-row" }, start, redo), canvas, note, who,
    el("p", { class: "muted small" }, "세트가 바뀌면 코트와 함께 점수판도 바꾸니, 첫 세트 기준으로 골라 주세요. 모르면 '모름'이어도 돼요(코트 모서리를 눌렀으면 알아서 맞춰요)."));
}

// 두 번째 영상: 같은 경기를 다른 휴대폰으로 찍은 것. 반대편 끝에서 마주 보고 찍었으면 그쪽 코트는 그 영상으로 보고
// (서브 쪽·세레모니), 점수판이 보이면 점수판 칸으로 득점 팀을 정한다. 두 영상은 소리로 시간을 맞춘다
function secondPicker(mainBoard) {
  let file = null, url = null, board = null, court2 = null;
  const input = el("input", { type: "file", accept: "video/*", hidden: true });
  const box = el("div", {});
  const pickBtn = el("button", { class: "btn ghost small", type: "button", onclick: () => input.click() }, "📱 두 번째 영상 고르기");
  const drop = el("button", { class: "btn ghost small", type: "button", hidden: true, onclick: () => clear() }, "✕ 두 번째 영상 빼기");
  const clear = () => {
    if (url) URL.revokeObjectURL(url);
    file = url = board = court2 = null; input.value = "";
    box.replaceChildren(); drop.hidden = true; pickBtn.textContent = "📱 두 번째 영상 고르기"; mainBoard.hidden = false;
  };
  input.addEventListener("change", () => {
    const f = input.files[0];
    if (!f) return;
    if (!f.type.startsWith("video/") && !/\.(mp4|mov|m4v|webm|avi|3gp|mkv)$/i.test(f.name)) return alert("영상 파일만 고를 수 있어요.");
    clear();
    file = f; url = URL.createObjectURL(f);
    const v = el("video", { src: url, controls: true, playsinline: true, muted: true, preload: "metadata", class: "trim-video" });
    box.replaceChildren(v,
      courtPicker(v, (c) => { court2 = c; }, { title: "반대편에서 찍었으면: 이 영상의 코트 네 모서리" }),
      boardPicker(v, (b) => { board = b; mainBoard.hidden = !!b; }, { zoom: 0.3, title: "점수판이 보이면: 이 영상의 점수판 숫자 칸",
        note: "점수판만 찍은 영상이거나 이 영상에 점수판이 더 잘 보이면 숫자 칸을 감싸 주세요. 그러면 첫 번째 영상의 점수판은 안 써요.",
        sides: [["near", "첫 번째 영상에서 가까운 쪽 팀"], ["far", "첫 번째 영상에서 먼 쪽 팀"], [null, "모름"]] }));
    drop.hidden = false; pickBtn.textContent = "📱 다른 영상 고르기";
  });
  const el_ = el("div", { class: "court-pick" },
    el("h3", {}, "두 번째 영상 (다른 휴대폰)"),
    el("p", { class: "muted small" }, "선택 사항이지만 점수가 훨씬 정확해져요. 같은 경기를 다른 휴대폰으로 찍었으면 함께 올려 주세요. 반대편 끝에서 마주 보고 찍은 영상이면 그쪽 코트(서브·세레모니)는 그 영상으로 보고, 점수판만 찍은 영상이면 점수판으로 득점 팀을 정해요. 소리로 두 영상의 시간을 맞추니 소리를 켜고 찍고, 첫 번째 영상보다 조금 먼저 켜서 조금 늦게 꺼 주세요."),
    el("div", { class: "trim-row" }, pickBtn, drop), input, box);
  return { el: el_, get: () => (file ? { file, board, court2 } : null), close: () => { if (url) URL.revokeObjectURL(url); } };
}

// 두 번째 영상 올리기. 점수판 칸만 표시했으면 칸 둘레만 잘라 아주 작게(초당 5장), 코트도 봐야 하면 첫 번째 영상처럼
// 1280px로 줄이며 바로 올린다. 소리는 되도록 그대로 옮긴다(시간 맞추기·호루라기). 반환: { id, boxes(올린 영상 기준 칸) }
async function sendSecond(file, { board, court2 }) {
  const boxes = board?.boxes || null;
  const cropOnly = !!boxes && !court2;
  const startUp = async (size, stream, name) => {
    const { res, body } = await api("api/uploads", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: name, size, stream, kind: "board" }) });
    if (!res.ok) throw new Error(body.error || body.detail || "두 번째 영상을 올리지 못했어요.");
    return body;
  };
  const complete = async (id, size) => {
    const done = await api(`api/uploads/${id}/complete`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ size }) });
    if (!done.res.ok || !done.body.board_id) throw new Error(done.body.error || "두 번째 영상을 올리지 못했어요.");
    return done.body.board_id;
  };
  if (window.VideoEncoder && window.VideoDecoder && window.WritableStream) {
    let input = null;
    try {
      mediabunny ||= await import("./vendor/mediabunny.min.mjs");
      const mb = mediabunny;
      input = new mb.Input({ source: new mb.BlobSource(file), formats: mb.ALL_FORMATS });
      const track = await input.getPrimaryVideoTrack();
      if (!(await input.getPrimaryAudioTrack())) throw new Error("소리 없음");
      const w = track.displayWidth, h = track.displayHeight;
      const even = (v) => Math.max(2, Math.floor(v / 2) * 2);
      if (cropOnly) {
        const x0 = Math.min(...boxes.map((b) => b[0])), y0 = Math.min(...boxes.map((b) => b[1]));
        const x1 = Math.max(...boxes.map((b) => b[2])), y1 = Math.max(...boxes.map((b) => b[3]));
        const mx = Math.max(0.04, (x1 - x0) * 0.3), my = Math.max(0.04, (y1 - y0) * 0.3);
        const left = even(Math.max(0, x0 - mx) * w), top = even(Math.max(0, y0 - my) * h);
        const width = Math.min(even(Math.min(1, x1 + mx) * w - left), even(w - left));
        const height = Math.min(even(Math.min(1, y1 + my) * h - top), even(h - top));
        const scale = Math.min(1, 480 / Math.max(width, height));
        const output = new mb.Output({ format: new mb.Mp4OutputFormat({ fastStart: "in-memory" }), target: new mb.BufferTarget() });
        const conv = await mb.Conversion.init({ input, output, showWarnings: false,
          video: { crop: { left, top, width, height }, width: even(width * scale), codec: "avc", bitrate: 300_000, frameRate: 5, forceTranscode: true } });
        if (!conv.isValid || conv.discardedTracks.length) throw new Error("이 기기에서 줄일 수 없는 형식");
        conv.onProgress = (p) => setProgress(`두 번째 영상(점수판) 줄이는 중… ${Math.round(p * 100)}%`, 0.005 * p);
        await conv.execute();
        const blob = new Blob([output.target.buffer], { type: "video/mp4" });
        const up = await startUp(blob.size, false, "board.mp4");
        const chunk = up.chunk_size || 4 * 1024 * 1024;
        for (let offset = 0; offset < blob.size; ) {
          setProgress(`두 번째 영상 올리는 중… ${Math.round((offset / blob.size) * 100)}%`, 0.005);
          offset = await putChunk(up.upload_id, offset, blob.slice(offset, offset + chunk));
        }
        const r4 = (v) => Math.round(v * 10000) / 10000;
        return { id: await complete(up.upload_id, blob.size), boxes: boxes.map(([a, b, c, d]) => [r4((a * w - left) / width),
          r4((b * h - top) / height), r4((c * w - left) / width), r4((d * h - top) / height)]) };
      }
      // 코트까지 보는 영상: 통째로 줄이며 만들어지는 대로 올린다(메모리를 거의 안 씀)
      const scale = Math.min(1, MATCH_SIDE / Math.max(w, h));
      let fps = null, dur = 0;
      try { fps = (await track.computePacketStats(90)).averagePacketRate; } catch {}
      try { dur = await input.computeDuration(); } catch {}
      const up = await startUp(0, true, "second.mp4");
      let sent = 0, made = 0, frac = 0, chain = Promise.resolve();
      const pending = [];
      const target = new mb.StreamTarget(new WritableStream({
        async write(chunk) {
          if (chunk.position !== made) throw new Error("non-sequential write");
          const data = chunk.data.slice(), at = made;
          made += data.byteLength;
          chain = chain.then(async () => {
            sent = await putChunk(up.upload_id, at, data);
            setProgress(`두 번째 영상 줄이며 올리는 중… ${Math.round(frac * 100)}% (${Math.round(sent / 1048576)}MB)`, 0.005 * frac);
          });
          pending.push(chain);
          while (pending.length > 3) await pending.shift();
        },
        async close() { await chain; },
      }), { chunked: true, chunkSize: up.chunk_size || 4 * 1024 * 1024 });
      const output = new mb.Output({ format: new mb.Mp4OutputFormat({ fastStart: "fragmented" }), target });
      const conv = await mb.Conversion.init({ input, output, showWarnings: false,
        video: { width: even(w * scale), codec: "avc", bitrate: dur > 35 * 60 ? 1_600_000 : MATCH_BITRATE, forceTranscode: true,
          ...(fps && fps > 31 ? { frameRate: 30 } : {}) } });
      if (!conv.isValid || conv.discardedTracks.length) throw new Error("이 기기에서 줄일 수 없는 형식");
      conv.onProgress = (p) => { frac = p; };
      await conv.execute();
      await chain;
      if (sent < 1000) throw new Error("빈 영상");
      return { id: await complete(up.upload_id, sent), boxes };
    } catch (e) {
      if (e instanceof NeedCode) throw e;
      if (String(e?.message) === "소리 없음") throw new Error("두 번째 영상에 소리가 없어 첫 번째 영상과 시간을 맞출 수 없어요. 소리를 켜고 찍어 주세요.");
      console.warn("두 번째 영상 줄이기 실패 → 원본을 올림", e);
    } finally {
      input?.dispose?.();
    }
  }
  const up = await startUp(file.size, false, file.name || "second.mp4");    // 원본 그대로
  const chunk = up.chunk_size || 4 * 1024 * 1024;
  for (let offset = 0; offset < file.size; ) {
    setProgress(`두 번째 영상 올리는 중… ${Math.round((offset / file.size) * 100)}%`, 0.005);
    offset = await putChunk(up.upload_id, offset, file.slice(offset, offset + chunk));
  }
  return { id: await complete(up.upload_id, file.size), boxes };
}

// 코트 네 모서리 누르기: 체육관마다 카메라 자리가 달라도, 코트가 화면 어디인지 알면 서브 쪽을 훨씬 잘 맞힌다
// (서브 직전 리시브 대형으로 판단). 순서는 상관없고, 화면 아래쪽 두 점이 가까운 엔드라인.
function courtPicker(video, onChange, opt = {}) {
  const canvas = el("canvas", { class: "court-canvas", hidden: true });
  const note = el("p", { class: "muted small" }, "선택 사항이에요. 하면 서브한 팀(점수)을 더 정확하게 맞혀요.");
  const redo = el("button", { class: "btn ghost small", type: "button", hidden: true, onclick: () => grab() }, "↺ 처음부터");
  const back = el("button", { class: "btn ghost small", type: "button", hidden: true,
    onclick: () => { pts.pop(); draw(); status(); } }, "↶ 마지막 점 지우기");
  let pts = [], frame = null, drag = null;
  const draw = () => {
    const g = canvas.getContext("2d"), w = canvas.width, h = canvas.height;
    g.drawImage(frame, 0, 0, w, h);
    g.lineWidth = Math.max(2, w / 300);
    if (pts.length === 4) {
      // 순서 없이 눌러도 사각형이 되게: 가운데를 기준으로 각도 순서로 잇는다
      const cx = pts.reduce((a, p) => a + p[0], 0) / 4, cy = pts.reduce((a, p) => a + p[1], 0) / 4;
      const ring = [...pts].sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
      g.fillStyle = "rgba(255, 214, 0, .25)"; g.strokeStyle = "#ffd600";
      g.beginPath(); ring.forEach(([x, y], i) => (i ? g.lineTo : g.moveTo).call(g, x * w, y * h)); g.closePath(); g.fill(); g.stroke();
    }
    pts.forEach(([x, y], i) => {
      g.fillStyle = drag?.i === i ? "#ffd600" : "#ff3b30"; g.beginPath(); g.arc(x * w, y * h, Math.max(6, w / 70), 0, 7); g.fill();
      g.strokeStyle = "#fff"; g.lineWidth = Math.max(1.5, w / 600); g.stroke();
      g.fillStyle = "#fff"; g.font = `bold ${Math.max(14, w / 30)}px sans-serif`; g.fillText(String(i + 1), x * w + w / 60, y * h - w / 60);
    });
    if (drag) {               // 끄는 동안: 손가락에 가린 곳을 반대쪽 위 모서리에 크게(돋보기)
      const [x, y] = pts[drag.i], R = Math.round(w / 7), Z = 3;
      const cx = x < 0.5 ? w - R - 8 : R + 8, cy = R + 8;
      g.save(); g.beginPath(); g.arc(cx, cy, R, 0, 7); g.clip();
      const fw = frame.width, fh = frame.height, sw = (2 * R / Z) * fw / w, sh = (2 * R / Z) * fh / h;
      g.drawImage(frame, x * fw - sw / 2, y * fh - sh / 2, sw, sh, cx - R, cy - R, 2 * R, 2 * R);
      g.strokeStyle = "#ff3b30"; g.lineWidth = 2;
      g.beginPath(); g.moveTo(cx - 12, cy); g.lineTo(cx + 12, cy); g.moveTo(cx, cy - 12); g.lineTo(cx, cy + 12); g.stroke();
      g.restore();
      g.strokeStyle = "#fff"; g.lineWidth = 3; g.beginPath(); g.arc(cx, cy, R, 0, 7); g.stroke();
    }
  };
  const status = () => {
    if (pts.length < 4) note.textContent = `코트 바깥 선의 모서리 4곳을 눌러 주세요 (${pts.length}/4) · 먼 쪽 모서리는 네트 너머 끝이에요. 화면 밖이면 대략 그쪽 끝을 눌러도 돼요. 잘못 눌렀으면 점을 끌어서 옮기면 돼요.`;
    else note.textContent = "✅ 코트 위치를 기억했어요. 노란 칸이 코트와 안 맞으면 빨간 점을 끌어서 모서리에 맞춰 주세요(끄는 동안 위쪽에 크게 보여요).";
    back.hidden = !pts.length;
    onChange(pts.length === 4 ? pts.map(([x, y]) => [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000]) : null);
  };
  const grab = () => {
    if (!video.videoWidth) return alert("영상이 아직 열리지 않았어요. 잠시 뒤에 눌러 주세요.");
    video.pause();
    frame = document.createElement("canvas");
    frame.width = video.videoWidth; frame.height = video.videoHeight;
    frame.getContext("2d").drawImage(video, 0, 0);
    const side = Math.min(1280, video.videoWidth);
    canvas.width = side; canvas.height = Math.round(side * video.videoHeight / video.videoWidth);
    pts = []; drag = null; canvas.hidden = false; redo.hidden = false; start.hidden = true;
    draw(); status();
  };
  // 누르면 점 찍기, 이미 있는 점 근처를 누르면 그 점을 끌어 옮기기(새로 찍은 점도 손을 떼기 전까지 끌 수 있다)
  const at = (e) => {
    const b = canvas.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (e.clientY - b.top) / b.height)), b];
  };
  canvas.addEventListener("pointerdown", (e) => {
    const [x, y, b] = at(e);
    let best = -1, bd = 32;                                   // 손가락 굵기쯤(화면 픽셀)
    pts.forEach(([px, py], i) => {
      const d = Math.hypot((px - x) * b.width, (py - y) * b.height);
      if (d < bd) { bd = d; best = i; }
    });
    if (best < 0) {
      if (pts.length >= 4) return;
      pts.push([x, y]); best = pts.length - 1;
    }
    drag = { i: best, id: e.pointerId };
    canvas.setPointerCapture(e.pointerId);
    e.preventDefault();
    draw();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const [x, y] = at(e);
    pts[drag.i] = [x, y];
    draw();
  });
  const end = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    drag = null;
    draw(); status();
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  const start = el("button", { class: "btn ghost small", type: "button", onclick: grab }, "📐 코트 네 모서리 누르기");
  return el("div", { class: "court-pick" },
    el("h3", {}, opt.title || "코트 위치 알려 주기"),
    el("p", { class: "muted small" }, "코트 전체가 잘 보이는 장면에서 멈추고 아래 버튼을 눌러요."),
    el("div", { class: "trim-row" }, start, back, redo), canvas, note);
}

// 4MB 조각 하나 올리기. 끊기면 몇 번 다시 시도하고, 서버가 받은 위치를 돌려준다
async function putChunk(id, offset, blob) {
  for (let failures = 0; ; ) {
    let res, body;
    try {
      ({ res, body } = await api(`api/uploads/${id}?offset=${offset}`, {
        method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: blob }));
    } catch (e) {
      if (e instanceof NeedCode) throw e;
      res = { ok: false, status: 0 }; body = {};
    }
    if (res.ok) return body.received;
    if (res.status === 409 && typeof body.received === "number") return body.received;
    if (res.status === 0 && document.hidden) { await untilVisible(); continue; }      // 다른 앱에 갔다 오면 이어서
    if (res.status === 0 && ++failures < 8) { await new Promise((r) => setTimeout(r, Math.min(15000, 1500 * failures))); continue; }
    throw new Error(body.error || "업로드가 끊겼어요. 인터넷 연결을 확인하고 다시 올려 주세요.");
  }
}

async function startMatchUpload(file, settings, stream, direct = false) {
  const { res, body } = await api("api/uploads", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: stream ? "set.mp4" : file.name || "set.mp4", size: stream ? 0 : file.size,
      stream, direct, kind: "match", match: settings }),
  });
  if (!res.ok) throw new Error(body.error || body.detail || "업로드를 시작하지 못했어요.");
  return body;
}

async function finishMatchUpload(id, size, settings) {
  clearTimeout(liveTimer);
  const { res, body } = await api(`api/uploads/${id}/complete`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ size, match: settings }) });
  if (!res.ok) throw new Error(body.error || "업로드를 마치지 못했어요.");
  rememberMatch(body.job_id, { us: settings.us, them: settings.them, set_no: settings.set_no });
  location.hash = `#/job/${body.job_id}`;
}

// 이 기기에서 1280px·30fps로 줄이면서 만들어지는 대로 바로 올린다(25분 영상도 메모리를 거의 안 씀)
async function streamMatch(file, settings, live, trim) {
  if (!window.VideoDecoder || !window.VideoEncoder || !window.WritableStream) return false;
  mediabunny ||= await import("./vendor/mediabunny.min.mjs");
  const mb = mediabunny;
  const input = new mb.Input({ source: new mb.BlobSource(file), formats: mb.ALL_FORMATS });
  try {
    const track = await input.getPrimaryVideoTrack();
    if (!track) return false;
    const w = track.displayWidth, h = track.displayHeight;
    const scale = Math.min(1, MATCH_SIDE / Math.max(w, h));
    const even = (v) => Math.max(2, Math.round(v / 2) * 2);
    let fps = null;
    try { fps = (await track.computePacketStats(90)).averagePacketRate; } catch {}
    const up = await startMatchUpload(file, settings, true);
    live.id = up.upload_id;
    // 조각을 올리는 동안에도 다음 조각을 계속 줄인다(올리기를 기다리지 않음). 최대 3조각까지 앞서 감
    let sent = 0, made = 0, frac = 0, chain = Promise.resolve();
    const pending = [];
    const target = new mb.StreamTarget(new WritableStream({
      async write(chunk) {
        if (chunk.position !== made) throw new Error("non-sequential write");
        const data = chunk.data.slice(), at = made;
        made += data.byteLength;
        chain = chain.then(async () => {
          sent = await putChunk(up.upload_id, at, data);
          setProgress(`영상 줄이며 올리는 중… ${Math.round(frac * 100)}% (${Math.round(sent / 1048576)}MB 올림)`, 0.01 + 0.04 * frac);
        });
        pending.push(chain);
        while (pending.length > 3) await pending.shift();
      },
      async close() { await chain; },
    }), { chunked: true, chunkSize: up.chunk_size || 4 * 1024 * 1024 });
    const output = new mb.Output({ format: new mb.Mp4OutputFormat({ fastStart: "fragmented" }), target });
    // 경기 전체(여러 세트)처럼 긴 영상은 조금 더 줄여 올린다(1시간 ≈ 0.8GB)
    let dur = trim ? trim.end - trim.start : 0;
    if (!dur) try { dur = await input.computeDuration(); } catch {}
    const video = { width: even(w * scale), codec: "avc", bitrate: dur > 35 * 60 ? 1_600_000 : MATCH_BITRATE, forceTranscode: true,
      ...(fps && fps > 31 ? { frameRate: 30 } : {}) };
    const conv = await mb.Conversion.init({ input, output, video, audio: { codec: "aac", bitrate: 96000 }, showWarnings: false,
      ...(trim ? { trim: { start: trim.start, end: trim.end } } : {}) });
    if (!conv.isValid || conv.discardedTracks.some((d) => d.track.type === "video")) return false;
    document.getElementById("progress-note").textContent =
      `영상을 ${even(w * scale)}×${even(h * scale)}로 줄이면서 바로 올려요. 이 화면이 열려 있는 동안 화면이 꺼지지 않게 해 둘게요. 다 올라가면 분석(5~10분)은 서버가 하니 화면을 닫아도 돼요.`;
    conv.onProgress = (p) => { frac = p; setProgress(`영상 줄이며 올리는 중… ${Math.round(p * 100)}% (${Math.round(sent / 1048576)}MB)`, 0.01 + 0.04 * p); };
    await conv.execute();
    await chain;
    if (sent < 1000) throw new Error("빈 영상");
    await finishMatchUpload(up.upload_id, sent, live.settings);
    return true;
  } finally {
    input.dispose?.();
  }
}

async function matchSend(file, settings, trim = null, second = null) {
  if (trim) settings = { ...settings, trim };
  const limit = (session.match_max_mb || 1500) * 1024 * 1024;
  app.replaceChildren(fromTemplate("tpl-progress"));
  keepAwake(true);
  try {
    if (second) {
      setProgress("두 번째 영상 준비 중…", 0.002);
      try {
        const b = await sendSecond(second.file, second);
        settings = { ...settings, board_video: b.id, ...(second.court2 ? { court2: second.court2 } : {}),
          ...(second.board ? { board: b.boxes, board_second: true } : { board_second: false }) };
      } catch (e) {
        if (e instanceof NeedCode) throw e;
        if (second.board) {                     // 칸 위치는 두 번째 영상 기준이라 같이 뺀다
          const { board, board_sides, ...rest } = settings;
          settings = rest;
        }
        if (!confirm(`${e.message || "두 번째 영상을 올리지 못했어요."}\n첫 번째 영상만 올릴까요?`)) { showMatchHome(); return; }
      }
    }
    const live = matchLiveCard(settings, null);
    app.append(live.el);
    setProgress("영상 준비 중…", 0.01);
    let why = "";
    try {
      if (await streamMatch(file, settings, live, trim)) return;
      why = window.VideoEncoder ? "이 영상 형식을 이 기기에서 줄일 수 없어요" : "이 브라우저는 영상 줄이기를 지원하지 않아요";
    } catch (e) {
      if (e instanceof NeedCode) throw e;
      console.warn("이 기기에서 줄여 올리기 실패 → 원본을 올림", e);
      why = `이 기기에서 줄이다 멈췄어요(${String(e?.message || e).slice(0, 60)})`;
    }
    live.id = null;
    const direct = (session.direct_max_mb || 0) * 1024 * 1024;
    if (direct && file.size <= direct) return await directMatch(file, live, why);
    if (file.size > limit) {
      live.el.remove();
      return showError(`이 기기에서 영상을 줄이지 못했고, 원본이 너무 커요(${Math.round(file.size / 1048576)}MB). ${session.match_max_mb || 1500}MB 이하로 올려 주세요. 컴퓨터의 크롬 브라우저에서 올리면 자동으로 줄여서 올라가요.`, "올리지 못했어요");
    }
    document.getElementById("progress-note").textContent = "원본 영상을 그대로 올려요. 크기가 커서 시간이 걸릴 수 있어요. 이 화면이 열려 있는 동안 화면이 꺼지지 않게 해 둘게요.";
    try {
      const up = await startMatchUpload(file, settings, false);
      live.id = up.upload_id;
      const chunk = up.chunk_size || 4 * 1024 * 1024;
      let offset = 0;
      while (offset < file.size) {
        setProgress(`업로드 중… ${Math.round((offset / file.size) * 100)}%`, 0.01 + (offset / file.size) * 0.04);
        offset = await putChunk(up.upload_id, offset, file.slice(offset, offset + chunk));
      }
      await finishMatchUpload(up.upload_id, file.size, live.settings);
    } catch (e) {
      if (e instanceof NeedCode) throw e;
      live.el.remove();
      showError(e.message || "업로드하지 못했어요.", "올리지 못했어요");
    }
  } finally {
    keepAwake(false);
  }
}

// 원본을 Cloud Storage로 바로 올린다(용량 제한이 크고, 끊겨도 이어서). 줄이기는 서버가 한다
async function directMatch(file, live, why) {
  const MB = 1048576;
  document.getElementById("progress-note").textContent =
    `${why ? why + ". " : ""}원본(${file.size >= 1024 * MB ? `${(file.size / MB / 1024).toFixed(1)}GB` : `${Math.round(file.size / MB)}MB`})을 그대로 올리고 서버에서 줄여요. 시간이 걸리니 와이파이에서 올리는 걸 추천해요. 이 화면은 열어 두세요(화면 꺼짐은 자동으로 막아요).`;
  try {
    const up = await startMatchUpload(file, live.settings, false, true);
    live.id = up.upload_id;
    const chunk = up.chunk_size || 16 * MB;
    let offset = 0, failures = 0;
    const t0 = Date.now();
    while (offset < file.size) {
      const sec = (Date.now() - t0) / 1000, rate = offset / Math.max(sec, 1);
      const left = rate > 0 && offset > 8 * MB ? ` · 남은 시간 약 ${Math.max(1, Math.round((file.size - offset) / rate / 60))}분` : "";
      setProgress(`원본 올리는 중… ${Math.round((offset / file.size) * 100)}% (${Math.round(offset / MB)}/${Math.round(file.size / MB)}MB)${left}`,
        0.01 + (offset / file.size) * 0.04);
      const end = Math.min(file.size, offset + chunk);
      let status = 0;
      try {
        const r = await fetch(up.session, { method: "PUT", headers: { "Content-Range": `bytes ${offset}-${end - 1}/${file.size}` },
          body: file.slice(offset, end) });
        status = r.status;
      } catch {}
      if (status === 308 || status === 200 || status === 201) { offset = end; failures = 0; continue; }
      // 끊김: 다른 앱에 다녀오면 / 잠시 뒤, 저장소가 받은 위치부터 이어서
      if (document.hidden) await untilVisible();
      else if (++failures > 8) throw new Error("업로드가 계속 끊겨요. 인터넷 연결을 확인하고 다시 올려 주세요.");
      else await new Promise((r) => setTimeout(r, Math.min(15000, 1500 * failures)));
      const { res, body } = await api(`api/uploads/${up.upload_id}/received`);
      if (res.ok) offset = body.received;
      else if (res.status === 410 || res.status === 404) throw new Error(body.error || "업로드가 만료됐어요. 처음부터 다시 올려 주세요.");
    }
    await finishMatchUpload(up.upload_id, file.size, live.settings);
  } catch (e) {
    if (e instanceof NeedCode) throw e;
    live.el.remove();
    showError(e.message || "업로드하지 못했어요.", "올리지 못했어요");
  }
}

// ---------- 올리는 동안: 화면 꺼짐 막기 · 나갔다 오면 이어서 ----------
let wakeLock = null, wantAwake = false;
async function keepAwake(on) {
  wantAwake = on;
  try {
    if (on && !wakeLock && navigator.wakeLock && !document.hidden) {
      wakeLock = await navigator.wakeLock.request("screen");
      wakeLock.addEventListener("release", () => { wakeLock = null; });
    } else if (!on && wakeLock) { await wakeLock.release(); wakeLock = null; }
  } catch {}
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && wantAwake) keepAwake(true); });
window.addEventListener("beforeunload", (e) => { if (wantAwake) { e.preventDefault(); e.returnValue = ""; } });
const untilVisible = () => new Promise((r) => {
  if (!document.hidden) return r();
  const f = () => { if (!document.hidden) { document.removeEventListener("visibilitychange", f); setTimeout(r, 800); } };
  document.addEventListener("visibilitychange", f);
});

// 올리는 중·분석 중에도 팀 이름·코트를 적고 고칠 수 있는 카드(바꾸면 서버에 바로 저장)
let liveTimer = null;
function matchLiveCard(settings, id) {
  const live = { settings, id };
  const push = () => {
    const t = matchTeams();
    localStorage.setItem(MATCH_TEAMS_KEY, JSON.stringify({ ...t, us: settings.us === "우리팀" ? "" : settings.us,
      them: settings.them === "상대팀" ? "" : settings.them, our_side: settings.our_side }));
    if (live.id) rememberMatch(live.id, { us: settings.us, them: settings.them, set_no: settings.set_no });
    clearTimeout(liveTimer);
    if (!live.id) return;
    liveTimer = setTimeout(() => api(`api/jobs/${live.id}/match`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ settings }) }).catch(() => {}), 700);
  };
  const name = (k, label, ph) => el("label", { class: "field" }, label,
    el("input", { type: "text", maxlength: 20, placeholder: ph, value: settings[k] === (k === "us" ? "우리팀" : "상대팀") ? "" : settings[k] || "",
      oninput: (e) => { settings[k] = e.target.value.trim() || (k === "us" ? "우리팀" : "상대팀"); push(); } }));
  const chips = (key, opts) => {
    const box = el("div", { class: "chips" });
    const paint = () => box.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", String(settings[key]) === b.dataset.v));
    box.append(...opts.map(([v, label]) => el("button", { class: "chip", type: "button", "data-v": String(v),
      onclick: () => { settings[key] = key === "set_no" && settings.set_no === v ? null : v; paint(); push(); } }, label)));
    paint();
    return box;
  };
  live.el = el("section", { class: "card", id: "m-live" },
    el("h2", {}, "팀 정보"),
    el("p", { class: "muted small" }, "지금 적어도 되고, 결과가 나온 뒤에 고쳐도 돼요. 분석이 끝나기 전에 적으면 모음 영상 점수판에 바로 들어가요."),
    el("div", { class: "team-row" }, name("us", "우리 팀", "예: 새싹"), el("span", { class: "vs" }, "vs"), name("them", "상대 팀", "예: 번개")),
    el("p", { class: "pick-title" }, "몇 세트인가요?"),
    chips("set_no", [[1, "1세트 (21점)"], [2, "2세트 (21점)"], [3, "3세트 (15점)"]]),
    el("p", { class: "pick-title" }, "영상에서 우리 팀 코트"),
    chips("our_side", [["near", "카메라 가까운 쪽"], ["far", "카메라 먼 쪽"]]));
  return live;
}

// ---------- 경기 분석 결과 ----------
const fmtClock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

// 점수 흐름: 랠리마다 두 팀 점수(계단선). 한 축, 직접 이름표
function scoreFlow(score, names) {
  const rows = score.filter((s) => !s.after_end && s.winner);
  if (rows.length < 2) return null;
  const W = 640, H = 220, L = 30, R = 64, T = 12, B = 26;
  const top = Math.max(21, ...rows.map((s) => Math.max(...s.after)));
  const x = (i) => L + (i / rows.length) * (W - L - R);
  const y = (v) => T + (1 - v / top) * (H - T - B);
  const path = (k) => {
    let d = `M${x(0)},${y(0)}`;
    rows.forEach((s, i) => { d += `H${x(i + 1)}V${y(s.after[k])}`; });
    return d;
  };
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("class", "flow");
  svg.setAttribute("role", "img");
  const last = rows[rows.length - 1].after;
  svg.setAttribute("aria-label", `점수 흐름: ${names.us} ${last[0]}, ${names.them} ${last[1]}`);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined) n.textContent = text;
    svg.append(n); return n;
  };
  for (const v of [0, 5, 10, 15, 20].filter((v) => v <= top)) {
    add("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" });
    add("text", { x: L - 6, y: y(v) + 4, class: "tick", "text-anchor": "end" }, v);
  }
  add("text", { x: (L + W - R) / 2, y: H - 6, class: "tick", "text-anchor": "middle" }, `랠리 (${rows.length}개)`);
  const cls = { 0: "us", 1: "them" };
  const ends = [y(last[0]), y(last[1])];
  if (Math.abs(ends[0] - ends[1]) < 14) { const m = (ends[0] + ends[1]) / 2, up = last[0] >= last[1] ? 0 : 1; ends[up] = m - 7; ends[1 - up] = m + 7; }
  for (const k of [1, 0]) {
    add("path", { d: path(k), class: `line ${cls[k]}` });
    add("text", { x: W - R + 6, y: ends[k] + 4, class: `end ${cls[k]}` }, `${[names.us, names.them][k].slice(0, 5)} ${last[k]}`);
  }
  // 가리키면 그 랠리 점수
  const tip = add("text", { x: L + 4, y: T + 10, class: "tip" }, "");
  rows.forEach((s, i) => {
    const hit = add("rect", { x: x(i), y: T, width: Math.max(1, x(i + 1) - x(i)), height: H - T - B, class: "hit" });
    const msg = `랠리 ${i + 1}: ${s.winner === "us" ? names.us : names.them} 득점 → ${s.after[0]}:${s.after[1]}`;
    add.call(null, "title", {}, msg);
    hit.append(svg.lastChild);
    hit.addEventListener("pointerenter", () => { tip.textContent = msg; });
  });
  svg.addEventListener("pointerleave", () => { tip.textContent = ""; });
  return svg;
}

function renderMatch(id, body) {
  const m = body.match;
  // 결과에는 영상이 있는데 서버에 파일이 없으면(지워짐) 없는 것으로 보고 다시 만들기를 권한다
  if (body.highlight_missing) { m.highlight = null; m.highlight_error = m.highlight_error || "서버에서 영상 파일을 찾지 못했어요."; }
  if (body.highlight_lost) m.highlight_error = "모음 영상을 만들던 중 서버가 다시 시작돼 영상이 만들어지지 않았어요. 점수 결과는 그대로 남아 있어요.";
  const settings = { ...m.settings };
  const off = settings.trim?.start || 0;        // 구간만 올렸으면 원본 영상 기준 시각으로 보여 준다
  const clock = (t) => fmtClock(off + t);
  let overrides = { ...(m.overrides || {}) };
  const saved = { settings: JSON.stringify(m.settings), overrides: JSON.stringify(m.overrides || {}) };
  const rallies = m.rallies || [];
  const names = () => ({ us: settings.us || "우리팀", them: settings.them || "상대팀" });

  const head = el("section", { class: "card match-head" });
  const videoCard = el("section", { class: "card" });
  const statsCard = el("section", { class: "card" });
  const listCard = el("section", { class: "card rally-card" });
  const receiveCard = el("section", { class: "card receive-card" });
  const editCard = el("section", { class: "card" });
  const saveBar = el("div", { class: "save-bar", hidden: true });
  // 고친 랠리·점수는 경기 분석 정확도를 재는 정답으로도 모은다. 영상 보관은 사용자가 고를 때만
  const keepMatch = el("input", { type: "checkbox" });
  app.replaceChildren(head, saveBar, videoCard, statsCard, receiveCard, listCard, editCard,
    el("p", { class: "center" }, el("a", { href: "#/match", class: "btn ghost" }, "← 경기 분석 처음으로")));

  // 명단·리시브 기록은 고를 때마다 저장되니 '고친 내용'에서 뺀다
  const noNotes = (o) => { const { roster, receives, ...rest } = o || {}; return JSON.stringify(rest); };
  const dirty = () => noNotes(settings) !== noNotes(JSON.parse(saved.settings || "{}")) || JSON.stringify(overrides) !== saved.overrides;
  const cur = { byId: {}, names: {} }, tags = {};
  const setWinner = (rid, v) => {
    const key = String(rid), s = cur.byId[rid], ov = overrides[key];
    const same = ov === v || (v !== "skip" && !ov && s?.auto === v);
    if (player.queue && same) { checked.add(rid); paintPlayer(); return; }   // 확인 중: 이미 골라진 걸 누르면 '맞아요'
    if (same) delete overrides[key]; else overrides[key] = v;
    paint();
    if (player.open && player.rid === rid) paintPlayer();
  };
  // 모음 영상 속 각 랠리 위치(서버가 적어 둔 구간, 옛 결과는 같은 규칙으로 계산)
  const parts = m.highlight?.parts || (() => {
    const keep = new Set((m.score || []).filter((s) => !s.after_end).map((s) => s.id));
    const out = [];
    let at = 0;
    for (const r of rallies) {
      if (!keep.has(r.id)) continue;
      const a = Math.max(0, r.start - 2.5), b = Math.min(m.duration || 1e9, r.end + 1.5);
      const last = out[out.length - 1];
      if (last && a <= last.b) { at += Math.max(0, b - last.b); last.b = Math.max(last.b, b); last.ids.push(r.id); }
      else { out.push({ a, b, ids: [r.id], at }); at += b - a; }
    }
    return out;
  })();
  const byRally = Object.fromEntries(rallies.map((r) => [r.id, r]));
  // 랠리 → 모음 영상 속 구간(시간으로 찾는다: 나눈 랠리도 다시 만들기 전 영상에서 볼 수 있게)
  const clipOf = (rid) => {
    const r = byRally[rid];
    if (!m.highlight || !r) return null;
    // 이 랠리가 실제로 들어 있는 구간만(옆 랠리 구간에 끝만 살짝 걸친 건 아님: 엉뚱한 장면이 나옴)
    const len = Math.max(0.1, r.end - r.start);
    const p = parts.find((q) => q.a <= r.start + 0.01 && r.start <= q.b)
      || parts.find((q) => Math.min(q.b, r.end) - Math.max(q.a, r.start) >= 0.6 * len);
    if (!p) return null;
    return { t0: p.at + Math.max(0, Math.max(r.start - 2.5, p.a) - p.a), t1: p.at + Math.min(p.b, r.end + 1.5) - p.a };
  };
  const origAt = (vt) => {
    const p = parts.find((q) => vt >= q.at - 0.05 && vt <= q.at + (q.b - q.a) + 0.05);
    return p ? p.a + (vt - p.at) : null;
  };
  const editRallies = async (op, rid, at = null) => {
    const { res, body: b } = await api(`api/jobs/${id}/rallies`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op, rally: rid, at, settings, overrides, keep_video: keepMatch.checked }) });
    if (!res.ok) return alert(b.error || "고치지 못했어요.");
    player.close();
    app.replaceChildren(fromTemplate("tpl-progress"));
    showJob(id).catch(handleError);
  };
  // 랠리 영상 보기 창: 그 랠리만 재생하고, 보면서 바로 득점 팀을 고른다
  // 모음 영상 주소: 다시 만들 때마다 v가 바뀌어 폰이 옛 영상 조각을 섞어 쓰지 않는다
  // 영상은 서버에서 직접 받는 주소(body.highlight_url)로: 앱 주소(Firebase)를 거치면 구간 응답이 막혀 안 나왔다
  const hlPath = m.highlight ? `api/jobs/${id}/media/${m.highlight.file || "highlight.mp4"}` : null;
  const hlSrc = m.highlight ? (body.highlight_url || `${hlPath}?v=${m.highlight.v || Date.now()}`) : null;
  const pv = el("video", { src: hlSrc, controls: true, playsinline: true, preload: "none" });
  const pErr = el("p", { class: "note-warn small", hidden: true }, "영상을 불러오지 못했어요. ",
    el("button", { type: "button", class: "btn ghost small", onclick: () => {
      pErr.hidden = true;
      pv.src = hlSrc.replace(/v=[^&]*/, `v=${Date.now()}`);
      if (player.rid != null) playRally(player.rid);
    } }, "↻ 다시 불러오기"));
  const pDiag = el("p", { class: "muted small diag" });
  pv.addEventListener("error", async () => {
    if (pv.dataset.mode === "source") {           // 원본을 못 받으면 모음 영상 끝부분으로 확인
      srcUrl = null; pv.dataset.mode = "";
      if (player.rid != null) playRally(player.rid, player.loopFrom != null);
      return;
    }
    if (body.highlight_url && !pv.dataset.fallback) {      // 직접 주소가 안 되면 한 번은 앱 주소로
      pv.dataset.fallback = "1";
      pv.src = `${hlPath}?v=${Date.now()}`;
      if (player.rid != null) playRally(player.rid);
      return;
    }
    pErr.hidden = false;
    // 원인 찾기용: 재생 오류 종류, 서버 파일 상태, 구간 요청이 서버까지 가는지, 실제 응답
    const kinds = { 1: "중단됨", 2: "네트워크", 3: "디코딩 실패(파일 손상)", 4: "열 수 없음(주소·형식)" };
    const info = [`오류 ${pv.error?.code || "?"}: ${kinds[pv.error?.code] || "알 수 없음"}`];
    const base = hlPath;
    info.push(pv.currentSrc.startsWith("http") && !pv.currentSrc.startsWith(location.origin) ? "직접 주소" : "앱 주소");
    try {
      const c = await (await fetch(`${base}/check`, { headers: { Range: "bytes=0-0" }, cache: "no-store" })).json();
      if (!c.where) info.push("서버 파일: 없음");
      else {
        info.push(`서버 파일: ${(c.size / 1048576).toFixed(1)}MB, ${c.duration ?? "?"}초, 앞 ${c.first_ok ? "정상" : "손상"} · 끝 ${c.last_ok === false ? "손상" : c.last_ok ? "정상" : "?"}`);
        info.push(`구간 요청 전달: ${c.range_seen ? "됨" : "안 됨"}`);
      }
      if (!c.where) pErr.firstChild.textContent = body.can_rerender
        ? "서버에서 영상 파일을 찾지 못했어요. 창을 닫고 '영상 다시 만들기'를 눌러 주세요. "
        : "서버가 다시 시작되면서 영상 파일을 찾지 못했어요(업데이트 중일 수 있어요). 화면을 새로고침해 주세요. ";
    } catch (e) { info.push(`서버 점검 실패: ${e.message}`); }
    try {
      const ctl = new AbortController();
      const r = await fetch(pv.currentSrc || hlSrc, { headers: { Range: "bytes=0-1023" }, cache: "no-store", signal: ctl.signal });
      info.push(`응답 ${r.status} · ${r.headers.get("content-type") || "-"} · ${r.headers.get("content-range") || `길이 ${r.headers.get("content-length") || "?"}`}`);
      ctl.abort();
    } catch (e) { if (e.name !== "AbortError") info.push(`요청 실패: ${e.message}`); }
    pDiag.textContent = info.join(" | ");
  });
  // 확인 모드에서는 원본 영상으로 랠리 끝 ~ 다음 랠리 서브 전까지 보여 준다(심판 신호·판정 번복까지)
  let srcUrl = m.highlight ? body.source_url || null : null;
  const useSrc = (on) => {
    const want = on && srcUrl ? "source" : "";
    if ((pv.dataset.mode || "") === want) return false;
    pv.dataset.mode = want;
    pv.src = want ? srcUrl : (pv.dataset.fallback ? `${hlPath}?v=${Date.now()}` : hlSrc);
    return true;
  };
  const afterWindow = (rid) => {                 // 원본 시각: 랠리 끝 5.5초 전 ~ 다음 랠리 시작 직후(최대 30초)
    const i = rallies.findIndex((r) => r.id === rid), r = rallies[i], nx = rallies[i + 1];
    const a = Math.max(r.start, r.end - 5.5);
    let b = nx ? nx.start + 2.5 : r.end + 15;        // 다음 서브를 누가 넣는지까지(서브 팀 = 앞 랠리 득점 팀)
    b = Math.min(b, r.end + 30, m.duration || 1e9);
    return { a, b: Math.max(b, r.end + 3) };
  };
  const pInfo = el("div", { class: "pinfo" });
  const player = el("dialog", { class: "rally-player" },
    el("form", { method: "dialog" }, el("button", { class: "close", "aria-label": "닫기" }, "✕")), pv, pErr, pDiag, pInfo);
  player.addEventListener("close", () => pv.pause());
  pv.addEventListener("timeupdate", () => {
    if (!player.stopAt || pv.currentTime < player.stopAt) return;
    if (player.loopFrom != null) { pv.currentTime = player.loopFrom; return; }    // 확인 모드: 랠리 끝 몇 초를 반복
    pv.pause(); player.stopAt = null;
  });
  // 모음 영상에 없는 랠리(랠리 아님으로 뺀 것 등)는 원본 영상에서 보여 준다
  const canPlay = (rid) => !!(clipOf(rid) || srcUrl);
  const photoOf = (rid) => {
    const r = byRally[rid], tag = tags[rid] || "랠리";
    openViewer(`api/jobs/${id}/images/rally_${rid}.jpg`, `${tag} · 원본 ${clock(r.start)} · 원본 영상이 서버에 남아 있지 않아 사진만 보여 드려요. ${dirty() ? "위의 '저장하고 영상 다시 만들기'를 누르면" : "'랠리 아님'을 풀고 저장하면"} 모음 영상에 들어가요.`);
  };
  const order = () => player.queue || rallies.map((r) => r.id).filter(canPlay);
  // 붙은 랠리 나누기: 랠리 가운데에서 들린 서브 호루라기를 나눌 곳으로 먼저 보여 주고, 없으면 멈춘 곳에서 나눈다
  const splitHints = (rid) => {
    const r = byRally[rid];
    return (m.whistles || []).filter((w) => w.kind === "serve" && w.t > r.start + 3 && w.t < r.end - 2).map((w) => w.t);
  };
  const splitHere = (rid) => {
    const at = pv.dataset.mode === "source" ? pv.currentTime : origAt(pv.currentTime), r = byRally[rid];
    if (at === null || at < r.start + 1 || at > r.end - 1) {
      return alert("'▶ 랠리 처음부터'로 보다가 뒤 랠리의 서브를 넣는 순간에 영상을 멈추고 눌러 주세요(랠리 처음·끝 1초 안은 안 돼요).");
    }
    if (confirm(`원본 ${clock(at)}에서 나눌까요? 이 장면부터 새 랠리가 돼요.`)) editRallies("split", rid, Math.round(at * 100) / 100);
  };
  const splitBox = (rid, review) => {
    const hints = splitHints(rid), first = rallies[0]?.id === rid;
    const body = [
      el("p", { class: "muted small" }, hints.length
        ? "가운데에서 서브 호루라기가 들렸어요. 그 서브부터 새 랠리로 나누면 돼요."
        : "뒤 랠리의 서브를 넣는 순간에서 영상을 멈추고 '멈춘 곳에서 나누기'를 눌러 주세요."),
      el("div", { class: "pnav" },
        ...hints.map((t) => el("button", { type: "button", class: "btn small", onclick: () => {
          if (confirm(`원본 ${clock(t)} 서브 호루라기에서 나눌까요? 이 서브부터 새 랠리가 돼요.`)) editRallies("split", rid, Math.round(t * 100) / 100);
        } }, `✂️ ${clock(t)}에서 나누기`)),
        el("button", { type: "button", class: "btn ghost small", onclick: () => splitHere(rid) }, "✂️ 멈춘 곳에서 나누기"),
        first ? null : el("button", { type: "button", class: "btn ghost small", onclick: () => {
          if (confirm("이 랠리를 앞 랠리와 하나로 합칠까요?")) editRallies("merge", rid);
        } }, "⤒ 앞 랠리와 합치기")),
      el("p", { class: "muted small" }, "나누면 점수를 다시 세요. 확인은 다시 '헷갈리는 랠리 확인하기'로 이어서 하면 돼요.")];
    return el("details", { class: "split-box", open: !review && hints.length > 0 ? true : null },
      el("summary", {}, hints.length ? `✂️ 랠리 두 개가 붙어 있어요? (가운데 서브 호루라기 ${hints.length}번)` : "✂️ 랠리 두 개가 붙어 있어요? / 하나가 둘로 잘렸어요?"), ...body);
  };
  // 확인이 필요한 랠리: 실제 점수에 맞추려고 바꾼 것, 서브 쪽 판정이 애매한 것, 주심 신호와 다른 것, 노게임 같은 것
  const checked = new Set();
  const fitChanged = (rid) => { const c = settings.fit?.changed || {}; return c[rid] != null && overrides[String(rid)] === c[rid]; };
  const doubtful = () => rallies.filter((r) => canPlay(r.id) && !checked.has(r.id) && (fitChanged(r.id)
    || (!overrides[String(r.id)] && !cur.byId[r.id]?.after_end && (r.sure === false || r.no_whistle || r.board_disagree || (r.ref && !r.ref.agree) || r.no_game != null || splitHints(r.id).length))))
    .map((r) => r.id);
  const startReview = () => {
    const q = doubtful();
    if (!q.length) return alert("확인할 랠리가 없어요.");
    player.queue = q;
    playRally(q[0], true);
  };
  player.addEventListener("close", () => { player.queue = null; player.loopFrom = null; paint(); });
  const paintPlayer = () => {
    const rid = player.rid, s = cur.byId[rid], n = cur.names, ov = overrides[String(rid)], skip = ov === "skip";
    const ids = order(), i = ids.indexOf(rid), review = !!player.queue;
    const fitV = fitChanged(rid) ? settings.fit.changed[rid] : null;
    pInfo.replaceChildren(...[
      review ? el("p", { class: "review-head" }, el("b", {}, `🔎 확인 ${i + 1} / ${ids.length}`),
        player.loopFrom != null ? (pv.dataset.mode === "source" ? " · 랠리 끝 ~ 다음 서브 전까지(심판 신호 포함) 반복해요" : " · 랠리 끝 몇 초를 반복해서 보여 줘요") : " · 랠리 전체") : null,
      review && pv.dataset.mode === "source" ? el("p", { class: "muted small" },
        "공이 화면 밖으로 나가 안 보이면: ① 모여서 하이파이브하는 팀 ② 주심이 팔을 뻗는 쪽 ③ 마지막에 나오는 다음 서브를 넣는 팀이 득점 팀이에요.") : null,
      review && splitHints(rid).length ? el("p", { class: "note-warn small" },
        "랠리 가운데에서 서브 호루라기가 들렸어요. 랠리 두 개가 붙어 있으면 아래 ✂️ 나누기 버튼을 눌러 주세요.") : null,
      review && fitV ? el("p", { class: "note-warn small" }, fitV === "skip"
        ? "실제 점수에 맞추려고 '랠리 아님'으로 뺐어요. 진짜 랠리였나요?"
        : `실제 점수에 맞추려고 ${fitV === "us" ? n.us : n.them} 득점으로 바꿨어요. 맞나요?`) : null,
      !clipOf(rid) ? el("p", { class: "muted small" }, "모음 영상에 없는 장면이라 원본 영상에서 보여 드려요. 진짜 랠리면 득점 팀을 눌러 주세요.") : null,
      el("p", {}, el("b", {}, tags[rid] || "랠리"), ` · 원본 ${clock(byRally[rid].start)}`,
        skip || !s ? "" : ` · 서브 ${s.server === "us" ? n.us : n.them}${s.winner ? ` → ${s.after[0]}:${s.after[1]}` : ""}`),
      el("div", { class: "seg" },
        el("button", { type: "button", class: !skip && s?.winner === "us" ? "on us" : "", onclick: () => setWinner(rid, "us") }, `${n.us.slice(0, 6)} 득점`),
        el("button", { type: "button", class: !skip && s?.winner === "them" ? "on them" : "", onclick: () => setWinner(rid, "them") }, `${n.them.slice(0, 6)} 득점`),
        el("button", { type: "button", class: skip ? "on" : "", onclick: () => setWinner(rid, "skip") }, "랠리 아님")),
      splitBox(rid, review),
      review ? el("div", { class: "pnav" },
        el("button", { type: "button", class: "btn small", onclick: () => {
          checked.add(rid);
          if (i < ids.length - 1) playRally(ids[i + 1], true); else { player.close(); alert("다 확인했어요. 고친 게 있으면 '저장'을 눌러 주세요."); }
        } }, i < ids.length - 1 ? "✓ 맞아요 · 다음" : "✓ 맞아요 · 끝"),
        el("button", { type: "button", class: "btn ghost small", onclick: () => playRally(rid, player.loopFrom == null) },
          player.loopFrom != null ? "▶ 랠리 처음부터" : "🔁 끝부분만")) : null,
      el("div", { class: "pnav" },
        el("button", { type: "button", class: "btn ghost small", disabled: i <= 0, onclick: () => playRally(ids[i - 1], review) }, "◀ 이전"),
        review ? null : el("button", { type: "button", class: "btn ghost small", onclick: () => playRally(rid) }, "↺ 다시"),
        el("button", { type: "button", class: "btn ghost small", disabled: i < 0 || i >= ids.length - 1, onclick: () => playRally(ids[i + 1], review) }, "다음 ▶"))].filter(Boolean));
  };
  const playRally = (rid, tail = false) => {
    const c = clipOf(rid), r = byRally[rid];
    if (!c && !srcUrl) { if (player.open) player.close(); return photoOf(rid); }
    player.rid = rid;
    // 확인 모드: 득점은 랠리 끝에 정해지니 끝부분만 반복. 원본이 있으면 다음 서브 전까지(심판 신호·번복 확인)
    const changed = useSrc(tail || !c);
    let t0 = c ? c.t0 : Math.max(0, r.start - 2.5), t1 = c ? c.t1 : r.end + 2;
    if (tail && pv.dataset.mode === "source") ({ a: t0, b: t1 } = afterWindow(rid));
    else if (tail) t0 = Math.max(c.t0, c.t1 - 5.5);
    player.loopFrom = tail ? t0 : null;
    paintPlayer();
    if (!player.open) player.showModal();
    const go = () => { pv.currentTime = t0; player.stopAt = t1; pv.play().catch(() => {}); };
    if (pv.readyState >= 1 && !changed) go(); else { pv.preload = "auto"; pv.addEventListener("loadedmetadata", go, { once: true }); pv.load(); }
  };
  app.append(player);

  // 영상 카드는 처음 한 번만 그린다(다시 그리면 재생이 끊김)
  const hl = m.highlight;
  const src = hlSrc || `api/jobs/${id}/media/highlight.mp4`;
  videoCard.append(el("h2", {}, "🎬 랠리 모음 영상"));
  if (m.highlight_pending) {
    // 점수·랠리는 먼저 보여 주고, 모음 영상은 다 만들어지면 이 자리에 나온다
    const note = el("p", { class: "muted" }, "모음 영상을 만들고 있어요… 점수와 랠리는 아래에서 먼저 확인할 수 있어요.");
    const bar = el("div", { class: "bar" }, el("div", { class: "bar-fill", style: "width:5%" }));
    videoCard.append(note, bar);
    const poll = async () => {
      let r;
      try { r = await api(`api/jobs/${id}`); } catch (e) { if (e instanceof NeedCode) throw e; }
      if (!document.body.contains(videoCard)) return;
      const b = r?.body;
      if (b && b.state === "done" && b.match && !b.match.highlight_pending) {
        if (!dirty()) return renderMatch(id, b);
        note.textContent = "모음 영상이 다 만들어졌어요. 고친 점수를 저장하면 영상과 함께 다시 보여 드려요.";
        bar.remove();
        return;
      }
      if (b && b.state === "error") { note.textContent = b.error || "모음 영상을 만들지 못했어요."; bar.remove(); return; }
      if (b) bar.firstChild.style.width = `${Math.round(Math.min(99, Math.max(5, (b.progress || 0) * 100)))}%`;
      pollTimer = setTimeout(() => poll().catch(handleError), 3000);
    };
    pollTimer = setTimeout(() => poll().catch(handleError), 2000);
  } else if (hl) {
    videoCard.append(
      el("div", { class: "player" }, el("video", { src, controls: true, playsinline: true, preload: "metadata",
        onerror: (e) => { if (body.highlight_url && !e.target.dataset.fallback) { e.target.dataset.fallback = "1"; e.target.src = `${hlPath}?v=${Date.now()}`; } } })),
      el("p", { class: "muted small" }, `랠리 사이 쉬는 시간을 빼고 이어 붙였어요 · ${fmtClock(hl.duration || 0)} · 화면 위쪽에 점수판이 나와요.`),
      el("button", { class: "btn", type: "button", onclick: (e) => downloadVideo(src, matchFileName(settings), e.target, body.highlight_url && hlPath) }, "⬇️ 영상 저장하기"));
  } else {
    videoCard.append(el("p", { class: "error" }, m.highlight_error ? `모음 영상을 볼 수 없어요. ${m.highlight_error}` : "모음 영상이 아직 없어요."));
    if (body.can_rerender) {
      videoCard.append(el("button", { class: "btn", type: "button", onclick: (e) => saveMatch(id, settings, overrides, e.target) }, "🎬 영상 다시 만들기"));
    } else if (body.highlight_missing) {
      videoCard.append(el("p", { class: "muted small" }, "원본 영상도 서버에 남아 있지 않아 다시 만들 수 없어요. 점수 기록은 그대로 볼 수 있어요. 영상이 필요하면 경기 영상을 다시 올려 주세요."));
    }
  }
  if (m.highlight_stale) videoCard.append(el("p", { class: "muted small" }, "⚠️ 점수를 고친 내용이 영상에는 아직 반영되지 않았어요."));

  // 실제 점수 알려 주기: 세트별 최종 점수를 적으면 가장 의심스러운 랠리부터 고쳐 그 점수에 맞춘다(서버가 계산)
  let fitMsg = null;
  const fitBox = (sets, n) => {
    const finals = settings.fit?.finals || [];
    const rows = sets.map((x, i) => {
      const f = finals[i] || [];
      const inp = (j) => el("input", { type: "number", min: 0, max: 60, inputmode: "numeric", class: "score-in",
        value: f[j] ?? "", "aria-label": `${x.no}세트 ${j ? n.them : n.us} 점수` });
      return { x, a: inp(0), b: inp(1) };
    });
    const go = async (e) => {
      const want = rows.map(({ a, b }) => (a.value === "" || b.value === "" ? null : [Number(a.value), Number(b.value)]));
      if (!want.some(Boolean)) return alert("한 세트라도 점수를 적어 주세요.");
      if (want.some((w) => w && (w.some((v) => !Number.isInteger(v) || v < 0 || v > 60)))) return alert("점수는 0~60 사이 숫자로 적어 주세요.");
      // 지난번에 자동으로 바꾼 것은 되돌리고 다시 맞춘다(사용자가 직접 고친 것은 그대로)
      const base = { ...overrides };
      for (const [k, v] of Object.entries(settings.fit?.changed || {})) if (base[k] === v) delete base[k];
      e.target.disabled = true;
      try {
        const { res, body: b } = await api(`api/jobs/${id}/fit`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ finals: want, settings: { ...settings, fit: null }, overrides: base }) });
        if (!res.ok) return alert(b.error || b.detail || "점수를 맞추지 못했어요.");
        overrides = b.overrides;
        if (b.swap_sets === false && settings.swap_sets == null) settings.swap_sets = false;   // 코트를 안 바꾼 대회로 판단
        settings.fit = { finals: want, changed: b.changed };
        const nc = Object.keys(b.changed).length;
        fitMsg = b.matched
          ? (nc ? `✅ 랠리 ${nc}개를 고쳐 실제 점수에 맞췄어요. 아래 '헷갈리는 랠리 확인하기'로 고친 랠리를 영상으로 확인하고 저장해 주세요.` : "✅ 이미 실제 점수와 같아요.")
          : `⚠️ 다 맞추지는 못했어요(${b.error}점 차이). 세트가 잘못 나뉘었을 수 있어요. 세트 수·'여기부터 새 세트'를 확인해 주세요.`;
        paint();
      } finally { e.target.disabled = false; }
    };
    return el("details", { class: "fit-box", open: !!settings.fit || null },
      el("summary", {}, "📝 실제 점수 알려 주기 (자동으로 맞춰요)"),
      el("p", { class: "muted small" }, "점수판에서 본 세트별 최종 점수를 적으면, 가장 헷갈리는 랠리부터 고쳐 그 점수에 맞춰요. 모르는 세트는 비워 두세요."),
      ...rows.map(({ x, a, b }) => el("div", { class: "fit-row" }, el("span", {}, `${x.no}세트`),
        el("span", { class: "small" }, n.us.slice(0, 6)), a, el("span", {}, ":"), b, el("span", { class: "small" }, n.them.slice(0, 6)))),
      el("button", { class: "btn small", type: "button", onclick: go }, "이 점수에 맞추기"),
      fitMsg ? el("p", { class: fitMsg.startsWith("⚠️") ? "note-warn small" : "small" }, fitMsg) : null);
  };
  // 득점 순서 알려 주기: 세트마다 누가 득점했는지 순서대로 누르면, 앱이 찾은 랠리에 맞춰 랠리 아님·세트 나누기까지 정한다
  let pointsMsg = null;
  let pDraft = (settings.points || []).map((x) => [...x]);
  const pointsBox = (n) => {
    if (!pDraft.length) pDraft = [[]];
    const last = () => pDraft[pDraft.length - 1];
    const tally = (seq) => [seq.filter((p) => p === "us").length, seq.filter((p) => p === "them").length];
    const add = (p) => { last().push(p); repaint(); };
    const box = el("details", { class: "fit-box points-box", open: !!settings.points || pDraft.some((x) => x.length) || null });
    const repaint = () => box.replaceChildren(...body());
    const go = async (e) => {
      const pts = pDraft.filter((x) => x.length);
      if (!pts.length) return alert("득점을 하나 이상 눌러 주세요.");
      e.target.disabled = true;
      try {
        const { res, body: b } = await api(`api/jobs/${id}/points`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ points: pts, settings: { ...settings, fit: null, points: null, missed: null } }) });
        if (!res.ok) return alert(b.error || b.detail || "득점 순서를 맞추지 못했어요.");
        overrides = b.overrides;
        settings.points = pts;
        settings.set_starts = b.set_starts;
        settings.missed = b.missed && (Object.keys(b.missed.before || {}).length || Object.keys(b.missed.after || {}).length) ? b.missed : null;
        settings.sets_total = pts.length;
        settings.fit = null;
        const total = pts.reduce((a, x) => a + x.length, 0);
        pointsMsg = `✅ 득점 ${total}개를 랠리에 맞췄어요. 랠리가 아닌 장면 ${b.skipped}개는 뺐어요.`
          + (b.missing ? ` 앱이 영상에서 못 찾은 득점 ${b.missing}개는 그 자리에 점수만 넣었어요.` : "")
          + " 아래 '저장하기'를 눌러 주세요.";
        paint();
      } finally { e.target.disabled = false; }
    };
    const body = () => [
      el("summary", {}, "📋 득점 순서 알려 주기 (가장 정확해요)"),
      el("p", { class: "muted small" }, "기록지처럼 세트마다 득점한 팀을 순서대로 눌러 주세요. 앱이 찾은 랠리에 맞춰 랠리마다 점수를 정하고, 작전 타임·공 이동처럼 랠리가 아닌 장면은 빼요."),
      ...pDraft.map((seq, i) => {
        const [a, b] = tally(seq);
        return el("div", { class: "fit-row" }, el("span", {}, `${i + 1}세트`),
          el("b", {}, `${a} : ${b}`),
          el("span", { class: "point-seq" }, ...seq.map((p) => el("i", { class: `pt ${p}` }, p === "us" ? "우" : "상"))));
      }),
      el("div", { class: "fit-row" },
        el("button", { class: "btn small", type: "button", onclick: () => add("us") }, `+ ${n.us.slice(0, 6)}`),
        el("button", { class: "btn small ghost", type: "button", onclick: () => add("them") }, `+ ${n.them.slice(0, 6)}`),
        el("button", { class: "btn small ghost", type: "button", disabled: !last().length || null, onclick: () => { last().pop(); repaint(); } }, "↩ 하나 지우기"),
        el("button", { class: "btn small ghost", type: "button", disabled: !last().length || pDraft.length >= 5 || null,
          onclick: () => { pDraft.push([]); repaint(); } }, "다음 세트 ▶")),
      el("div", { class: "fit-row" },
        el("button", { class: "btn small", type: "button", onclick: go }, "이 순서로 맞추기"),
        el("button", { class: "btn small ghost", type: "button", onclick: () => {
          if (pDraft.some((x) => x.length) && !confirm("적은 득점 순서를 모두 지울까요?")) return;
          pDraft = [[]]; pointsMsg = null; repaint(); } }, "처음부터")),
      pointsMsg ? el("p", { class: pointsMsg.includes("⚠️") ? "note-warn small" : "small" }, pointsMsg) : null,
    ].filter(Boolean);
    repaint();
    return box;
  };
  // 세트마다 한 장면 물어 서브 쪽 정하기: 앱이 선수 배치로 랠리를 두 무리(우리 서브/상대 서브)로 나눠 두었다
  let layoutOpen = null;
  const layoutBox = () => {
    const groups = m.layout || [];
    if (!groups.length) return null;
    const ans = () => settings.layout_answers || {};
    const box = el("details", { class: "fit-box layout-box", open: (layoutOpen ?? Object.keys(ans()).length < groups.length) || null,
      ontoggle: (e) => { layoutOpen = e.target.open; } });
    const pick = (g, side) => {
      const cur = { ...ans() };
      if (cur[String(g.ask)] === side) delete cur[String(g.ask)];
      else cur[String(g.ask)] = side;
      settings.layout_answers = Object.keys(cur).length ? cur : null;
      layoutOpen = true;
      paint();
    };
    const byId = Object.fromEntries(rallies.map((r) => [r.id, r]));
    const rows = groups.map((g, k) => {
      const r = byId[g.ask];
      if (!r) return null;
      const a = ans()[String(g.ask)];
      const btn = (side, label) => el("button", { class: `btn small ${a === side ? "" : "ghost"}`, type: "button",
        "aria-pressed": a === side ? "true" : "false", onclick: () => pick(g, side) }, (a === side ? "✓ " : "") + label);
      return el("div", { class: "layout-row" },
        el("div", {}, el("b", {}, groups.length > 1 ? `${k + 1}세트` : "이 장면"),
          el("span", { class: "muted small" }, ` · 원본 ${clock(r.start)} · 이 장면으로 랠리 ${g.a.length + g.b.length + g.weak.length}개를 정해요`)),
        el("button", { type: "button", class: "thumb layout-thumb", "aria-label": `${clock(r.start)} 랠리 영상 보기`, onclick: () => playRally(r.id) },
          el("img", { src: `api/jobs/${id}/images/rally_${r.id}.jpg`, alt: "", loading: "lazy", width: 240, height: 135,
            onerror: (e) => { e.target.style.visibility = "hidden"; } }),
          canPlay(r.id) ? el("span", { class: "play-badge" }, "▶") : null),
        el("div", { class: "fit-row" }, btn("near", "카메라 가까운 쪽 서브"), btn("far", "먼 쪽 서브")));
    });
    box.replaceChildren(...[
      el("summary", {}, `🎯 서브 쪽 알려 주기 (장면 ${groups.length}개만 보면 돼요)`),
      el("p", { class: "muted small" }, "앱이 서브 직전 선수 배치로 랠리들을 두 무리(한쪽 서브·다른 쪽 서브)로 나눴어요. 장면에서 어느 쪽이 서브하는지만 골라 주면, 같은 무리 랠리는 같은 쪽, 다른 무리는 반대쪽 서브로 정해요. 장면을 누르면 영상이 나와요."),
      ...rows,
      Object.keys(ans()).length ? el("p", { class: "small" }, "✅ 고른 대로 서브 쪽을 바꿔 점수를 다시 셌어요. '저장하기'를 눌러 주세요.") : null,
    ].filter(Boolean));
    return box;
  };
  // 리시브 기록: 상대 서브마다 처음 받은 선수를 코치가 고른다. 앱은 받는 순간 장면과 '앱의 픽'을 보여 준다.
  // 고를 때마다 서버에 바로 저장(중간에 멈춰도 됨). 저장이 안 되면 이 기기에 보관했다가 다시 저장한다.
  let rcvOnlyLeft = false;
  const rcvOpen = new Set(), rcvHistory = [];
  const contacts = {};
  const autoPick = (rid) => m.receive_picks?.picks?.[String(rid)] || null;      // 서버가 영상으로 짐작한 '앱의 픽'
  const contactOf = (r) => contacts[r.id] || (contacts[r.id] = autoPick(r.id)?.t != null
    ? { t: autoPick(r.id).t, pos: autoPick(r.id).pos } : receiveContact(r, m.flights_all || []));
  // 리시브 장면 보기 창: 서브부터 받은 뒤 2.5초까지만 반복, 느리게 보기, 보면서 바로 번호를 고르면 다음 장면으로
  let rcvCtx = null, rpWin = null, rpRate = 1, rpHold = false;
  const rpV = el("video", { controls: true, playsinline: true, preload: "metadata" });
  const rpClock = el("p", { class: "small rp-clock" });
  const rpInfo = el("div", { class: "pinfo" });
  const rp = el("dialog", { class: "rally-player rcv-player" },
    el("form", { method: "dialog" }, el("button", { class: "close", "aria-label": "닫기" }, "✕")), rpV, rpClock, rpInfo);
  rp.addEventListener("close", () => { rpV.pause(); rp.rid = null; });
  // 장면마다 서버가 잘라 준 작은 영상(10초 안팎)을 통째로 받아 반복한다: 긴 영상을 앞뒤로 옮기면 폰에서 자주 멈췄다
  rpV.loop = true;
  rpV.addEventListener("error", () => {
    rpClock.textContent = "⚠️ 장면 영상을 불러오지 못했어요. '↺ 서브부터'를 누르거나 잠시 뒤 다시 열어 주세요.";
  });
  rpV.addEventListener("waiting", () => { rpClock.textContent = "⏳ 장면 영상을 받는 중…"; });
  rpV.addEventListener("loadedmetadata", () => { rpV.playbackRate = rpRate; });
  rpV.addEventListener("ratechange", () => { if (rpV.playbackRate !== rpRate) rpV.playbackRate = rpRate; });
  rpV.addEventListener("timeupdate", () => {
    if (!rpWin) return;
    const d = rpWin.t - rpV.currentTime;
    rpClock.textContent = (d > 0.15 ? `⏱ 앱이 짐작한 받는 순간까지 ${d.toFixed(1)}초` : d > -0.35 ? "🎯 앱이 짐작한 받는 순간"
      : `짐작한 받는 순간 뒤 ${(-d).toFixed(1)}초`) + " · 틀리면 영상 그대로 보고 골라 주세요";
    rpClock.classList.toggle("now", d <= 0.15 && d > -0.35);
  });
  // 원본이 서버에 없으면(분석 6시간 뒤·최근 2경기만 보관) 계속 남는 랠리 모음 영상에서 같은 구간을 보여 준다
  const rcvWin = (rid) => {
    const r = byRally[rid], c = contactOf(r);
    // 받는 순간은 짐작이라 틀릴 수 있다: 서브 8초 규정 안(랠리 시작 뒤 9초)까지는 늘 보여 준다
    let a = Math.max(0, r.start - 0.5, c.t - 6), b = Math.min(r.end + 0.5, Math.max(a + 2, c.t + 2.5, r.start + 9));
    if (srcUrl) return { a, b, t: c.t, orig: c.t, name: "source.mp4" };
    if (!hlSrc) return null;
    const seg = parts.find((q) => q.a - 0.05 <= c.t && c.t <= q.b + 0.05)
      || parts.find((q) => q.a <= r.start + 0.01 && r.start <= q.b);
    if (!seg) return null;
    const t = Math.min(Math.max(c.t, seg.a), seg.b);
    a = Math.max(a, seg.a); b = Math.min(b, seg.b);
    const map = (x) => seg.at + (x - seg.a);
    return { a: map(a), b: map(Math.max(b, a + 1)), t: map(t), orig: c.t, name: m.highlight.file || "highlight.mp4" };
  };
  const canClip = () => !!(srcUrl || (hlSrc && parts.length));
  const paintRp = () => {
    const ctx = rcvCtx, k = ctx && ctx.known.find((x) => x.s.id === rp.rid);
    if (!k) return rpHold ? null : rp.close();
    const { s, no } = k, n = ctx.n, ap = autoPick(s.id);
    const ids = ctx.known.map((x) => x.s.id), i = ids.indexOf(s.id);
    const res = s.winner ? (s.winner === "us" ? `${n.us} 득점` : `${n.them} 득점`) : "득점 모름";
    const speed = (r, label) => el("button", { type: "button", class: `chip${rpRate === r ? " on" : ""}`, onclick: () => {
      rpRate = r; rpV.playbackRate = r; paintRp();
    } }, label);
    const chip = (v, label) => el("button", { type: "button", class: `chip${no === v ? " on" : ""}${ap && ap.pick === v ? " suggest" : ""}`,
      onclick: () => {
        const nextId = ctx.pick(s.id, v);
        if (nextId != null) openRcv(nextId); else if (rcvCtx.known.every((x) => x.no != null)) { rp.close(); } else paintRp();
      } }, (no === v ? "✓ " : "") + label + (ap && ap.pick === v ? (ap.sure ? " · 앱 픽(확실)" : " · 앱 픽") : ""));
    rpInfo.replaceChildren(...[
      el("p", {}, el("b", {}, `${s.set || 1}세트 ${s.before[0]}:${s.before[1]}`), ` · 원본 ${clock(rpWin.orig)} · ${res}`,
        el("span", { class: "muted" }, ` · ${i + 1} / ${ids.length}`)),
      el("div", { class: "seg" }, speed(1, "1배"), speed(0.5, "0.5배"), speed(0.25, "0.25배"),
        el("button", { type: "button", class: "chip", onclick: () => { rpV.currentTime = Math.max(0, rpWin.t - 1); rpV.play().catch(() => {}); } }, "🎯 받기 1초 전"),
        el("button", { type: "button", class: "chip", onclick: () => {
          if (rpV.error) { const u = rpV.dataset.src; rpV.src = `${u}&r=${Date.now()}`; }
          rpV.currentTime = 0; rpV.play().catch(() => {});
        } }, "↺ 서브부터")),
      ap ? el("p", { class: "small" }, `🤖 앱의 픽: ${ctx.nameOf(ap.pick)}`, ap.sure ? el("b", { class: "sure-badge" }, " 확실") : null) : null,
      el("p", { class: "small" }, "상대 서브를 처음 받은 선수를 누르면 다음 장면으로 넘어가요."),
      el("div", { class: "chips" }, ...ctx.roster.map((p) => chip(p.no, `${p.no}${p.name ? ` ${p.name}` : ""}`)), chip(-1, "안 건드림")),
      el("details", { class: "split-box" }, el("summary", {}, "장면이 이상해요 (우리 서브였거나 랠리가 아니에요)"),
        el("p", { class: "small" }, `9인제는 앞 랠리를 이긴 팀이 서브해요. ${n.us}이(가) 서브했다면 앞 랠리를 ${n.us} 득점으로 고쳐요.`),
        el("div", { class: "pnav" },
          el("button", { type: "button", class: "btn small", onclick: () => rpFix(s.id, ids, i, "ours") }, `🙋 ${n.us.slice(0, 6)} 서브였어요`),
          el("button", { type: "button", class: "btn ghost small", onclick: () => rpFix(s.id, ids, i, "skip") }, "🚫 랠리 아님")),
        el("p", { class: "muted small" }, "점수가 바뀌니 다 고른 뒤 아래 '저장'을 눌러 주세요.")),
      el("div", { class: "pnav" },
        el("button", { type: "button", class: "btn ghost small", disabled: i <= 0, onclick: () => openRcv(ids[i - 1]) }, "◀ 이전"),
        el("button", { type: "button", class: "btn ghost small", disabled: i >= ids.length - 1, onclick: () => openRcv(ids[i + 1]) }, "다음 ▶"))].filter(Boolean));
  };
  // 상대 서브가 아닌 장면: 우리가 서브했으면 앞 랠리 득점 팀을 우리로, 랠리가 아니면 '랠리 아님'. 그다음 안 고른 장면으로
  const rpFix = (rid, ids, i, how) => {
    if (how === "ours") {
      const act = rallies.filter((r) => overrides[String(r.id)] !== "skip");
      const k = act.findIndex((r) => r.id === rid);
      const prev = k > 0 ? act[k - 1] : null;
      if (!prev || cur.byId[prev.id]?.set !== cur.byId[rid]?.set) return alert("세트 첫 랠리라 앞 랠리가 없어요. 아래 랠리 목록에서 이 랠리의 서브 쪽을 고쳐 주세요.");
      overrides[String(prev.id)] = "us";
    } else overrides[String(rid)] = "skip";
    rpHold = true;                                   // 다시 그리는 동안 창을 닫지 않는다
    try { paint(); } finally { rpHold = false; }
    const left = (x) => x !== rid && rcvCtx.known.some((k) => k.s.id === x && k.no == null);
    const next = ids.slice(i + 1).find(left) ?? ids.slice(0, i).find(left);
    if (next != null) openRcv(next); else rp.close();
  };
  const clipUrl = (name, a, b) => `api/jobs/${id}/clip?src=${name}&a=${a.toFixed(1)}&b=${b.toFixed(1)}`;
  const prefetched = new Set();
  const prefetchNext = (rid) => {                   // 다음 안 고른 장면을 서버가 미리 잘라 두게(넘길 때 바로 나오게)
    const ids = (rcvCtx?.known || []).filter((k) => k.no == null && k.s.id !== rid).map((k) => k.s.id);
    const i = (rcvCtx?.known || []).findIndex((k) => k.s.id === rid);
    const next = ids.find((x) => rcvCtx.known.findIndex((k) => k.s.id === x) > i) ?? ids[0];
    const w = next != null && rcvWin(next);
    if (!w) return;
    const url = clipUrl(w.name, Math.round(w.a * 10) / 10, Math.round(w.b * 10) / 10);
    if (prefetched.has(url)) return;
    prefetched.add(url);
    fetch(url, { credentials: "same-origin" }).then((res) => res.ok && res.blob()).catch(() => prefetched.delete(url));
  };
  const openRcv = (rid) => {
    const r = byRally[rid], w = rcvWin(rid);
    if (!w && rp.open) rp.close();
    if (!w) return openViewer(`api/jobs/${id}/frame?t=${contactOf(r).t.toFixed(1)}`, "이 장면은 영상이 남아 있지 않아 받는 순간 사진만 보여 드려요.");
    rp.rid = rid;
    const a = Math.round(w.a * 10) / 10, b = Math.round(w.b * 10) / 10;
    rpWin = { a: 0, b: b - a, t: w.t - a, orig: w.orig };
    const url = clipUrl(w.name, a, b);
    if (rpV.dataset.src !== url) { rpV.dataset.src = url; rpV.src = url; rpClock.textContent = "⏳ 장면 영상을 받는 중…"; }
    else rpV.currentTime = 0;
    prefetchNext(rid);
    rpV.playbackRate = rpRate;
    rpV.play().catch(() => {});
    paintRp();
    if (!rp.isConnected) app.append(rp);
    if (!rp.open) rp.showModal();
  };
  const draftKey = `rcv-draft-${id}`;
  const rcvSnap = () => ({ roster: settings.roster || null, receives: settings.receives || null });
  const rcvStatus = el("p", { class: "muted small rcv-status" });
  let rcvTimer = null;
  const showRcvStatus = (state) => {
    rcvStatus.textContent = { pending: "💾 저장 준비 중…", saving: "💾 저장 중…", saved: "💾 자동 저장됨 · 중간에 그만둬도 고른 데까지 남아요",
      failed: "⚠️ 지금은 서버에 저장하지 못했어요. 이 기기에 보관해 두고 잠시 뒤 다시 저장할게요." }[state] || "";
    rcvStatus.className = `small rcv-status ${state === "failed" ? "note-warn" : "muted"}`;
  };
  const rcvSave = async () => {
    const snap = rcvSnap();
    showRcvStatus("saving");
    try {
      const { res } = await api(`api/jobs/${id}/match`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ settings: snap, overrides: JSON.parse(saved.overrides || "{}") }) });
      if (!res.ok) throw new Error(String(res.status));
      saved.settings = JSON.stringify({ ...JSON.parse(saved.settings || "{}"), ...snap });
      if (JSON.stringify(rcvSnap()) === JSON.stringify(snap)) try { localStorage.removeItem(draftKey); } catch { /* 저장소 없음 */ }
      showRcvStatus("saved");
      saveBar.hidden = !dirty();
    } catch (e) {
      if (e instanceof NeedCode) throw e;
      showRcvStatus("failed");
      clearTimeout(rcvTimer); rcvTimer = setTimeout(rcvSave, 20000);
    }
  };
  const queueRcvSave = () => {
    try { localStorage.setItem(draftKey, JSON.stringify(rcvSnap())); } catch { /* 저장소 없음 */ }
    showRcvStatus("pending");
    clearTimeout(rcvTimer); rcvTimer = setTimeout(rcvSave, 1200);
  };
  try {                     // 지난번에 저장하지 못하고 나간 기록이 이 기기에 있으면 이어서
    const d = JSON.parse(localStorage.getItem(draftKey) || "null");
    if (d && JSON.stringify(d) !== JSON.stringify(rcvSnap())) {
      settings.roster = d.roster; settings.receives = d.receives;
      setTimeout(queueRcvSave, 0);
    }
  } catch { /* 저장소 없음 */ }
  const paintReceives = (score, n) => {
    const roster = settings.roster || [];
    const ans = settings.receives || {};
    const rows = score.filter((s) => s.server === "them" && !s.after_end && !s.warmup && overrides[String(s.id)] !== "skip" && byRally[s.id]);
    if (!rows.length) { receiveCard.replaceChildren(); receiveCard.hidden = true; return; }
    receiveCard.hidden = false;
    const setAns = (rid, no) => {
      const cur = { ...(settings.receives || {}) };
      if (no == null) delete cur[String(rid)]; else cur[String(rid)] = no;
      settings.receives = Object.keys(cur).length ? cur : null;
    };
    const pick = (rid, no) => {
      const prev = (settings.receives || {})[String(rid)] ?? null;
      const next = prev === no ? null : no;           // 같은 번호를 다시 누르면 지우기
      rcvHistory.push({ rid, prev });
      setAns(rid, next);
      rcvOpen.delete(rid);
      queueRcvSave();
      paint();
      if (next == null) return null;                   // 다음에 고를 장면(안 고른 것 중 이 장면 뒤 첫 번째, 없으면 앞쪽)
      const ids = rows.map((x) => x.id), left = (x) => (settings.receives || {})[String(x)] == null;
      return ids.slice(ids.indexOf(rid) + 1).find(left) ?? ids.find(left) ?? null;
    };
    const undo = () => {
      const h = rcvHistory.pop();
      if (!h) return;
      setAns(h.rid, h.prev);
      rcvOpen.add(h.rid);                              // 되돌린 장면은 펼쳐서 다시 고를 수 있게
      queueRcvSave();
      paint();
      requestAnimationFrame(() => receiveCard.querySelector(`[data-rid="${h.rid}"]`)?.scrollIntoView({ block: "center" }));
    };
    const done = rows.filter((s) => ans[String(s.id)] != null).length;
    const known = rows.map((s) => ({ s, c: contactOf(byRally[s.id]), no: ans[String(s.id)] }));
    const input = el("input", { type: "text", value: roster.map((p) => `${p.no} ${p.name}`.trim()).join(", "),
      placeholder: "예: 7 김효경, 2 박준홍, 85 이병호", "aria-label": "우리 팀 명단(등번호 이름)" });
    input.addEventListener("change", () => { settings.roster = parseRoster(input.value); queueRcvSave(); paint(); });
    const nameOf = (v) => v === -1 ? "안 건드림" : v == null ? "모르겠음"
      : `${v}${(roster.find((p) => p.no === v) || {}).name ? ` ${roster.find((p) => p.no === v).name}` : ""}`
        + (roster.length && !roster.some((p) => p.no === v) ? " (명단에 없는 번호)" : "");
    const items = known.filter((k) => !rcvOnlyLeft || k.no == null || rcvOpen.has(k.s.id)).map(({ s, c, no }) => {
      const ap = autoPick(s.id), sug = ap ? ap.pick ?? null : no == null ? suggestReceiver(c, s.our, known) : null;
      const res = s.winner ? (s.winner === "us" ? `${n.us} 득점` : `${n.them} 득점`) : "득점 모름";
      const verdict = no != null && ap && ap.pick != null ? (ap.pick === no ? " ✅ 앱의 픽 맞음" : " ❌ 앱의 픽 다름") : "";
      const head = el("div", { class: "small" }, el("b", {}, `${s.set || 1}세트 ${s.before[0]}:${s.before[1]}`),
        el("span", { class: "muted" }, ` · 원본 ${clock(c.t)} · ${res}`));
      if (no != null && !rcvOpen.has(s.id)) {         // 고른 장면은 한 줄로 접는다(눌러서 바꾸기)
        return el("div", { class: "rcv-row done", "data-rid": s.id }, head,
          el("div", { class: "rcv-done" }, el("span", {}, `✓ ${nameOf(no)}`), el("span", { class: "muted small" }, verdict),
            el("button", { type: "button", class: "btn ghost small", onclick: () => { rcvOpen.add(s.id); paint(); } }, "✏️ 바꾸기")));
      }
      const chip = (v, label) => el("button", { type: "button",
        class: `chip${no === v ? " on" : ""}${sug === v ? " suggest" : ""}`, "aria-pressed": no === v ? "true" : "false",
        onclick: () => pick(s.id, v) }, (no === v ? "✓ " : "") + label + (sug === v ? (ap?.sure ? " · 앱 픽(확실)" : " · 앱 픽") : ""));
      return el("div", { class: "rcv-row", "data-rid": s.id }, head,
        ap ? el("div", { class: "muted small" }, `🤖 앱의 픽: ${nameOf(ap.pick)}`,
          ap.sure ? el("b", { class: "sure-badge" }, " 확실") : null, verdict) : null,
        el("button", { type: "button", class: "thumb rcv-thumb", "aria-label": `${clock(c.t)} 받는 장면 보기`,
          onclick: () => openRcv(s.id) },
          el("img", { src: `api/jobs/${id}/frame?t=${c.t.toFixed(1)}`, alt: "", loading: "lazy", width: 320, height: 180,
            onerror: (e) => { e.target.closest(".rcv-thumb").hidden = true; } }),
          canClip() ? el("span", { class: "play-badge" }, "▶") : null),
        canClip() ? el("button", { type: "button", class: "btn ghost small", onclick: () => openRcv(s.id) }, "▶ 받는 장면 영상 (서브~받은 뒤 반복·느리게)") : null,
        el("div", { class: "chips" }, ...roster.map((p) => chip(p.no, `${p.no}${p.name ? ` ${p.name}` : ""}`)), chip(-1, "안 건드림")),
        no != null ? el("button", { type: "button", class: "btn ghost small", onclick: () => { rcvOpen.delete(s.id); paint(); } }, "접기") : null);
    });
    rcvCtx = { known, roster, n, nameOf, pick };
    if (rp.open && rp.rid != null) paintRp();
    const stats = receiveStats(known);
    // 앱이 '모르겠음'이라고 한 장면은 맞음·틀림에 넣지 않고 따로 센다
    const judged = known.filter((k) => k.no != null && autoPick(k.s.id) && autoPick(k.s.id).pick != null);
    const unsure = known.filter((k) => k.no != null && autoPick(k.s.id) && autoPick(k.s.id).pick == null).length;
    const right = judged.filter((k) => (autoPick(k.s.id).pick ?? null) === k.no).length;
    const sureJ = judged.filter((k) => autoPick(k.s.id).sure);
    const sureR = sureJ.filter((k) => autoPick(k.s.id).pick === k.no).length;
    const picksNote = m.receive_picks
      ? el("p", { class: "small" }, judged.length || unsure ? (judged.length ? `🤖 앱의 픽 정확도: 앱이 짐작한 ${judged.length}개 중 ${right}개 맞음 (${Math.round((right / judged.length) * 100)}%)`
          + (sureJ.length ? ` · '확실' 표시 ${sureJ.length}개 중 ${sureR}개 맞음` : "") : "🤖 앱이 짐작한 장면이 아직 없어요")
          + (unsure ? ` · 앱이 '모르겠음'이라고 한 장면 ${unsure}개` : "")
        : "🤖 장면마다 앱이 짐작한 선수(앱의 픽)를 함께 보여 드려요. 직접 고르면 맞았는지 세어 드려요.")
      : m.receive_picks_pending ? el("p", { class: "muted small" }, "🤖 앱의 픽을 만들고 있어요(몇 분 걸려요). 잠시 뒤 새로고침해 주세요.")
      : body.can_rerender ? el("button", { type: "button", class: "btn ghost small", onclick: async (e) => {
        e.target.disabled = true;
        const { res } = await api(`api/jobs/${id}/receive-picks`, { method: "POST" });
        e.target.replaceWith(el("p", { class: "muted small" }, res.ok ? "🤖 앱의 픽을 만들고 있어요(몇 분 걸려요). 잠시 뒤 새로고침해 주세요." : "앱의 픽을 만들지 못했어요."));
      } }, "🤖 앱의 픽 만들기") : null;
    const last = rcvHistory[rcvHistory.length - 1];
    const lastRow = last && rows.find((s) => s.id === last.rid);
    const tools = roster.length ? el("div", { class: "rcv-tools" },
      el("button", { type: "button", class: "btn ghost small", disabled: !last, onclick: undo },
        lastRow ? `↶ 되돌리기 (${lastRow.set || 1}세트 ${lastRow.before[0]}:${lastRow.before[1]})` : "↶ 되돌리기"),
      done < rows.length ? el("button", { type: "button", class: "btn ghost small", onclick: () => {
        const k = known.find((x) => x.no == null);
        receiveCard.querySelector(`[data-rid="${k.s.id}"]`)?.scrollIntoView({ block: "start" });
      } }, "⏭ 안 고른 첫 장면으로") : null,
      done ? el("button", { type: "button", class: "btn ghost small", onclick: async (e) => {
        const text = [`${n.us} 리시브 기록 (${n.them} 서브 ${rows.length}개)`,
          ...known.map(({ s, c, no }) => { const ap = autoPick(s.id);
            return `${s.set || 1}세트 ${s.before[0]}:${s.before[1]} · 원본 ${clock(c.t)} · ${s.winner === "us" ? n.us : s.winner === "them" ? n.them : "?"} 득점 · 받은 선수 ${nameOf(no)}`
              + (ap ? ` · 앱의 픽 ${nameOf(ap.pick)}${ap.sure ? "(확실)" : ""}` : ""); }),
          "", ...stats.map((x) => `${nameOf(x.no)}: 받은 수 ${x.n}, 받은 뒤 ${n.us} 득점 ${x.won}/${x.n}`)].join("\n");
        try { await navigator.clipboard.writeText(text); e.target.textContent = "✅ 복사했어요"; }
        catch { prompt("아래 글을 길게 눌러 복사해 주세요.", text); }
      } }, "📋 기록 복사") : null,
      done ? el("button", { type: "button", class: "btn ghost small", onclick: () => { rcvOnlyLeft = !rcvOnlyLeft; paint(); } },
        rcvOnlyLeft ? `고른 장면도 보기 (${done}개)` : "안 고른 장면만 보기") : null) : null;
    receiveCard.replaceChildren(...[
      el("h2", {}, "🙋 리시브 기록"),
      el("p", { class: "muted small" }, `${n.them} 서브 ${rows.length}개 중 ${done}개를 골랐어요. 장면을 누르면 서브부터 받은 뒤까지만 반복해서 보여 주고, 보면서 바로 번호를 고를 수 있어요. 고를 때마다 저장되니 중간에 그만둬도 돼요.`),
      picksNote,
      el("label", { class: "small" }, "우리 팀 명단 (등번호 이름, 쉼표로 구분)"), input,
      roster.length ? null : el("p", { class: "note-warn small" }, "명단을 먼저 넣으면 장면마다 번호를 눌러 고를 수 있어요."),
      stats.length ? el("table", { class: "rcv-stats" },
        el("thead", {}, el("tr", {}, el("th", {}, "선수"), el("th", {}, "받은 수"), el("th", {}, `받은 뒤 ${n.us} 득점`))),
        el("tbody", {}, ...stats.map((x) => el("tr", {},
          el("td", {}, nameOf(x.no)),
          el("td", {}, String(x.n)), el("td", {}, `${x.won}/${x.n} (${Math.round((x.won / x.n) * 100)}%)`))))) : null,
      tools, rcvStatus,
      roster.length ? el("div", {}, ...items) : null,
      roster.length && done === rows.length ? el("p", { class: "small" }, "✅ 모두 골랐어요. 자동으로 저장돼요.") : null,
    ].filter(Boolean));
  };
  const reviewBox = () => {
    const q = doubtful();
    if (!q.length) return null;
    return el("div", { class: "review-box" },
      el("button", { class: "btn", type: "button", onclick: startReview }, `🔎 헷갈리는 랠리 확인하기 (${q.length}개)`),
      el("p", { class: "muted small" }, "랠리 끝 몇 초를 반복해서 보여 줘요. 누가 득점했는지만 보고 고르면 돼요."));
  };

  const paint = () => {
    const n = names();
    const score = scoreRallies(applyLayout(rallies, m.layout, settings.layout_answers), settings.our_side, overrides, setTarget(settings.set_no), settings.set_no, settings.set_starts, settings.sets_total, settings.swap_sets !== false, !!settings.points?.length, settings.missed, m.empty);
    const sets = setsOf(score), multi = sets.length > 1;
    cur.byId = Object.fromEntries(score.map((x) => [x.id, x]));
    const lastSet = sets[sets.length - 1] || { no: settings.set_no || 1, target: setTarget(settings.set_no) };
    const rows = score.filter((s) => !s.after_end && (s.set || 1) === lastSet.no);
    const fin = rows.length ? rows[rows.length - 1].after : [0, 0];
    const tgtNow = lastSet.target;
    const done = setOver(fin[0], fin[1], tgtNow);
    const unknown = score.filter((s) => !s.after_end && !s.winner).length;
    const after = score.filter((s) => s.after_end && !s.warmup);
    const won = [sets.filter((x) => setOver(...x.final, x.target) && x.final[0] > x.final[1]).length,
      sets.filter((x) => setOver(...x.final, x.target) && x.final[1] > x.final[0]).length];
    head.replaceChildren(...[
      m.camera?.moving ? el("p", { class: "note-warn small" }, "📷 영상 중간에 카메라가 움직였어요(흔들림·방향 바꾸기·줌). 서브 쪽 판정을 믿기 어려워 점수가 틀릴 수 있어요. '실제 점수 알려 주기'와 '헷갈리는 랠리 확인하기'로 꼭 확인해 주세요. 다음엔 삼각대에 고정하고 줌 없이 찍어 주세요.") : null,
      multi ? el("p", { class: "muted small center" }, `세트 ${sets.length}개를 찾았어요 · 9인제 (1·2세트 21점, 3세트 15점)`) : null,
      multi ? el("div", { class: "scoreline" },
        el("span", { class: "team us" }, n.us), el("b", { class: won[0] > won[1] ? "win" : "" }, won[0]),
        el("span", { class: "colon" }, ":"),
        el("b", { class: won[1] > won[0] ? "win" : "" }, won[1]), el("span", { class: "team them" }, n.them)) : null,
      multi ? el("div", { class: "chips center" }, ...sets.map((x) => el("span", { class: "chip on" },
        `${x.no}세트 ${x.final[0]}:${x.final[1]}${x.forced ? " ⚠️" : ""}`))) : null,
      multi && sets.some((x) => x.forced) ? el("p", { class: "note-warn small" }, "⚠️ 표시된 세트는 세트 끝 점수(21점·3세트 15점, 2점 차)가 안 됐는데 오래 쉬어서 세트가 바뀐 것으로 봤어요. 그 세트에 득점 팀이 틀린 랠리가 있는지 확인해 주세요.") : null,
      multi ? null : el("p", { class: "muted small center" }, `${settings.set_no ? `${settings.set_no}세트 · ` : ""}9인제 ${setTarget(settings.set_no)}점`),
      multi ? null : el("div", { class: "scoreline" },
        el("span", { class: "team us" }, n.us), el("b", { class: fin[0] > fin[1] ? "win" : "" }, fin[0]),
        el("span", { class: "colon" }, ":"),
        el("b", { class: fin[1] > fin[0] ? "win" : "" }, fin[1]), el("span", { class: "team them" }, n.them)),
      el("p", { class: "muted small center" }, multi ? (done ? "" : `마지막 ${lastSet.no}세트는 끝나는 점수가 안 됐어요`)
        : done ? `${fin[0] > fin[1] ? n.us : n.them} 세트 승리` : "세트 끝을 찾지 못했어요 · 아래에서 고쳐 주세요",
        unknown ? ` · 득점 팀 모름 ${unknown}개` : ""),
      m.sets_guessed && settings.sets_total === m.sets_guessed ? el("p", { class: "note-warn small" },
        `영상에 세트가 ${m.sets_guessed}개 있는 것 같아서 가장 길게 쉰 곳으로 세트를 나눴어요. 다르면 아래 '팀 정보 고치기'에서 세트 수를 골라 주세요.`) : null,
      el("p", { class: "muted small" }, "한 영상에 여러 세트를 이어 찍어도 돼요. 쉬는 시간으로 세트를 나누고 세트마다 코트를 바꿔서 세요(3세트는 8점에서도 교대). 세트가 잘못 나뉘었으면 새 세트 첫 랠리에서 '🏁 여기부터 새 세트'를 눌러 주세요(첫 랠리에 누르면 그 앞은 경기 전 몸풀기로 빠져요)."),
      el("p", { class: "muted small" }, "서브하는 쪽으로 득점 팀을 자동으로 알아낸 결과예요. 틀린 랠리는 아래 목록에서 눌러 고쳐 주세요."),
      layoutBox(),
      pointsBox(n),
      fitBox(sets, n),
      reviewBox(),
      after.length ? el("p", { class: "note-warn small" }, `⚠️ 세트가 끝나는 점수(${after[0].target}점 이상·2점 차)가 됐는데 쉬는 시간 없이 랠리가 ${after.length}개 더 있어요(목록의 '세트 끝난 뒤'). `
        + "앞쪽에 득점 팀이 틀린 랠리가 있는지 확인해 주세요.") : null,
      !done && rows.length >= 10 ? el("p", { class: "note-warn small" }, `⚠️ 영상 끝까지 세트가 끝나는 점수(${tgtNow}점 이상·2점 차)가 안 됐어요. `
        + "영상이 세트 중간에 끝난 게 아니라면, 빠진 랠리나 득점 팀이 틀린 랠리가 있는지 확인해 주세요.") : null].filter(Boolean));

    // 통계
    const st = matchStats(rallies, score);
    const pct = ([a, b]) => (b ? `${Math.round((a / b) * 100)}%` : "-");
    const stat = (label, value, sub) => el("div", { class: "stat" }, el("span", { class: "muted small" }, label), el("b", {}, value), sub ? el("span", { class: "muted small" }, sub) : null);
    statsCard.replaceChildren(el("h2", {}, multi ? "📊 경기 한눈에" : "📊 세트 한눈에"),
      el("div", { class: "stats" },
        stat("랠리 수", `${st.n}개`, `평균 ${st.avgLen.toFixed(1)}초`),
        stat(`${n.us} 서브 때 득점`, pct(st.breakUs), `${st.breakUs[0]}/${st.breakUs[1]} (연속 득점)`),
        stat(`${n.them} 서브 때 득점`, pct(st.sideOut), `${st.sideOut[0]}/${st.sideOut[1]} (서브권 되찾기)`),
        stat("최다 연속 득점", `${st.run.us} : ${st.run.them}`, `${n.us} : ${n.them}`),
        stat("최대 점수 차", `${st.lead.us} : ${st.lead.them}`, `${n.us} 앞섬 : ${n.them} 앞섬`),
        st.longest ? stat("가장 긴 랠리", `${(st.longest.end - st.longest.start).toFixed(0)}초`, `영상 ${clock(st.longest.start)}`) : null),
      ...(multi ? sets.flatMap((x) => [el("p", { class: "pick-title" }, `${x.no}세트 점수 흐름`),
        scoreFlow(score.filter((s) => (s.set || 1) === x.no), n) || el("p", { class: "muted small" }, "랠리가 적어 그리지 않았어요.")])
        : [scoreFlow(score, n) || el("p", { class: "muted small" }, "랠리가 적어 점수 흐름을 그리지 않았어요.")]),
      el("p", { class: "muted small" }, `${n.us} 서브 때 득점률이 높으면 서브·수비가 좋았고, ${n.them} 서브 때 득점률이 높으면 리시브·공격으로 서브권을 잘 되찾은 거예요.`));

    paintReceives(score, n);

    // 랠리 목록
    const byId = Object.fromEntries(score.map((s) => [s.id, s]));
    cur.byId = byId; cur.names = n;
    const starts = new Set(settings.set_starts || []);
    const toggleStart = (rid) => {
      const st = new Set(settings.set_starts || []);
      st.has(rid) ? st.delete(rid) : st.add(rid);
      settings.set_starts = [...st].sort((a, b) => a - b);
      paint();
    };
    let k = 0, curSet = null;
    const items = [];
    for (const r of rallies) {
      const no = byId[r.id]?.set;
      if (multi && no && no !== curSet) {
        curSet = no;
        const x = sets.find((y) => y.no === no);
        items.push(el("li", { class: "set-head" }, el("b", {}, `${no}세트`), x ? el("span", { class: "muted small" }, ` · ${x.final[0]}:${x.final[1]}`) : null));
      }
      items.push(r);
    }
    listCard.replaceChildren(...[el("h2", {}, `🏐 랠리 ${rallies.length}개`),
      m.whistles?.length ? el("p", { class: "muted small" }, `🔊 주심 호루라기 ${m.whistles.length}번을 듣고 랠리 시작·끝을 맞췄어요.`) : null,
      m.referee?.signals ? el("p", { class: "muted small" }, `🧑‍⚖️ 주심 팔 신호 ${m.referee.signals}번으로 서브 팀을 다시 확인했어요`
        + (m.referee.changed ? ` (공 궤적과 달라 ${m.referee.changed}번은 주심 신호대로 고침).` : " (모두 일치).")) : null,
      m.board ? el("p", { class: "muted small" }, Object.values(m.board).some((b) => b.agree >= 0.6)
        ? `🔢 점수판이 바뀐 칸으로 득점 팀을 한 번 더 확인했어요${rallies.some((r) => r.by_board) ? ` (애매했던 ${rallies.filter((r) => r.by_board).length}개는 점수판대로)` : ""}.`
        : "🔢 점수판이 작거나 자주 가려져 득점 확인에 쓰지 못했어요. 다음엔 점수판이 크게 나오게 찍어 주세요.") : null,
      m.second?.error ? el("p", { class: "note-warn small" }, `📱 ${m.second.error} 이번엔 첫 번째 영상만으로 분석했어요.`)
        : m.second?.used ? el("p", { class: "muted small" }, "📱 두 번째 영상과 소리로 시간을 맞췄어요"
          + (m.second.whistles_added ? ` · 첫 번째 영상에서 못 들은 호루라기 ${m.second.whistles_added}번을 더 들었어요` : "")
          + (m.second.views?.used?.includes("far") ? " · 반대편 코트의 서브·리시브 대형은 두 번째 영상으로 봤어요"
            : m.second.views ? " · 두 번째 영상에서 선수를 잘 찾지 못해 서브 판정엔 쓰지 않았어요(코트 모서리를 확인해 주세요)" : "")
          + (m.second.huddles ? ` · 반대편 코트 세레모니 ${m.second.huddles}번` : "") + ".") : null,
      m.second?.error ? null
        : m.board_video?.error ? el("p", { class: "note-warn small" }, `🔢 ${m.board_video.error} 이번엔 점수판 없이 분석했어요.`)
        : m.board_video?.used ? el("p", { class: "muted small" }, `🔢 점수판 영상과 소리로 시간을 맞춰, 점수가 바뀐 ${m.board_video.assigned}번으로 득점 팀을 정했어요`
          + (m.board_video.skipped ? ` · 점수가 그대로인 ${m.board_video.skipped}개는 랠리 아님으로 뺐어요` : "")
          + (m.board_video.revived ? ` · 랠리 아님으로 봤던 ${m.board_video.revived}개는 점수가 바뀌어 다시 넣었어요` : "")
          + (m.board_video.missed?.length ? ` · 점수 변화 ${m.board_video.missed.length}번은 맞는 랠리를 못 찾았어요(확인해 주세요)` : "") + ".") : null,
      m.huddles?.length && rallies.some((r) => r.huddle || r.huddle_skip) ? el("p", { class: "muted small" },
        `🙌 선수들이 모여 세레모니한 장면으로 랠리 끝을 ${rallies.filter((r) => r.huddle || r.huddle_skip).length}번 바로잡았어요.`) : null,
      m.referee?.no_games?.length ? el("p", { class: "muted small" }, `🧑‍⚖️ 노게임(재경기) 신호처럼 보이는 장면이 ${m.referee.no_games.length}번 있어요. '노게임?' 표시된 랠리를 확인해 주세요.`) : null,
      el("p", { class: "muted small" }, "사진을 누르면 그 랠리 영상이 나와요(빨간 동그라미가 서브 공). 득점 팀이 틀렸으면 버튼을 눌러 고치고, 랠리가 아니면 '랠리 아님'을 눌러 주세요."),
      el("ol", { class: "rallies" }, ...items.map((r) => {
        if (r instanceof Node) { k = 0; return r; }     // 세트가 바뀌면 랠리 번호를 1부터
        const s = byId[r.id];
        const ov = overrides[String(r.id)];
        const skip = ov === "skip";
        if (!skip && s && !s.after_end) k++;
        const set = (v) => setWinner(r.id, v);
        const tag = skip ? "랠리 아님" : s?.warmup ? "경기 전" : s?.after_end ? "세트 끝난 뒤" : multi ? `${s?.set}세트 랠리 ${k}` : `랠리 ${k}`;
        tags[r.id] = tag;
        return el("li", { class: `rally ${skip || s?.after_end ? "off" : ""}` },
          el("button", { type: "button", class: "thumb", "aria-label": `${tag} 영상 보기`,
            onclick: () => playRally(r.id) },
            el("img", { src: `api/jobs/${id}/images/rally_${r.id}.jpg`, alt: "", loading: "lazy", width: 120, height: 68,
              onerror: (e) => { e.target.style.visibility = "hidden"; } }),
            canPlay(r.id) ? el("span", { class: "play-badge" }, "▶") : null),
          el("div", { class: "rally-body" },
            el("div", {}, el("b", {}, tag), el("span", { class: "muted small" }, ` ${clock(r.start)} · ${Math.round(r.end - r.start)}초`,
              r.heard?.serve || r.heard?.end ? " · 🔊" : "", r.ref?.agree ? " · 🧑‍⚖️" : ""),
              fitChanged(r.id) ? el("span", { class: "flag" }, "실제 점수에 맞추려고 바꿈 · 확인 필요")
                : r.no_game != null && !ov ? el("span", { class: "flag" }, "노게임? · 확인 필요")
                : r.board_disagree && !ov ? el("span", { class: "flag" }, "🔢 점수판과 판단이 달라요 · 확인 필요")
                : r.no_whistle && !ov ? el("span", { class: "flag" }, "서브 호루라기를 못 들음 · 진짜 랠리인지 확인 필요")
                : r.ref && !r.ref.agree && !ov ? el("span", { class: "flag" }, "주심 신호로 서브 쪽 고침 · 확인 필요")
                : r.sure === false && !ov ? el("span", { class: "flag" }, "확인 필요") : null),
            r.no_game != null && !ov ? el("div", { class: "muted small" }, `🧑‍⚖️ 랠리 뒤 ${clock(r.no_game)}에 주심이 두 팔을 앞으로 내밀었어요. 노게임(재경기)이었다면 '랠리 아님'을 눌러 주세요(공을 받은 것일 수도 있어요).`) : null,
            skip && r.board_none ? el("div", { class: "muted small" }, "🔢 이 랠리 앞뒤로 점수판 숫자가 그대로라 랠리 아님으로 뺐어요. 영상을 보고 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            !skip && r.board_revived ? el("div", { class: "muted small" }, "🔢 랠리 아님으로 봤지만 점수판이 바뀌어 랠리로 넣었어요.") :
            skip && r.huddle_skip ? el("div", { class: "muted small" }, "선수들이 모여 세레모니하는 중에 공을 주고받은 장면이라 랠리 아님으로 뺐어요. 영상을 보고 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.unheard_skip ? el("div", { class: "muted small" }, "이 영상은 주심 호루라기가 잘 들리는데 이 장면은 서브 호루라기 없이 시작해서 랠리 아님으로 뺐어요(코트 옆 공 이동·경기 중단일 때가 많아요). 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.timeout_call ? el("div", { class: "muted small" }, "랠리가 끝나자마자 울린 호루라기 뒤 한참 쉬어서, 작전 타임 신호를 서브로 잘못 들은 장면으로 보고 뺐어요. 경기 랠리가 맞으면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.pre_match ? el("div", { class: "muted small" }, "경기가 시작되기 전(몸풀기·정렬·인사) 장면이라 랠리 아님으로 뺐어요. 경기 랠리가 맞으면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.set_trim ? el("div", { class: "muted small" }, "코트 교대 전에 세트 끝 점수가 먼저 나와서, 이 세트에서 가장 랠리 같지 않은 장면(끝 호루라기 없음·앞 랠리 끝나고 너무 빨리 시작 등)부터 랠리 아님으로 뺐어요. 영상을 보고 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.between ? el("div", { class: "muted small" }, "앞 랠리가 끝난 뒤 공을 주고받는 장면으로 보여 랠리 아님으로 뺐어요. 영상을 보고 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.quiet ? el("div", { class: "muted small" }, "서브 호루라기가 안 들려 랠리 아님으로 뺐어요(공 주고받기·심판 합의 중일 때가 많아요). 진짜 랠리면 '랠리 아님'을 한 번 더 눌러 주세요.") :
            skip && r.whistle_only ? el("div", { class: "muted small" }, "서브·끝 호루라기는 들렸는데 공을 못 봐서 랠리 아님으로 뒀어요. 진짜 랠리면 '랠리 아님'을 한 번 더 누르거나, 득점 순서를 알려 주면 앱이 알아서 넣어요.") :
            !skip && (s?.missed_before || s?.missed_after) ? el("div", { class: "muted small" },
              `📋 앱이 영상에서 못 찾은 득점 ${(s.missed_before || []).length + (s.missed_after || []).length}개를 이 랠리 ${s.missed_before ? "앞" : "뒤"}에 넣었어요(득점 순서대로).`) : null,
            skip ? null : el("div", { class: "muted small" },
              `서브 ${s?.server === "us" ? n.us : n.them}`, s?.winner ? ` → ${s.after[0]}:${s.after[1]}` : " → 득점 팀 모름",
              s?.winner && !s.after_end && pointLabel(s.after, s.target) ? el("b", { class: "pt" }, ` ${pointLabel(s.after, s.target)}`) : null,
              s?.fixed ? " (고침)" : ""),
            el("div", { class: "seg" },
              el("button", { type: "button", class: !skip && s?.winner === "us" ? "on us" : "", onclick: () => set("us") }, `${n.us.slice(0, 6)} 득점`),
              el("button", { type: "button", class: !skip && s?.winner === "them" ? "on them" : "", onclick: () => set("them") }, `${n.them.slice(0, 6)} 득점`),
              el("button", { type: "button", class: skip ? "on" : "", onclick: () => set("skip") }, "랠리 아님")),
            skip ? null : el("button", { type: "button", class: `linkish small ${starts.has(r.id) ? "on" : ""}`,
              onclick: () => toggleStart(r.id) }, starts.has(r.id) ? "🏁 새 세트 시작 (취소하려면 누르기)" : "🏁 여기부터 새 세트")));
      }))].filter(Boolean));

    // 저장 막대
    saveBar.hidden = !dirty();
    const notesOnly = JSON.stringify(overrides) === saved.overrides && (() => {
      const old = JSON.parse(saved.settings || "{}");
      return [...new Set([...Object.keys(old), ...Object.keys(settings)])]
        .every((k) => k === "roster" || k === "receives" || JSON.stringify(old[k] ?? null) === JSON.stringify(settings[k] ?? null));
    })();
    saveBar.replaceChildren(...[
      el("span", {}, notesOnly ? "리시브 기록을 고쳤어요." : "고친 내용이 있어요."),
      notesOnly
        ? el("button", { class: "btn small", type: "button", onclick: (e) => saveMatch(id, settings, overrides, e.target, keepMatch.checked) }, "리시브 기록 저장")
        : body.can_rerender
        ? el("button", { class: "btn small", type: "button", onclick: (e) => saveMatch(id, settings, overrides, e.target, keepMatch.checked) }, "저장하고 영상 다시 만들기")
        : el("button", { class: "btn small", type: "button", onclick: (e) => saveMatch(id, settings, overrides, e.target, keepMatch.checked) }, "점수 저장"),
      body.can_rerender || notesOnly ? null : el("span", { class: "muted small" }, "원본 영상이 서버에서 지워져 영상은 다시 만들 수 없어요."),
      body.can_rerender && !notesOnly ? el("label", { class: "small keep" }, keepMatch,
        " 이 경기 영상을 랠리·점수 분석 정확도를 높이는 데 쓰도록 보관해도 좋아요 (선택, 다른 곳에 공개하지 않아요)") : null,
    ].filter(Boolean));
    rememberMatch(id, { us: n.us, them: n.them, set_no: multi ? null : settings.set_no, final: multi ? won : fin, sets: multi ? sets.length : undefined });
  };

  // 팀 이름·코트 고치기
  const nameInput = (k) => el("input", { type: "text", maxlength: 20, value: settings[k] || "",
    oninput: (e) => { settings[k] = e.target.value.trim() || (k === "us" ? "우리팀" : "상대팀"); paint(); } });
  const setBtn = (v) => el("button", { class: `chip ${settings.set_no === v ? "on" : ""}`, type: "button", "data-n": v,
    onclick: (e) => { settings.set_no = settings.set_no === v ? null : v;
      e.target.parentElement.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", Number(b.dataset.n) === settings.set_no)); paint(); } },
    `${v}세트 (${setTarget(v)}점)`);
  const sideBtn = (s, label) => el("button", { class: `chip ${settings.our_side === s ? "on" : ""}`, type: "button", "data-s": s,
    onclick: (e) => { settings.our_side = s; e.target.parentElement.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.s === s)); paint(); } }, label);
  editCard.append(el("h2", {}, "✏️ 팀 정보 고치기"),
    el("div", { class: "team-row" }, el("label", { class: "field" }, "우리 팀", nameInput("us")), el("span", { class: "vs" }, "vs"),
      el("label", { class: "field" }, "상대 팀", nameInput("them"))),
    el("p", { class: "pick-title" }, "몇 세트예요? (3세트는 15점에 끝나요 · 여러 세트 영상이면 첫 세트 번호)"),
    el("div", { class: "chips" }, setBtn(1), setBtn(2), setBtn(3)),
    el("p", { class: "pick-title" }, "영상에 세트가 몇 개 있나요? (알면 쉬는 시간이 가장 긴 곳으로 세트를 나눠요)"),
    el("div", { class: "chips" }, ...[[null, "모름"], [1, "1개"], [2, "2개"], [3, "3개"]].map(([v, label]) =>
      el("button", { class: `chip ${(settings.sets_total ?? null) === v ? "on" : ""}`, type: "button", "data-t": String(v),
        onclick: (e) => { settings.sets_total = v;
          e.target.parentElement.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.t === String(v))); paint(); } }, label))),
    el("p", { class: "pick-title" }, "우리 팀 코트 (영상 첫 세트 기준)"),
    el("div", { class: "chips" }, sideBtn("near", "카메라 가까운 쪽"), sideBtn("far", "카메라 먼 쪽")),
    el("p", { class: "muted small" }, "코트를 반대로 골랐다면 여기서 바꾸면 모든 점수가 한 번에 뒤집혀요."),
    el("p", { class: "pick-title" }, "세트가 바뀔 때 코트를 바꿨나요? (여러 세트 영상)"),
    el("div", { class: "chips" }, ...[[true, "바꿨어요"], [false, "그대로였어요"]].map(([v, label]) =>
      el("button", { class: `chip ${(settings.swap_sets !== false) === v ? "on" : ""}`, type: "button", "data-w": String(v),
        onclick: (e) => { settings.swap_sets = v;
          e.target.parentElement.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b.dataset.w === String(v))); paint(); } }, label))),
    el("p", { class: "muted small" }, "대회마다 달라요. '실제 점수 알려 주기'에 두 세트 이상 점수를 넣으면 맞는 쪽을 자동으로 골라요."),
    el("button", { class: "btn ghost small", type: "button", onclick: async () => {
      if (!confirm("이 경기 분석을 서버와 이 기기에서 지울까요?")) return;
      const { res } = await api(`api/jobs/${id}`, { method: "DELETE" });
      if (res.ok || res.status === 404) { forgetMatch(id); localDel(`m:${id}`); location.hash = "#/match"; }
    } }, "🗑 이 분석 지우기"));
  paint();
}

function matchFileName(st) {
  const name = `${st.us || "우리팀"}_vs_${st.them || "상대팀"}${st.set_no ? `_${st.set_no}세트` : ""}`;
  return `${name.replace(/[\\/:*?"<>|\s]+/g, "_")}.mp4`;
}

// 큰 영상은 한 번에 받을 수 없어서(호스팅 응답 크기 제한) 8MB씩 나눠 받아 합친 뒤 저장한다
async function downloadVideo(src, filename, button, fallback) {
  const label = button.textContent;
  button.disabled = true;
  try {
    let parts;
    try { parts = await fetchParts(src, button); }
    catch (e) { if (!fallback) throw e; parts = await fetchParts(fallback, button); }   // 직접 주소가 안 되면 앱 주소로
    const url = URL.createObjectURL(new Blob(parts, { type: "video/mp4" }));
    const a = el("a", { href: url, download: filename });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    alert(e.message || "영상을 저장하지 못했어요.");
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

// 큰 영상을 8MB씩 나눠 받는다(한 번에 받으면 중간에서 끊김)
async function fetchParts(src, button) {
  const parts = [];
  let at = 0, total = null;
  while (total === null || at < total) {
    const res = await fetch(src, { headers: { Range: `bytes=${at}-` }, credentials: "same-origin" });
    if (res.status === 200) { parts.push(await res.blob()); break; }       // 작은 영상: 한 번에 다 옴
    if (res.status !== 206) throw new Error(`영상을 받지 못했어요 (${res.status})`);
    const m = /\/(\d+)$/.exec(res.headers.get("Content-Range") || "");
    total = m ? Number(m[1]) : 0;
    const blob = await res.blob();
    if (!blob.size) break;
    parts.push(blob);
    at += blob.size;
    if (total) button.textContent = `⬇️ 받는 중… ${Math.round((at / total) * 100)}%`;
  }
  return parts;
}

async function saveMatch(id, settings, overrides, button, keepVideo = false) {
  button.disabled = true;
  try {
    const { res, body } = await api(`api/jobs/${id}/match`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings, overrides, keep_video: keepVideo }) });
    if (!res.ok) { alert(body.error || body.detail || "저장하지 못했어요."); button.disabled = false; return; }
    app.replaceChildren(fromTemplate("tpl-progress"));
    showJob(id).catch(handleError);
  } catch (e) { button.disabled = false; handleError(e); }
}
