const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const POST_STATUS = { queued: "в очереди", uploading: "загружается…", unknown: "результат не подтверждён", published: "опубликовано", failed: "ошибка" };
const PRIVACY = { public: "Открытый доступ", unlisted: "По ссылке", private: "Только я" };
let accounts = {};
const STATUS = { queued: "В очереди", processing: "Монтируется", done: "Готово", failed: "Ошибка" };
let mode = "signup";
let pollTimer = null;

async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || "Ошибка сервера"),
    { status: res.status, need2fa: res.headers.get("X-Need-2FA") === "1" });
  return data;
}

function showMe(me) {
  $("auth").hidden = true;
  $("main").hidden = false;
  $("account").hidden = false;
  document.dispatchEvent(new Event("rp:ready"));
  api("/api/storyboard").then((f) => {
    $("broll-row").hidden = !f.stock;
    if (f.stock) $("broll-site").textContent = `· видео ${f.stock}`;
  }).catch(() => {});
  $("usage").innerHTML = `${esc(me.email)} · тариф <b>${esc(me.plan_name)}</b> · осталось <b>${me.left}</b> из ${me.limit}`;
  const next = me.can_upgrade.find((p) => p !== me.plan && (me.plan === "free" || p === "pro"));
  $("upgrade").hidden = !next;
  $("upgrade").onclick = () => {
    window.rpPricing($("pricing-box"), { current: me.plan, buyable: me.periods,
      href: (plan, period) => `/billing/checkout/${plan}?period=${period}` });
    $("pricing-dialog").showModal();
  };
}

$("pricing-close").addEventListener("click", () => $("pricing-dialog").close());
$("pricing-dialog").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

function showAuth() {
  $("auth").hidden = false;
  $("main").hidden = true;
  $("account").hidden = true;
}

async function refreshMe() {
  try {
    showMe(await api("/api/me"));
    return true;
  } catch (e) {
    if (e.status === 401) showAuth();
    return false;
  }
}

// --- auth ---
document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    mode = b.dataset.mode;
    document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $("authBtn").textContent = mode === "signup" ? "Создать аккаунт" : "Войти";
    $("password").autocomplete = mode === "signup" ? "new-password" : "current-password";
    $("birth-row").hidden = mode !== "signup";
    $("birth").required = mode === "signup";
    $("code-row").hidden = true;
    $("code").value = "";
    $("authErr").textContent = "";
  })
);

