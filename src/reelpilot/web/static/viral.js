// "What to film today": Shorts that are taking off in the user's niche + an AI breakdown.
(() => {
  const $ = (id) => document.getElementById(id);
  const niche = $("viral-niche"), region = $("viral-region"), custom = $("viral-q");
  const status = $("viral-status"), list = $("viral-list"), refresh = $("viral-refresh");
  const store = {
    get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  };
  const num = new Intl.NumberFormat("ru", { notation: "compact", maximumFractionDigits: 1 });
  const time = new Intl.DateTimeFormat("ru", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  let options = null, styles = {}, started = false, request = 0, ready = false, loadedOnce = false;

  // tabs
  document.querySelectorAll(".ideas-tabs [data-tab]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".ideas-tabs [data-tab]").forEach((x) => {
      x.classList.toggle("on", x === b);
      x.setAttribute("aria-selected", String(x === b));
    });
    document.querySelectorAll("#ideas [role=tabpanel]").forEach((p) => { p.hidden = p.id !== `${b.dataset.tab}-pane`; });
    document.dispatchEvent(new CustomEvent("rp:tab", { detail: b.dataset.tab }));
  }));

  function ago(hours) {
    return hours < 24 ? `${Math.round(hours)} ч назад` : `${Math.round(hours / 24)} дн назад`;
  }

  function card(c, fresh) {
    const a = c.analysis;
    const style = a && styles[a.style];
    const breakdown = a ? `<dl>
        ${a.format ? `<div><dt>Формат</dt><dd>${esc(a.format)}</dd></div>` : ""}
        <div><dt>Хук</dt><dd>${esc(a.hook)}</dd></div>
        <div><dt>Почему зашло</dt><dd>${esc(a.why)}</dd></div>
        <div><dt>Как снять своё</dt><dd><span class="first-line">«${esc(a.first_line)}»</span>
          <ol>${a.beats.map((b) => `<li>${esc(b)}</li>`).join("")}</ol></dd></div>
      </dl>
      <div class="viral-actions">
        <button class="btn primary" type="button" data-shoot="${esc(c.id)}">Снять такое же${style ? ` · стиль «${esc(style.name)}»` : ""}</button>
        <a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">Смотреть оригинал ↗</a>
      </div>` : `<div class="viral-actions"><a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">Смотреть оригинал ↗</a></div>`;
    return `<article class="viral">
      <a class="viral-thumb" href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">
        <img src="${esc(c.thumbnail)}" alt="" loading="lazy">${fresh ? `<span class="viral-badge">Новое</span>` : ""}</a>
      <div>
        <h3>${esc(c.title)}</h3>
        <p class="viral-meta">${esc(c.channel)} · ${num.format(c.views)} просмотров · <b>в ${c.ratio}× больше обычного</b> · ${ago(c.hours)} · ${c.seconds} с</p>
        ${breakdown}
      </div>
    </article>`;
  }

  let current = [];
  async function load() {
    loadedOnce = true;
    const n = ++request;
    store.set("rp_viral", { niche: niche.value, region: region.value, q: custom.value });
    status.textContent = "Ищем ролики, которые взлетают прямо сейчас…";
    list.replaceChildren();
    refresh.disabled = true;
    try {
      const qs = new URLSearchParams({ niche: niche.value, region: region.value, q: custom.value.trim() });
      const data = await api("/api/viral?" + qs);
      if (n !== request) return;
      current = data.items;
      const seen = new Set(store.get("rp_viral_seen") || []);
      status.textContent = (data.stale ? "Последние сохранённые данные от " : "Обновлено ") + time.format(data.updated * 1000) +
        (data.items.length ? "" : " · Подходящих роликов пока нет, попробуйте другую нишу") +
        (data.warning ? " · " + data.warning : "") +
        (!data.ai && data.items.length ? " · Разбор ИИ появится, когда на сервере подключат Claude" : "");
      list.innerHTML = data.items.map((c) => card(c, seen.size > 0 && !seen.has(c.id))).join("");
      store.set("rp_viral_seen", [...new Set([...seen, ...data.items.map((c) => c.id)])].slice(-300));
    } catch (e) {
      if (n === request) status.textContent = e.message;
    } finally {
      if (n === request) refresh.disabled = false;
    }
  }

  // "Film it": pick the suggested style and show the script above the upload box
  // "Снять это": pick the style, show the plan at once, then ask for a storyboard with stock cutaways.
  let boardRun = 0;
  window.rpShoot = async (label, plan) => {
    const input = document.querySelector(`[name="edit_style"][value="${plan.style}"]`);
    if (input) {
      input.checked = true;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      input.closest(".reel")?.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    }
    const tip = $("shoot-tip");
    const run = ++boardRun;
    window.rpBrollHints = "";
    tip.innerHTML = `<b>Ваш сценарий ${esc(label)}</b><br>Начните с: «${esc(plan.first_line)}»
      <ol>${plan.beats.map((b) => `<li>${esc(b)}</li>`).join("")}</ol>
      <p class="muted" id="board-status">Расписываю по кадрам и подбираю перебивки…</p>`;
    tip.hidden = false;
    (window.rpShow ? window.rpShow("shoot-tip", "start") : $("drop").scrollIntoView({ behavior: "smooth", block: "center" }));
    try {
      const board = await api("/api/storyboard", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: label.replace(/[«»]/g, "").slice(0, 200), first_line: plan.first_line || "",
          beats: (plan.beats || []).slice(0, 8), format: plan.format || "" }) });
      if (run !== boardRun) return;
      let at = 0;
      const shots = board.shots.map((s) => {
        const from = at;
        at += s.seconds;
        const stock = s.previews.map((p) => `<figure>
            <video src="${esc(p.video)}" poster="${esc(p.image)}" muted loop playsinline preload="none"
                   onmouseenter="this.play().catch(()=>{})" onmouseleave="this.pause()"></video>
            <figcaption><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.author || p.site)}</a></figcaption></figure>`).join("");
        return `<div class="shot"><div class="shot-time">${Math.round(from)}–${Math.round(at)} с</div><div>
          <p class="shot-say">«${esc(s.say)}»</p>
          ${s.on_screen ? `<span class="shot-text">${esc(s.on_screen)}</span>` : ""}
          ${s.cutaway ? `<p class="muted">Перебивка: ${esc(s.cutaway)}</p>` : ""}
          ${stock ? `<div class="stock-row">${stock}</div>` : ""}</div></div>`;
      }).join("");
      window.rpBrollHints = board.shots.map((s) => s.query).filter(Boolean).join(";");
      const site = { Pixabay: "https://pixabay.com", Pexels: "https://www.pexels.com" }[board.stock];
      const credit = board.stock ? `<p class="muted">Видео перебивок: <a href="${site}" target="_blank" rel="noopener">${esc(board.stock)}</a>.
        Говорите на камеру по кадрам — при монтаже я сам вставлю перебивки.</p>` : "";
      tip.innerHTML = `<b>Раскадровка: ${esc(board.title || label)}</b>
        <div class="board">${shots}</div>
        ${board.tips.length ? `<p><b>Как снять</b></p><ul>${board.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}
        ${credit}<p>Снимите на телефон и загрузите сюда.</p>`;
    } catch (e) {
      if (run !== boardRun) return;
      const st = document.getElementById("board-status");
      if (st) st.textContent = `Раскадровку сделать не получилось: ${e.message}. Снимайте по пунктам выше.`;
    }
  };

  list.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-shoot]");
    if (!btn) return;
    const c = current.find((x) => x.id === btn.dataset.shoot);
    if (!c || !c.analysis) return;
    window.rpShoot(`по мотивам «${c.title}»`, c.analysis);
  });

  refresh.addEventListener("click", load);
  niche.addEventListener("change", load);
  region.addEventListener("change", load);
  custom.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); load(); } });

  document.addEventListener("rp:ready", async () => {
    if (started) return;
    started = true;
    try {
      [options, styles] = await Promise.all([
        api("/api/viral/options"),
        fetch("/api/styles").then((r) => r.json()).then((l) => Object.fromEntries(l.map((s) => [s.id, s]))),
      ]);
    } catch {
      status.textContent = "Не удалось загрузить настройки трендов";
      return;
    }
    niche.innerHTML = options.niches.map((n) => `<option value="${n.id}">${esc(n.name)}</option>`).join("");
    const saved = store.get("rp_viral");
    if (saved) {
      if (options.niches.some((n) => n.id === saved.niche)) niche.value = saved.niche;
      if (options.regions.includes(saved.region)) region.value = saved.region;
      custom.value = saved.q || "";
    }
    if (!options.available) {
      status.textContent = "Анализ вирусных роликов включится, когда на сервере зададут ключ YouTube Data API. Пока откройте вкладку «Поисковые запросы».";
      refresh.disabled = true;
      return;
    }
    ready = true;
    if (!$("viral-pane").hidden) load();
  });
  // load only when the tab is opened: saves YouTube quota and Claude calls
  document.addEventListener("rp:tab", (e) => { if (e.detail === "viral" && ready && !loadedOnce) load(); });
})();
