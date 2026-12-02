// "First steps": a checklist that walks a new creator through the cabinet, ticking itself off.
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("onboarding");
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch {} },
  };
  let facts = { style: false, uploaded: false, done: false, downloaded: false, social: false, ideas: false };

  const STEPS = [
    { key: "style", title: "Выберите стиль монтажа", text: "Листайте живые примеры и нажмите на тот, что нравится. Стиль можно менять для каждого видео.", go: "upload-card", label: "К стилям" },
    { key: "uploaded", title: "Загрузите своё видео", text: "Снятое на телефон, до 3 минут, где вы говорите в камеру. Перетащите файл или нажмите на поле загрузки.", go: "drop", label: "Загрузить" },
    { key: "done", title: "Получите готовый ролик", text: "Через 1–3 минуты: паузы и оговорки вырезаны, субтитры, наезды камеры и хук в начале. Посмотрите и скачайте.", go: "library", label: "Мои ролики" },
    { key: "social", title: "Подключите соцсеть (по желанию)", text: "В карточке готового ролика нажмите «Подключить» — и публикуйте в YouTube, Instagram или TikTok одной кнопкой.", video: "connect-socials", label: "▶ Как подключить", optional: true },
    { key: "ideas", title: "Узнайте, что снимать дальше", text: "Во вкладке «Мои идеи» ИИ изучит ваши ролики и предложит 10 идей со сценариями.", go: "ideas", label: "Мои идеи", tab: "mine" },
  ];

  function highlight(id, tab) {
    if (tab) document.querySelector(`.ideas-tabs [data-tab="${tab}"]`)?.click();
    const el = window.rpShow ? window.rpShow(id) : $(id);
    if (!el) return;
    if (!window.rpShow) el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.remove("pulse");
    void el.offsetWidth;
    el.classList.add("pulse");
  }

  function render() {
    if (store.get("rp_onb_hidden") === "1") { box.hidden = true; return; }
    const required = STEPS.filter((s) => !s.optional);
    const doneCount = required.filter((s) => facts[s.key]).length;
    box.hidden = false;
    $("onb-progress").textContent = doneCount === required.length
      ? "Готово! Вы прошли все шаги — дальше просто снимайте и загружайте."
      : `Выполнено ${doneCount} из ${required.length}`;
    $("onb-bar").style.width = `${(doneCount / required.length) * 100}%`;
    $("onb-steps").innerHTML = STEPS.map((s, i) => `<li class="${facts[s.key] ? "ok" : ""}">
      <span class="onb-mark" aria-hidden="true">${facts[s.key] ? "✓" : i + 1}</span>
      <div><b>${esc(s.title)}</b><p class="muted">${esc(s.text)}</p></div>
      ${facts[s.key] ? "" : `<button class="btn" type="button" data-go="${i}">${esc(s.label)}</button>`}
    </li>`).join("");
  }

  async function refresh() {
    try {
      const [jobs, accounts, strategy] = await Promise.all([
        api("/api/videos"), api("/api/accounts"), api("/api/strategy").catch(() => ({})),
      ]);
      facts = {
        style: !!store.get("rp_style") || jobs.length > 0,
        uploaded: jobs.length > 0,
        done: jobs.some((j) => j.status === "done"),
        social: Object.values(accounts).some((a) => a.connected),
        ideas: !!(strategy && strategy.latest),
      };
      render();
    } catch {}
  }

  $("onb-steps").addEventListener("click", (e) => {
    const b = e.target.closest("[data-go]");
    if (!b) return;
    const s = STEPS[+b.dataset.go];
    if (s.video) window.rpShowVideo(s.video);
    else highlight(s.go, s.tab);
  });
  $("onb-hide").addEventListener("click", () => { store.set("rp_onb_hidden", "1"); box.hidden = true; });
  $("onb-video-btn").addEventListener("click", () => {
    const wrap = $("onb-video");
    wrap.hidden = !wrap.hidden;
    const v = wrap.querySelector("video");
    if (!wrap.hidden) v.play().catch(() => {}); else v.pause();
  });

  const TUTORIAL_V = "20261202";   // bump when the tutorial videos are re-rendered (busts the CDN cache)
  // video tutorials open in a dialog: rpShowVideo("connect-socials") plays /static/tutorial/connect-socials.mp4
  const dialog = document.createElement("dialog");
  dialog.className = "video-dialog";
  dialog.innerHTML = `<button type="button" class="video-close" aria-label="Закрыть">✕</button><video controls playsinline></video>`;
  document.body.append(dialog);
  const player = dialog.querySelector("video");
  window.rpShowVideo = (name) => {
    if (!/^[a-z-]+$/.test(name)) return;
    player.src = `/static/tutorial/${name}.mp4?v=${TUTORIAL_V}`;
    player.poster = `/static/tutorial/${name}.webp?v=${TUTORIAL_V}`;
    dialog.showModal();
    player.play().catch(() => {});
  };
  dialog.querySelector(".video-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => player.pause());
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-help-video]");
    if (b) window.rpShowVideo(b.dataset.helpVideo);
  });

  // tick steps off as the creator works
  document.addEventListener("rp:ready", refresh);
  document.addEventListener("change", (e) => { if (e.target.name === "edit_style") { facts.style = true; render(); } });
  document.addEventListener("rp:style", () => { facts.style = true; render(); });
  const jobsBox = $("jobs");
  if (jobsBox) new MutationObserver(() => refresh()).observe(jobsBox, { childList: true });
  document.addEventListener("rp:strategy", refresh);
})();