$("authForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("authErr").textContent = "";
  $("authBtn").disabled = true;
  try {
    const me = await api(`/api/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("email").value, password: $("password").value,
        ...(mode === "signup" ? { birth_date: $("birth").value } : { code: $("code").value.trim() || null }) }),
    });
    $("code-row").hidden = true;
    $("code").value = "";
    showMe(me);
    await loadAccounts();
    loadJobs();
  } catch (e) {
    $("authErr").textContent = e.message;
    if (e.need2fa) { $("code-row").hidden = false; $("code").focus(); }
  } finally {
    $("authBtn").disabled = false;
  }
});

$("logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  clearTimeout(pollTimer);
  $("jobs").innerHTML = "";
  showAuth();
});

// --- upload ---
const drop = $("drop");
drop.addEventListener("click", (event) => {
  if (event.target !== $("file")) $("file").click();
});
drop.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    $("file").click();
  }
});
$("file").addEventListener("change", () => {
  const files = [...$("file").files];
  report("pick", files);
  if (!files.length) $("upErr").textContent = "Телефон не передал файлы. Если вы в Instagram — откройте сайт в Safari (⋯ → «Открыть в браузере»).";
  pick(files);
  $("file").value = "";
});

// What the phone actually handed over (count, types, sizes, browser) — no file contents, no names.
function report(kind, files = [], extra = {}) {
  try {
    navigator.sendBeacon?.("/api/client-report", new Blob([JSON.stringify({ kind, ...extra,
      files: files.slice(0, 20).map((f) => ({ type: f.type, size: f.size, ext: (f.name.match(/\.\w+$/) || [""])[0] })),
      ua: navigator.userAgent.slice(0, 300) })], { type: "application/json" }));
  } catch {}
}
window.addEventListener("error", (e) => report("js-error", [], { message: String(e.message).slice(0, 300) }));
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => pick([...e.dataTransfer.files]));

// Several clips (takes, angles) are joined into one reel in the order the creator sets.
const MAX_PARTS = 10;
let parts = [];

function pick(files) {
  const videos = files.filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi|3gp|hevc)$/i.test(f.name));
  if (files.length && videos.length < files.length) {
    $("upErr").textContent = videos.length
      ? `Фото пропущены — беру только видео (${videos.length} из ${files.length}).`
      : "Это не видео. Выберите видеофайлы (MP4, MOV).";
  }
  files = videos;
  if (!files.length) return;
  if (!parts.length && files.length === 1) { upload(files); return; }
  // in the order they were shot: IMG_1319 before IMG_1320 (then by file date); arrows can change it
  files.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }) || a.lastModified - b.lastModified);
  parts = [...parts, ...files].slice(0, MAX_PARTS);
  renderParts();
}

function renderParts() {
  $("parts").hidden = parts.length === 0;
  const mb = (b) => `${(b / 1048576).toFixed(1)} МБ`;
  $("parts-list").innerHTML = parts.map((f, i) => `<li>
    <span>${esc(f.name)} <span class="muted">· ${mb(f.size)}</span></span>
    <span class="part-tools">
      <button type="button" class="icon-btn" data-move="${i}:-1" ${i === 0 ? "disabled" : ""} aria-label="Выше">↑</button>
      <button type="button" class="icon-btn" data-move="${i}:1" ${i === parts.length - 1 ? "disabled" : ""} aria-label="Ниже">↓</button>
      <button type="button" class="icon-btn" data-remove="${i}" aria-label="Убрать">✕</button>
    </span></li>`).join("");
  $("parts-go").textContent = `Склеить ${parts.length} ${parts.length < 5 ? "файла" : "файлов"} и смонтировать`;
  $("parts-go").disabled = parts.length < 1;
  $("parts-add").hidden = parts.length >= MAX_PARTS;
}

$("parts-list").addEventListener("click", (e) => {
  const mv = e.target.closest("[data-move]");
  const rm = e.target.closest("[data-remove]");
  if (mv) {
    const [i, d] = mv.dataset.move.split(":").map(Number);
    [parts[i], parts[i + d]] = [parts[i + d], parts[i]];
  } else if (rm) {
    parts.splice(+rm.dataset.remove, 1);
  } else return;
  renderParts();
});
$("parts-add").addEventListener("click", () => $("file").click());
$("parts-cancel").addEventListener("click", () => { parts = []; renderParts(); });
$("parts-go").addEventListener("click", () => { upload(parts); parts = []; renderParts(); });

// Files go up in 16 MB pieces: proxies (Cloudflare) refuse bodies over 100 MB, and a dropped
// connection only costs the current piece.
function uploadName(f) {
  if (/\.\w{2,4}$/.test(f.name)) return f.name;
  return `${f.name || "video"}${/quicktime/.test(f.type) ? ".mov" : ".mp4"}`;   // iOS sometimes drops the extension
}

async function sendFile(f, onBytes) {
  const s = await api("/api/uploads", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: uploadName(f), size: f.size }) });
  let offset = 0, failures = 0;
  while (offset < f.size) {
    const end = Math.min(f.size, offset + s.piece);
    let res;
    try {
      res = await fetch(`/api/uploads/${s.id}?offset=${offset}`, { method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/octet-stream" }, body: f.slice(offset, end) });
    } catch {
      if (++failures > 4) throw new Error("Связь прервалась — проверьте интернет и попробуйте ещё раз");
      await new Promise((r) => setTimeout(r, 1500 * failures));
      continue;
    }
    if (res.status === 409) {        // the server has a different amount: continue from there
      const d = await res.json().catch(() => ({}));
      offset = JSON.parse(d.detail || "{}").offset ?? offset;
      continue;
    }
    if (res.status >= 499) {         // dropped on the way (proxy, flaky network): send the piece again
      if (++failures > 6) throw new Error(`Связь со стороны сервера обрывается (код ${res.status}) — попробуйте ещё раз`);
      await new Promise((r) => setTimeout(r, 1000 * failures));
      continue;
    }
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.detail || `Не удалось загрузить (код ${res.status})`);
    }
    offset = end; failures = 0;
    onBytes(offset);
  }
  return s.id;
}

async function upload(files) {
  $("upErr").textContent = "";
  const total = files.reduce((a, f) => a + f.size, 0) || 1;
  let before = 0;
  const show = (done, label) => {
    $("bar").firstElementChild.style.width = `${(done / total) * 100}%`;
    $("upErr").textContent = label;
  };
  $("bar").hidden = false;
  try {
    const ids = [];
    for (const [i, f] of files.entries()) {
      const label = files.length > 1 ? `Загружаю ${i + 1} из ${files.length}…` : "Загружаю видео…";
      ids.push(await sendFile(f, (sent) => show(before + sent, label)));
      before += f.size;
    }
    show(total, "Отправляю на монтаж…");
    const form = new FormData();
    form.append("uploads", JSON.stringify(ids));
    form.append("edit_style", document.querySelector('[name="edit_style"]:checked')?.value || "classic");
    form.append("language", $("lang").value);
    form.append("broll", $("broll").checked ? "true" : "false");
    form.append("broll_hints", window.rpBrollHints || "");
    await api("/api/videos", { method: "POST", body: form });
    $("upErr").textContent = "";
    refreshMe();
    loadJobs();
    window.rpView?.("videos");      // watch it being edited in «Мои ролики»
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch (e) {
    $("upErr").textContent = e.message || "Не удалось загрузить";
  } finally {
    $("bar").hidden = true;
    $("bar").firstElementChild.style.width = "0";
    $("file").value = "";
  }
}

// Instagram / Facebook in-app browsers often hang when picking several videos on iPhone.
(() => {
  if (!/Instagram|FBAN|FBAV|FB_IAB|Line\/|TikTok|musical_ly/i.test(navigator.userAgent)) return;
  const note = document.createElement("p");
  note.className = "note inapp";
  note.innerHTML = "Вы открыли Hukko внутри приложения (Instagram, TikTok). Видео отсюда может не загрузиться — " +
    "нажмите <b>⋯</b> вверху справа → <b>«Открыть в браузере»</b> (Safari или Chrome).";
  $("drop").before(note);
})();

// --- publishing ---
const PLATFORMS = {
  youtube: { label: "YouTube Shorts", connect: "Подключить YouTube-канал", what: "Канал", site: "YouTube", howto: "40 с" },
  instagram: { label: "Instagram Reels", connect: "Подключить Instagram", what: "Аккаунт", site: "Instagram", howto: "47 с" },
  tiktok: { label: "TikTok", connect: "Подключить TikTok", what: "Аккаунт", site: "TikTok", howto: "34 с" },
};

function platformForm(key, j, r, post) {
  const acc = accounts[key];
  const caption = r.hook ? `${r.hook.caption}\n\n${r.hook.hashtags.map((t) => `#${t}`).join(" ")}` : "";
  const retry = post ? `<p class="err">Прошлая попытка: ${esc(post.error || "ошибка")}</p>` : "";
  let fields = "";
  if (key === "tiktok") {
    return `<details data-tiktok-form data-job="${j.id}" data-seconds="${r.output_seconds}">
      <summary>Настроить публикацию</summary>
      ${retry}<div class="tiktok-settings"></div>
      <textarea hidden name="preset">${esc(caption)}</textarea>
      <p><a href="#" data-disconnect="tiktok">Отключить TikTok</a></p>
    </details>`;
  }
  if (key === "youtube") {
    const firstLine = r.hook ? r.hook.caption.split("\n")[0] : j.source_name.replace(/\.[^.]+$/, "");
    fields = `<label>Название (до 100 символов)</label><input name="title" maxlength="100" value="${esc(firstLine.slice(0, 100))}">
      <label>Описание</label><textarea name="description" rows="3">${esc(caption)}</textarea>
      <label>Доступ</label><select name="privacy">${Object.entries(PRIVACY).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>`;
  } else {
    fields = `<label>Подпись (до 2200 символов, до 30 хэштегов)</label><textarea name="description" rows="4" maxlength="2200">${esc(caption)}</textarea>
      <label class="check"><input type="checkbox" name="share_to_feed" checked> Показать и в ленте профиля</label>`;
  }
  return `<div class="publish" data-job="${j.id}" data-platform="${key}">${retry}${fields}
    <div class="row" style="margin-top:12px"><button class="btn primary" data-publish="${j.id}" data-platform="${key}">Опубликовать в ${PLATFORMS[key].label}</button>
    <span class="muted" style="font-size:13px">${PLATFORMS[key].what}: ${esc(acc.name)} · <a href="#" data-disconnect="${key}">отключить</a></span></div>
  </div>`;
}

function platformSection(key, j, r) {
  const p = PLATFORMS[key];
  const acc = accounts[key] || {};
  const post = (j.posts || []).filter((x) => x.platform === key).pop();
  let html = `<p style="margin:14px 0 6px"><b>${p.label}</b></p>`;
  if (post && post.status !== "failed") {
    html += `<p><span class="badge ${post.status === "published" ? "done" : ""}">${POST_STATUS[post.status]}</span>` +
      (post.url ? ` <a href="${esc(post.url)}" target="_blank" rel="noopener">Открыть в ${p.site} ↗</a>` : "") + `</p>`;
    if (post.status === "unknown") html += `<p class="muted">${esc(post.error)}</p>`;
  } else if (!acc.available) {
    html += `<p class="muted">Публикация ещё не настроена на сервере.</p>`;
  } else if (!acc.connected) {
    html += `<div class="connect-row"><a class="btn" href="/oauth/${key}/start">${p.connect}</a>
      <button class="help-link" type="button" data-help-video="connect-${key}">▶ Как подключить ${p.site} · ${p.howto}</button></div>`;
  } else {
    html += platformForm(key, j, r, post);
  }
  return html;
}

function publishBlock(j, r) {
  return `<p style="margin:18px 0 0;font-size:17px"><b>Куда публикуем?</b></p>` +
    Object.keys(PLATFORMS).map((k) => platformSection(k, j, r)).join("");
}

async function loadAccounts() {
  try { accounts = await api("/api/accounts"); } catch {}
  document.dispatchEvent(new Event("rp:accounts"));
}

function flashFromUrl() {
  const params = new URLSearchParams(location.search);
  for (const [key, p] of Object.entries(PLATFORMS)) {
    const q = params.get(key);
    const msg = { connected: `${p.site} подключён ✓`, denied: `Вы отменили подключение ${p.site}`,
      error: `Не удалось подключить ${p.site}. Проверьте настройки аккаунта и попробуйте ещё раз.` }[q];
    if (msg) $("upErr").textContent = msg;
  }
  if (params.get("paid")) {   // Paddle redirects here; the plan switches when its webhook lands
    $("upErr").textContent = "Оплата прошла ✓ Тариф обновится в течение минуты.";
    setTimeout(refreshMe, 8000);
  }
  if (location.search) history.replaceState(null, "", "/app" + location.hash);
}

// --- jobs ---
// The final check a senior editor would do: score, what works, what to fix (with timestamps).
function reviewBlock(rv) {
  if (!rv) return "";
  const cls = rv.score >= 8 ? "good" : rv.score >= 6 ? "ok" : "bad";
  const good = rv.good.map((g) => `<li>✓ ${esc(g)}</li>`).join("");
  const issues = rv.issues.map((i) => `<li><b>${fmt(i.at)}</b> — ${esc(i.problem)}<br><span class="muted">→ ${esc(i.fix)}</span></li>`).join("");
  return `<details class="review ${cls}"><summary>Проверка монтажа: <b>${rv.score}/10</b> · ${esc(rv.verdict)}</summary>
    ${good ? `<ul class="review-good">${good}</ul>` : ""}${issues ? `<ul class="review-issues">${issues}</ul>` : ""}</details>`;
}

function fmt(sec) { return `${Number(sec).toFixed(1)} с`; }

function jobCard(j) {
  const r = j.result;
  const media = j.status === "done"
    ? `<video src="/api/videos/${j.id}/file" controls playsinline preload="metadata"></video>`
    : `<div class="ph">${j.status === "failed" ? "Не получилось" : `<span><span class="spin"></span><br><br>${esc(j.stage || "Ждёт очереди")}</span>`}</div>`;
  let body = "";
  if (j.status === "done" && r) {
    const tags = r.hook ? r.hook.hashtags.map((t) => `#${t}`).join(" ") : "";
    const caption = r.hook ? `${r.hook.caption}\n\n${tags}` : "";
    body += `<p class="muted">${fmt(r.source_seconds)} → ${fmt(r.output_seconds)} · вырезано пауз: ${r.cuts}</p>`;
    if (caption) body += `<div class="caption">${esc(caption)}</div><button class="btn" data-copy="${esc(caption)}">Скопировать подпись</button> `;
    body += `<a class="btn" href="/api/videos/${j.id}/file?download=1" data-downloaded>Скачать</a>`;
    body += ` <button class="btn ghost" type="button" data-reedit="${j.id}" title="Смонтировать этот же ролик заново — бесплатно">↻ Перемонтировать</button>`;
    body += reviewBlock(r.review);
    body += publishBlock(j, r);
    (r.warnings || []).forEach((w) => { body += `<p class="muted">⚠️ ${esc(w)}</p>`; });
  } else if (j.status === "failed") {
    body = `<p class="err">${esc(j.error || "Неизвестная ошибка")}</p>`;
  }
  const del = ["done", "failed"].includes(j.status)
    ? `<button class="btn ghost danger" type="button" data-delete="${j.id}" aria-label="Удалить ролик ${esc(j.source_name)}">Удалить</button>` : "";
  return `<div class="card job"><div>${media}</div><div>
    <div class="job-head"><h3>${esc(j.source_name)}</h3>${del}</div>
    <span class="badge">${esc(j.style_name || "Классика")}</span>
    <span class="badge ${j.status}">${STATUS[j.status] || j.status}</span>
    ${body}</div></div>`;
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-reedit]");
  if (!b) return;
  if (!confirm("Смонтировать этот ролик заново с последними улучшениями? Это бесплатно, текущая версия заменится.")) return;
  b.disabled = true;
  try {
    await api(`/api/videos/${b.dataset.reedit}/reedit`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    loadJobs();
  } catch (err) { b.disabled = false; alert(err.message); }
});

async function loadJobs() {
  clearTimeout(pollTimer);
  let jobs;
  try { jobs = await api("/api/videos"); } catch (e) { if (e.status === 401) showAuth(); return; }
  // keep playing videos untouched: only re-render cards whose state changed
  const box = $("jobs");
  const html = jobs.length ? jobs.map(jobCard).join("") : "";
  $("jobs-empty").hidden = jobs.length > 0;
  const working = jobs.filter((j) => j.status === "queued" || j.status === "processing").length;
  $("videos-count").textContent = jobs.length ? (working ? `· ${working} в работе` : `· ${jobs.length}`) : "";
  if (box.dataset.state !== JSON.stringify(jobs)) {
    box.innerHTML = html;
    box.dataset.state = JSON.stringify(jobs);
  }
  const busy = (s) => s === "queued" || s === "processing" || s === "uploading";
  if (jobs.some((j) => busy(j.status) || (j.posts || []).some((p) => busy(p.status)))) {
    pollTimer = setTimeout(loadJobs, 3000);
  }
}

$("jobs").addEventListener("toggle", async (event) => {
  const panel = event.target;
  if (!panel.matches("[data-tiktok-form]") || !panel.open) return;
  const host = panel.querySelector(".tiktok-settings");
  host.textContent = "Проверяем настройки TikTok…";
  try {
    const creator = await api("/api/accounts/tiktok/creator");
    if (!Object.keys(creator.privacy).length) throw Error("TikTok сейчас не разрешает публикацию для этого аккаунта.");
    if (!(Number(panel.dataset.seconds) <= creator.max_seconds)) {
      throw Error(`Для этого аккаунта TikTok допускает видео до ${creator.max_seconds} с.`);
    }
    const interactions = { comment: "Комментарии", duet: "Дуэты", stitch: "Сшивание" };
    host.innerHTML = `<div class="publish" data-job="${panel.dataset.job}" data-platform="tiktok">
      <p>Аккаунт: <b>${esc(creator.name)}</b></p>
      <label>Подпись<textarea name="description" rows="4" maxlength="2200">${esc(panel.querySelector('[name=preset]').value)}</textarea></label>
      <label>Видимость<select name="privacy"><option value="">Выберите видимость</option>
      ${Object.entries(creator.privacy).map(([key, name]) => `<option value="${esc(key)}">${esc(name)}</option>`).join("")}</select></label>
      ${Object.entries(interactions).map(([key, name]) => `<label class="check"><input type="checkbox" name="${key}" ${creator.disabled.includes(key) ? "disabled" : ""}> ${name}</label>`).join("")}
      <label class="check"><input type="checkbox" name="commercial"> Коммерческий контент</label>
      <div class="commercial-options" hidden>
        <label class="check"><input type="checkbox" name="brand_organic_toggle"> Мой бренд</label>
        <label class="check"><input type="checkbox" name="brand_content_toggle"> Платное партнёрство</label>
        <p class="muted" data-disclosure></p>
      </div>
      <p class="muted">После отправки TikTok может обрабатывать видео несколько минут.</p>
      <label class="check"><input type="checkbox" name="tiktok_consent"> Я подтверждаю отправку ролика и принимаю условия TikTok.</label>
      <p><a href="https://www.tiktok.com/legal/page/global/music-usage-confirmation/en" target="_blank" rel="noopener">Условия использования музыки</a>
      <a data-brand-policy hidden href="https://www.tiktok.com/legal/page/global/bc-policy/en" target="_blank" rel="noopener"> · Правила брендированного контента</a></p>
      <button class="btn primary" disabled data-publish="${panel.dataset.job}" data-platform="tiktok">Опубликовать в TikTok</button>
    </div>`;
    const update = () => {
      const field = (name) => host.querySelector(`[name=${name}]`);
      const commercial = field("commercial").checked;
      const privacy = field("privacy").value;
      const own = field("brand_organic_toggle");
      const paid = field("brand_content_toggle");
      own.disabled = !commercial;
      paid.disabled = !commercial || Boolean(privacy && !["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS"].includes(privacy));
      if (paid.disabled) paid.checked = false;
      host.querySelector(".commercial-options").hidden = !commercial;
      host.querySelector("[data-disclosure]").textContent = paid.checked ? "Метка «Платное партнёрство»" :
        own.checked ? "Метка «Реклама»" : "Партнёрство доступно для открытой публикации или друзей.";
      host.querySelector("[data-brand-policy]").hidden = !paid.checked;
      host.querySelector("[data-publish]").disabled = !privacy || !field("tiktok_consent").checked ||
        (commercial && !own.checked && !paid.checked);
    };
    host.onchange = update;
    update();
  } catch (err) {
    host.textContent = err.message;
  }
}, true);

$("jobs").addEventListener("click", async (e) => {
  const del = e.target.closest("[data-delete]");
  if (del) {
    if (!confirm("Удалить ролик? Видео и исходник сотрутся с сервера, восстановить нельзя. Уже опубликованные посты в соцсетях останутся.")) return;
    del.disabled = true;
    try {
      await api(`/api/videos/${del.dataset.delete}`, { method: "DELETE" });
      del.closest(".job")?.remove();
    } catch (err) {
      del.disabled = false;
      $("upErr").textContent = err.message;
    }
    return;
  }
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    await navigator.clipboard.writeText(copy.dataset.copy);
    copy.textContent = "Скопировано ✓";
    return;
  }
  const pub = e.target.closest("[data-publish]");
  if (pub) {
    const key = pub.dataset.platform;
    const box = document.querySelector(`.publish[data-job="${pub.dataset.publish}"][data-platform="${key}"]`);
    const field = (n) => box.querySelector(`[name=${n}]`);
    const body = { platform: key, description: field("description").value };
    if (key === "youtube") Object.assign(body, { title: field("title").value, privacy: field("privacy").value });
    else if (key === "tiktok") {
      body.privacy = field("privacy").value;
      for (const name of ["tiktok_consent", "comment", "duet", "stitch", "brand_content_toggle", "brand_organic_toggle"]) {
        body[name] = field(name).checked && !field(name).disabled;
      }
    }
    else body.share_to_feed = field("share_to_feed").checked;
    pub.disabled = true;
    try {
      await api(`/api/videos/${pub.dataset.publish}/publish`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      loadJobs();
    } catch (err) {
      pub.disabled = false;
      pub.textContent = err.message;
    }
    return;
  }
  const off = e.target.closest("[data-disconnect]");
  if (off) {
    e.preventDefault();
    if (!confirm(`Отключить ${PLATFORMS[off.dataset.disconnect].site} от Hukko?`)) return;
    await api(`/api/accounts/${off.dataset.disconnect}`, { method: "DELETE" });
    await loadAccounts();
    $("jobs").dataset.state = "";
    loadJobs();
  }
});

flashFromUrl();
refreshMe().then(async (ok) => { if (ok) { await loadAccounts(); loadJobs(); } });

mountStyleCarousel(document.getElementById("style-carousel"), { selectable: true });

$("delete-me").addEventListener("click", async () => {
  if (!confirm("Удалить аккаунт навсегда? Все ваши видео, ролики и подключённые соцсети будут стёрты без возможности восстановления.")) return;
  try {
    await api("/api/me", { method: "DELETE" });
    location.href = "/";
  } catch (e) {
    alert(e.message);
  }
});
