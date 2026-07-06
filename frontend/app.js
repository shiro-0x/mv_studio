/* AI素材自動MV編集システム — フロントエンド */
"use strict";

const PRESET_TAGS = ["静か", "盛り上がり", "背景", "人物アップ", "ダンス", "夜", "抽象映像"];
const RESOLUTIONS = {
  "16:9": ["1920x1080", "1280x720", "3840x2160"],
  "9:16": ["1080x1920", "720x1280"],
  "1:1": ["1080x1080", "720x720"],
};

// 編集スタイルごとのフェード秒数(/api/styles から取得してキャッシュ)
let STYLE_FADE_SECONDS = {};

let projectId = null;
let pollTimer = null;
let lastQuality = null;

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

function showError(msg) {
  const el = $("error-message");
  el.textContent = msg;
  el.classList.remove("hidden");
}
function clearError() { $("error-message").classList.add("hidden"); }

/* ---------------- プロジェクト ---------------- */

async function initProject() {
  const saved = localStorage.getItem("mv_project_id");
  if (saved) {
    try {
      const p = await api(`/api/projects/${saved}`);
      projectId = p.id;
      renderProject(p);
      return;
    } catch (_) { /* 消えていたら新規作成 */ }
  }
  await newProject();
}

async function newProject() {
  const p = await api("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "" }),
  });
  projectId = p.id;
  localStorage.setItem("mv_project_id", p.id);
  renderProject(p);
}

function renderProject(p) {
  $("project-label").textContent = `${p.name} (${p.id})`;
  if (p.music) {
    showMusicInfo(p.music.filename, p.music.duration, p.music.analysis?.sections, p.music.analysis?.bpm);
  } else {
    $("music-info").classList.add("hidden");
  }
  renderAssets(p.assets || []);
  const s = p.settings || {};
  if (s.style) $("style-select").value = s.style;
  if (s.aspect) $("aspect-select").value = s.aspect;
  updateResolutionOptions();
  if (s.resolution) $("resolution-select").value = s.resolution;
  if (s.fps) $("fps-select").value = String(s.fps);
  applyTransitionUI(s);
}

/* ---------------- 楽曲 ---------------- */

function showMusicInfo(filename, duration, sections, bpm) {
  const mm = Math.floor(duration / 60);
  const ss = Math.round(duration % 60).toString().padStart(2, "0");
  let html = `✅ <strong>${filename}</strong> — ${mm}:${ss} (${duration.toFixed(1)}秒)`;
  if (bpm) html += ` / BPM ${bpm}`;
  if (sections && sections.length) {
    const parts = sections.map((s) => `${s.type}(${Math.round(s.start)}s〜)`).join(" → ");
    html += `<br><span style="color:var(--muted);font-size:0.8rem">構成: ${parts}</span>`;
  }
  const el = $("music-info");
  el.innerHTML = html;
  el.classList.remove("hidden");
}

async function uploadMusic(file) {
  clearError();
  const fd = new FormData();
  fd.append("file", file);
  $("music-drop").querySelector("p").textContent = "アップロード・解析中…";
  try {
    const r = await api(`/api/projects/${projectId}/music`, { method: "POST", body: fd });
    showMusicInfo(r.filename, r.duration, r.sections, r.bpm);
  } catch (e) {
    showError(`楽曲アップロードに失敗しました: ${e.message}`);
  } finally {
    $("music-drop").querySelector("p").textContent = "ここにドラッグ&ドロップ、またはクリックして選択";
  }
}

/* ---------------- 素材 ---------------- */

async function uploadAssets(files) {
  clearError();
  const fd = new FormData();
  [...files].forEach((f) => fd.append("files", f));
  $("assets-drop").querySelector("p").textContent = `アップロード中… (${files.length}件)`;
  try {
    const r = await api(`/api/projects/${projectId}/assets`, { method: "POST", body: fd });
    if (r.errors && r.errors.length) showError(r.errors.join(" / "));
    const p = await api(`/api/projects/${projectId}`);
    renderAssets(p.assets);
  } catch (e) {
    showError(`素材アップロードに失敗しました: ${e.message}`);
  } finally {
    $("assets-drop").querySelector("p").textContent = "複数ファイルをまとめてドロップできます";
  }
}

