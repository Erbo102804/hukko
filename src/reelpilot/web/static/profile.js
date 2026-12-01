// "Профиль": score the connected Instagram / YouTube profile out of 100 and show ready-to-paste fixes.
(() => {
  const $ = (id) => document.getElementById(id);
  const pick = $("audit-pick"), find = $("audit-find"), input = $("audit-channel"), suggest = $("audit-suggest");
  const status = $("audit-status"), result = $("audit-result");
  const when = new Intl.DateTimeFormat("ru", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  const fmt = new Intl.NumberFormat("ru");
  const LABEL = { instagram: "Instagram", youtube: "YouTube" };
  let state = null, current = "instagram", picked = null, timer = null, found = [], started = false;

  const grade = (s) => (s >= 80 ? "good" : s >= 55 ? "ok" : "bad");

  // Where the creator pastes a field by hand (the platform does not let services edit it)
  const EDIT_URL = {
    instagram: () => "https://www.instagram.com/accounts/edit/",
    youtube: (a) => `https://studio.youtube.com/channel/${encodeURIComponent(a.channel_id || "")}/editing/profile`,
  };

  function copyButton(text) {
    return `<button class="btn ghost small" type="button" data-copy="${esc(text)}">Скопировать</button>`;
  }

  // YouTube description/keywords on the connected channel: applied by Hukko itself.
  // Everything else: copy + open the platform's own edit page.
  function actions(a, text, field, index) {
    const auto = a.platform === "youtube" && state.youtube && a.channel_id && (field === "bio" || field === "keywords");
    if (auto) {
      const attrs = field === "bio" ? `data-apply-bio="${index}"` : `data-apply-keywords="1"`;
      return `<button class="btn primary small" type="button" ${attrs}>Применить на канал</button>`;
    }
    return `<button class="btn small" type="button" data-copy="${esc(text)}" data-open="${esc(EDIT_URL[a.platform](a))}">Скопировать и открыть ${LABEL[a.platform]}</button>`;
  }

  function render(a, created) {
    const parts = a.parts.map((p) => `<li class="audit-part ${p.status}">
        <div class="audit-part-head"><b>${esc(p.name)}</b><span>${p.score} / ${p.max}</span></div>
        <div class="bar" aria-hidden="true"><i style="width:${Math.round((p.score / p.max) * 100)}%"></i></div>
        <p>${esc(p.finding)}</p>${p.fix ? `<p class="fix">→ ${esc(p.fix)}</p>` : ""}</li>`).join("");
    const options = (title, items, field) => items.length ? `<h3>${title}</h3><ul class="rewrites">${items.map((t, i) =>
      `<li><pre>${esc(t)}</pre><div class="rewrite-actions">${actions(a, t, field, i)}${copyButton(t)}</div></li>`).join("")}</ul>` : "";
    const cur = a.current || {};
    const before = cur.bio || cur.description;
    result.innerHTML = `<div class="audit-head">
        <div class="score-ring ${grade(a.score)}" role="img" aria-label="Оценка ${a.score} из 100"><b>${a.score}</b><small>из 100</small></div>
        <div><h3>${esc(LABEL[a.platform])} · ${esc(a.account || "")}</h3><p>${esc(a.verdict)}</p>
          ${a.quick_wins.length ? `<ol class="quick-wins">${a.quick_wins.map((q) => `<li>${esc(q)}</li>`).join("")}</ol>` : ""}</div>
      </div>
      <div class="audit-grid">
        <section><h3>Разбор по пунктам</h3><ul class="audit-parts">${parts}</ul></section>
        <section class="audit-rewrites">
          ${before ? `<h3>Сейчас</h3><pre class="muted">${esc(before)}</pre>` : ""}
          ${a.platform === "youtube" && !state.youtube ? `<p class="note">Подключите этот канал во вкладке «Соцсети» — и Hukko сам поставит новое описание и ключевые слова.</p>` : ""}
          ${a.platform === "instagram" ? `<p class="note">Instagram не разрешает сервисам менять профиль. Нажмите «Скопировать и открыть» — текст уже в буфере, останется вставить.</p>` : ""}
          ${options(a.platform === "youtube" ? "Название канала" : "Имя профиля", a.names, "name")}
          ${options(a.platform === "youtube" ? "Описание канала" : "Описание (bio)", a.bios, "bio")}
          ${(a.keywords || []).length ? options("Ключевые слова канала", [a.keywords.join(", ")], "keywords") : ""}
          ${a.cta ? options("Призыв к действию", [a.cta], "cta") : ""}
        </section>
      </div>
      <p class="muted small">Разбор от ${when.format(created * 1000)}</p>`;
  }

  function renderPick() {
    pick.innerHTML = ["instagram", "youtube"].map((p) => {
      const name = state[p];
      const sub = name ? esc(name) : p === "youtube" && state.youtube_search ? "найти канал" : "не подключён";
      return `<button type="button" class="btn source-btn ${p === current ? "on" : ""}" data-platform="${p}"
          aria-pressed="${p === current}">${LABEL[p]} <small>${sub}</small></button>`;
    }).join("") + `<button class="btn primary" type="button" id="audit-run">Разобрать профиль</button>`;
    find.hidden = !(current === "youtube" && !state.youtube && state.youtube_search);
    const last = state.latest[current];
    if (last) { render(last.data, last.created_at); status.textContent = ""; }
    else {
      result.innerHTML = "";
      status.textContent = current === "instagram" && !state.instagram
        ? "Подключите Instagram во вкладке «Соцсети», чтобы разобрать профиль."
        : "Нажмите «Разобрать профиль» — это займёт до минуты.";
    }
  }

  async function run() {
    const btn = $("audit-run");
    if (current === "instagram" && !state.instagram) { window.rpView("socials"); return; }
    if (current === "youtube" && !state.youtube && !picked) { status.textContent = "Найдите свой канал по названию."; input.focus(); return; }
    btn.disabled = true;
    status.textContent = `Смотрю ${LABEL[current]} глазами нового зрителя… Это займёт до минуты.`;
    try {
      const r = await api("/api/profile", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ platform: current, channel: picked?.id || "" }) });
      state.latest[current] = r;
      render(r.data, r.created_at);
      status.textContent = "";
    } catch (e) { status.textContent = e.message; }
    finally { btn.disabled = false; }
  }

  pick.addEventListener("click", (e) => {
    if (e.target.closest("#audit-run")) return run();
    const b = e.target.closest("[data-platform]");
    if (b) { current = b.dataset.platform; renderPick(); }
  });
  result.addEventListener("click", async (e) => {
    const apply = e.target.closest("[data-apply-bio],[data-apply-keywords]");
    if (apply) {
      const bio = apply.dataset.applyBio;
      const what = bio !== undefined ? "это описание" : "эти ключевые слова";
      if (!confirm(`Поставить ${what} на ваш YouTube-канал? Текущее будет заменено.`)) return;
      apply.disabled = true;
      try {
        await api("/api/profile/apply", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ platform: "youtube", bio: bio !== undefined ? +bio : null, keywords: bio === undefined }) });
        apply.textContent = "Применено на канале ✓";
      } catch (err) { apply.disabled = false; status.textContent = err.message; }
      return;
    }
    const b = e.target.closest("[data-copy]");
    if (!b) return;
    const label = b.textContent;
    // copy first: opening a tab takes the focus away, and the clipboard needs a focused page
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Скопировано ✓"; }
    catch { b.textContent = "Не удалось скопировать"; }
    if (b.dataset.open) {
      const win = window.open(b.dataset.open, "_blank");   // "noopener" would make this always null
      if (win) win.opener = null;
      else status.textContent = "Текст скопирован. Откройте настройки профиля в приложении и вставьте его.";
    }
    setTimeout(() => { b.textContent = label; }, 1800);
  });

  // channel search (YouTube not connected)
  function close() { suggest.hidden = true; input.setAttribute("aria-expanded", "false"); }
  input.addEventListener("input", () => {
    picked = null; clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) return close();
    timer = setTimeout(async () => {
      try {
        found = await api(`/api/strategy/channels?q=${encodeURIComponent(q)}`);
        suggest.innerHTML = found.length ? found.map((c, i) => `<li role="option" data-i="${i}">
            ${c.thumb ? `<img src="${esc(c.thumb)}" alt="">` : ""}<span>${esc(c.title)}<small>${esc(c.handle)} · ${fmt.format(c.subscribers)} подписчиков</small></span></li>`).join("")
          : `<li aria-disabled="true">Ничего не найдено</li>`;
        suggest.hidden = false; input.setAttribute("aria-expanded", "true");
      } catch (err) { status.textContent = err.message; }
    }, 400);
  });
  suggest.addEventListener("mousedown", (e) => {
    const li = e.target.closest("[data-i]");
    if (!li) return;
    e.preventDefault();
    picked = found[+li.dataset.i]; input.value = picked.title; close();
    status.textContent = `Выбран канал «${picked.title}». Нажмите «Разобрать профиль».`;
  });
  input.addEventListener("blur", () => setTimeout(close, 150));

  async function load() {
    try {
      state = await api("/api/profile");
      if (!state.available) { status.textContent = "Разбор профиля включится, когда на сервере подключат Claude."; return; }
      if (!state.instagram && (state.youtube || state.latest.youtube)) current = "youtube";
      renderPick();
    } catch (e) { status.textContent = e.message; }
  }
  document.addEventListener("rp:view", (e) => { if (e.detail === "profile" && !started) { started = true; load(); } });
  document.addEventListener("rp:accounts", () => { if (started) load(); });
})();
