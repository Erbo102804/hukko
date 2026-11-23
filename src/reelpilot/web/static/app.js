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
  if (!res.ok) throw Object.assign(new Error(data.detail || "Ошибка сервера"), { status: res.status });
  return data;
}

function showMe(me) {
  $("auth").hidden = true;
  $("main").hidden = false;
  $("account").hidden = false;
  $("usage").innerHTML = `${esc(me.email)} · тариф <b>${esc(me.plan_name)}</b> · осталось <b>${me.left}</b> из ${me.limit}`;
  const next = me.can_upgrade.find((p) => p !== me.plan && (me.plan === "free" || p === "pro"));
  $("upgrade").hidden = !next;
  if (next) $("upgrade").href = `/billing/checkout/${next}`;
}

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
      body: JSON.stringify({ email: $("email").value, password: $("password").value }),
    });
    showMe(me);
    await loadAccounts();
    loadJobs();
  } catch (e) {
    $("authErr").textContent = e.message;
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
$("file").addEventListener("change", () => $("file").files[0] && upload($("file").files[0]));
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => e.dataTransfer.files[0] && upload(e.dataTransfer.files[0]));

function upload(file) {
  $("upErr").textContent = "";
  const form = new FormData();
  form.append("file", file);
  form.append("edit_style", document.querySelector('[name="edit_style"]:checked').value);
  form.append("language", $("lang").value);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/videos");
  $("bar").hidden = false;
  xhr.upload.onprogress = (e) => { if (e.lengthComputable) $("bar").firstElementChild.style.width = `${(e.loaded / e.total) * 100}%`; };
  xhr.onload = () => {
    $("bar").hidden = true;
    $("bar").firstElementChild.style.width = "0";
    $("file").value = "";
    if (xhr.status >= 400) {
      let msg = "Не удалось загрузить";
      try { msg = JSON.parse(xhr.responseText).detail || msg; } catch {}
      $("upErr").textContent = msg;
      return;
    }
    refreshMe();
    loadJobs();
  };
  xhr.onerror = () => { $("bar").hidden = true; $("upErr").textContent = "Сеть недоступна"; };
  xhr.send(form);
}

// --- publishing ---
const PLATFORMS = {
  youtube: { label: "YouTube Shorts", connect: "Подключить YouTube-канал", what: "Канал", site: "YouTube" },
  instagram: { label: "Instagram Reels", connect: "Подключить Instagram", what: "Аккаунт", site: "Instagram" },
  tiktok: { label: "TikTok", connect: "Подключить TikTok", what: "Аккаунт", site: "TikTok" },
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
    html += `<a class="btn" href="/oauth/${key}/start">${p.connect}</a>`;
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
}

function flashFromUrl() {
  const params = new URLSearchParams(location.search);
  for (const [key, p] of Object.entries(PLATFORMS)) {
    const q = params.get(key);
    const msg = { connected: `${p.site} подключён ✓`, denied: `Вы отменили подключение ${p.site}`,
      error: `Не удалось подключить ${p.site}. Проверьте настройки аккаунта и попробуйте ещё раз.` }[q];
    if (msg) $("upErr").textContent = msg;
  }
  if (location.search) history.replaceState(null, "", "/app");
}

// --- jobs ---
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
    body += `<a class="btn" href="/api/videos/${j.id}/file?download=1">Скачать</a>`;
    body += publishBlock(j, r);
    (r.warnings || []).forEach((w) => { body += `<p class="muted">⚠️ ${esc(w)}</p>`; });
  } else if (j.status === "failed") {
    body = `<p class="err">${esc(j.error || "Неизвестная ошибка")}</p>`;
  }
  return `<div class="card job"><div>${media}</div><div>
    <h3>${esc(j.source_name)}</h3>
    <span class="badge">${esc(j.style_name || "Классика")}</span>
    <span class="badge ${j.status}">${STATUS[j.status] || j.status}</span>
    ${body}</div></div>`;
}

async function loadJobs() {
  clearTimeout(pollTimer);
  let jobs;
  try { jobs = await api("/api/videos"); } catch (e) { if (e.status === 401) showAuth(); return; }
  // keep playing videos untouched: only re-render cards whose state changed
  const box = $("jobs");
  const html = jobs.length ? jobs.map(jobCard).join("") : `<p class="muted" style="text-align:center">Здесь появятся ваши ролики</p>`;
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
    if (!confirm(`Отключить ${PLATFORMS[off.dataset.disconnect].site} от ReelPilot?`)) return;
    await api(`/api/accounts/${off.dataset.disconnect}`, { method: "DELETE" });
    await loadAccounts();
    $("jobs").dataset.state = "";
    loadJobs();
  }
});

flashFromUrl();
refreshMe().then(async (ok) => { if (ok) { await loadAccounts(); loadJobs(); } });

const samples = document.querySelectorAll(".style-sample");
for (const sample of samples) {
  const card = sample.closest(".style-card");
  const button = card.querySelector(".sample-toggle");
  const title = card.querySelector("strong").textContent;
  function updateButton() {
    const playing = !sample.paused && !sample.ended;
    button.textContent = playing ? "Ⅱ Пауза" : "▶ Пример";
    button.setAttribute("aria-pressed", String(playing));
    button.setAttribute("aria-label", (playing ? "Приостановить пример: " : "Смотреть пример: ") + title);
  }
  sample.addEventListener("play", updateButton);
  sample.addEventListener("pause", updateButton);
  sample.addEventListener("ended", updateButton);
  button.addEventListener("click", async () => {
    if (!sample.paused) {
      sample.pause();
      return;
    }
    for (const other of samples) if (other !== sample) other.pause();
    try {
      await sample.play();
    } catch {
      button.textContent = "Повторить";
    }
  });
}