function renderAssets(assets) {
  const grid = $("assets-grid");
  grid.innerHTML = "";
  assets.forEach((a) => {
    const card = document.createElement("div");
    card.className = "asset";

    const img = a.thumb
      ? `<img src="${a.thumb}" alt="">`
      : `<div class="noimg">${a.kind === "image" ? "🖼" : "🎞"}</div>`;
    const dur = a.kind === "video" ? `${a.duration.toFixed(1)}s` : "画像";

    card.innerHTML = `
      ${img}
      <div class="body">
        <div class="name" title="${a.filename}">${a.filename}</div>
        <div class="meta">
          <span>${dur} / ${a.width}x${a.height}</span>
          <button class="del">削除</button>
        </div>
        <div class="tags"></div>
      </div>`;

    card.querySelector(".del").addEventListener("click", async () => {
      await api(`/api/projects/${projectId}/assets/${a.id}`, { method: "DELETE" });
      card.remove();
    });

    const tagsEl = card.querySelector(".tags");
    PRESET_TAGS.forEach((t) => {
      const chip = document.createElement("span");
      const active = (a.tags || []).includes(t);
      chip.className = "tag" + (active ? "" : " off");
      chip.textContent = t;
      chip.addEventListener("click", async () => {
        const cur = new Set(a.tags || []);
        cur.has(t) ? cur.delete(t) : cur.add(t);
        a.tags = [...cur];
        chip.classList.toggle("off");
        await api(`/api/projects/${projectId}/assets/${a.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tags: a.tags }),
        });
      });
      tagsEl.appendChild(chip);
    });

    grid.appendChild(card);
  });
}

/* ---------------- 設定 ---------------- */

async function loadStyles() {
  const styles = await api("/api/styles");
  const sel = $("style-select");
  sel.innerHTML = "";
  styles.forEach((s) => {
    const opt = document.createElement("option");
    opt.value = s.key;
    opt.textContent = s.label;
    sel.appendChild(opt);
    STYLE_FADE_SECONDS[s.key] = s.fade_seconds ?? 0.0;
  });
  updateAutoFadeHint();
}

function updateResolutionOptions() {
  const aspect = $("aspect-select").value;
  const sel = $("resolution-select");
  sel.innerHTML = "";
  (RESOLUTIONS[aspect] || []).forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r;
    opt.textContent = r;
    sel.appendChild(opt);
  });
}

async function pushSettings() {
  const mode = currentTransitionMode();
  const body = {
    style: $("style-select").value,
    aspect: $("aspect-select").value,
    resolution: $("resolution-select").value,
    fps: parseInt($("fps-select").value, 10),
    transition_mode: mode,
  };
  if (mode === "custom") {
    body.transition_seconds = parseFloat($("transition-seconds").value);
  }
  await api(`/api/projects/${projectId}/settings`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/* ---------------- トランジション(xfade) ---------------- */

function currentTransitionMode() {
  const r = document.querySelector('input[name="transition-mode"]:checked');
  return r ? r.value : "auto";
}

function updateAutoFadeHint() {
  const style = $("style-select").value;
  const sec = STYLE_FADE_SECONDS[style] ?? 0.0;
  const label = sec > 0 ? `${sec.toFixed(1)}秒` : "フェードなし";
  $("transition-auto-hint").textContent = `→ ${style}: ${label}`;
}

function applyTransitionUI(settings) {
  const mode = settings.transition_mode || "auto";
  const r = document.querySelector(`input[name="transition-mode"][value="${mode}"]`);
  if (r) r.checked = true;
  const sec = settings.transition_seconds;
  if (typeof sec === "number") {
    $("transition-seconds").value = String(sec);
  }
  // custom のときだけ数値入力を有効化
  $("transition-seconds").disabled = mode !== "custom";
  updateAutoFadeHint();
}

/* ---------------- 生成 ---------------- */

async function generate(quality) {
  clearError();
  $("result-area").classList.add("hidden");
  try {
    await pushSettings();
    await api(`/api/projects/${projectId}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quality }),
    });
    lastQuality = quality;
    setGenerating(true);
    pollTimer = setInterval(pollJob, 1000);
  } catch (e) {
    showError(e.message);
  }
}

function setGenerating(on) {
  $("preview-btn").disabled = on;
  $("final-btn").disabled = on;
  $("progress-area").classList.toggle("hidden", !on);
}

async function pollJob() {
  try {
    const job = await api(`/api/projects/${projectId}/job`);
    $("progress-fill").style.width = `${Math.round(job.progress * 100)}%`;
    $("progress-message").textContent = job.message || "";
    if (job.status === "done") {
      clearInterval(pollTimer);
      setGenerating(false);
      showResult();
    } else if (job.status === "error") {
      clearInterval(pollTimer);
      setGenerating(false);
      showError(`生成に失敗しました: ${job.error}`);
    }
  } catch (e) {
    clearInterval(pollTimer);
    setGenerating(false);
    showError(e.message);
  }
}

async function showResult() {
  const url = `/api/projects/${projectId}/output/${lastQuality}.mp4?t=${Date.now()}`;
  $("result-video").src = url;
  $("download-link").href = url;
  $("result-area").classList.remove("hidden");
  try {
    const tl = await api(`/api/projects/${projectId}/timeline`);
    $("timeline-json").textContent = JSON.stringify(tl, null, 2);
  } catch (_) {}
}

/* ---------------- イベント ---------------- */

function bindDropzone(zoneId, inputId, handler) {
  const zone = $(zoneId);
  const input = $(inputId);
  zone.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    if (input.files.length) handler(input.files);
    input.value = "";
  });
  ["dragover", "dragenter"].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("dragover"); }));
  zone.addEventListener("drop", (e) => {
    if (e.dataTransfer.files.length) handler(e.dataTransfer.files);
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  await loadStyles();
  updateResolutionOptions();
  await initProject();

  bindDropzone("music-drop", "music-input", (files) => uploadMusic(files[0]));
  bindDropzone("assets-drop", "assets-input", (files) => uploadAssets(files));

  $("aspect-select").addEventListener("change", updateResolutionOptions);
  $("style-select").addEventListener("change", updateAutoFadeHint);
  document.querySelectorAll('input[name="transition-mode"]').forEach((r) => {
    r.addEventListener("change", () => {
      $("transition-seconds").disabled = currentTransitionMode() !== "custom";
    });
  });
  $("preview-btn").addEventListener("click", () => generate("preview"));
  $("final-btn").addEventListener("click", () => generate("final"));
  $("timeline-btn").addEventListener("click", () =>
    $("timeline-json").classList.toggle("hidden"));
  $("new-project-btn").addEventListener("click", async () => {
    localStorage.removeItem("mv_project_id");
    await newProject();
    $("result-area").classList.add("hidden");
    clearError();
  });

  // 生成中にページを再読み込みした場合もジョブ表示を復元する
  const job = await api(`/api/projects/${projectId}/job`).catch(() => null);
  if (job && job.status === "running") {
    lastQuality = job.kind;
    setGenerating(true);
    pollTimer = setInterval(pollJob, 1000);
  }
});
