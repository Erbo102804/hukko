// Plan cards with a month / year switch, shared by the landing page and the cabinet's "Тарифы" dialog.
// rpPricing(box, { current, buyable, href(plan, period) }) renders into box and keeps the switch working.
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const PERKS = {
    free: ["3 ролика в месяц", "Монтаж без пауз и субтитры", "Формат 9:16"],
    creator: ["30 роликов в месяц", "ИИ-режиссёр: хук, акценты, моушн-графика", "Перебивки со стоков",
      "Публикация в YouTube, Instagram, TikTok", "Идеи и разбор профиля"],
    pro: ["100 роликов в месяц", "Всё из «Креатор»", "Для тех, кто постит каждый день"],
  };
  let plans = null;

  async function load() {
    if (!plans) plans = await fetch("/api/plans").then((r) => r.json());
    return plans;
  }

  function card(p, period, opts) {
    const yearly = period === "year" && p.price_year_usd;
    const price = yearly ? Math.round(p.price_year_usd / 12) : p.price_usd;
    const current = opts.current === p.id;
    // the landing page has no account yet: every plan leads to sign-up, the cabinet knows what is on sale
    const canBuy = !p.price_usd || !opts.buyable || (opts.buyable[p.id] || []).includes(period);
    let action;
    if (current) action = `<span class="btn" aria-disabled="true">Ваш тариф</span>`;
    else if (!p.price_usd) action = opts.current ? "" : `<a class="btn" href="${opts.href(p.id, period)}">Начать бесплатно</a>`;
    else if (canBuy) action = `<a class="btn ${p.id === "creator" ? "primary" : ""}" href="${opts.href(p.id, period)}">Выбрать</a>`;
    else action = `<span class="btn" aria-disabled="true">Скоро</span>`;
    return `<div class="card plan ${p.id === "creator" ? "best" : ""} ${current ? "current" : ""}">
      ${p.id === "creator" ? `<span class="plan-badge">Популярный</span>` : ""}
      <h3>${esc(p.name)}</h3>
      <div class="price">$${price}<small> / мес</small></div>
      <p class="muted plan-bill">${!p.price_usd ? "Навсегда бесплатно"
        : yearly ? `$${p.price_year_usd} раз в год · экономия ${p.year_discount}%` : "Оплата каждый месяц"}</p>
      <ul>${(PERKS[p.id] || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${action}
    </div>`;
  }

  window.rpPricing = async (box, opts) => {
    const list = await load();
    const best = Math.max(...list.map((p) => p.year_discount || 0));
    let period = "year";
    const paint = () => {
      box.innerHTML = `<div class="period-switch" role="radiogroup" aria-label="Период оплаты">
          <button type="button" role="radio" data-period="month" aria-checked="${period === "month"}">Помесячно</button>
          <button type="button" role="radio" data-period="year" aria-checked="${period === "year"}">За год${best ? ` <b>−${best}%</b>` : ""}</button>
        </div>
        <div class="plans">${list.map((p) => card(p, period, opts)).join("")}</div>`;
    };
    box.onclick = (e) => {
      const b = e.target.closest("[data-period]");
      if (b && b.dataset.period !== period) { period = b.dataset.period; paint(); }
    };
    paint();
  };
})();
