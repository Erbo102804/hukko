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
  window.rpShoot = (label, plan) => {
    const input = document.querySelector(`[name="edit_style"][value="${plan.style}"]`);
    if (input) {
      input.checked = true;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      input.closest(".reel")?.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    }
    const tip = $("shoot-tip");
    tip.innerHTML = `<b>Ваш сценарий ${esc(label)}</b><br>Начните с: «${esc(plan.first_line)}»
      <ol>${plan.beats.map((b) => `<li>${esc(b)}</li>`).join("")}</ol>Снимите на телефон и загрузите сюда.`;
    tip.hidden = false;
    $("drop").scrollIntoView({ behavior: "smooth", block: "center" });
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
