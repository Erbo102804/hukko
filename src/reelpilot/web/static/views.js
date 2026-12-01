// Cabinet sections as tabs (Монтаж / Мои ролики / Идеи / Соцсети) instead of one long page.
// The open tab lives in the URL hash, so reload and the back button keep the place.
(() => {
  const tabs = [...document.querySelectorAll(".views [data-view]")];
  const panels = [...document.querySelectorAll(".view[data-view]")];
  const names = tabs.map((t) => t.dataset.view);

  function show(name, focus = false) {
    if (!names.includes(name)) name = "edit";
    tabs.forEach((t) => {
      const on = t.dataset.view === name;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
      if (on) t.scrollIntoView({ block: "nearest", inline: "nearest" });   // phones: the bar scrolls sideways
    });
    panels.forEach((p) => { p.hidden = p.dataset.view !== name; });
    if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
    if (name === "socials") renderSocials();
    document.dispatchEvent(new CustomEvent("rp:view", { detail: name }));
  }

  // Open the tab that holds an element, then bring the element into view.
  window.rpShow = (id, block = "center") => {
    const el = document.getElementById(id);
    const panel = el?.closest(".view[data-view]");
    if (panel) show(panel.dataset.view);
    el?.scrollIntoView({ behavior: "smooth", block });
    return el;
  };
  window.rpView = show;

  tabs.forEach((t, i) => {
    t.addEventListener("click", () => { show(t.dataset.view); window.scrollTo({ top: 0, behavior: "smooth" }); });
    t.addEventListener("keydown", (e) => {     // arrow keys move between tabs (WAI-ARIA tabs)
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      show(names[(i + (e.key === "ArrowRight" ? 1 : names.length - 1)) % names.length], true);
    });
  });
  window.addEventListener("hashchange", () => show(location.hash.slice(1)));

  // --- Соцсети: connect / disconnect each platform in one place ---
  const box = document.getElementById("socials");
  function renderSocials() {
    if (typeof PLATFORMS === "undefined") return;
    box.innerHTML = Object.entries(PLATFORMS).map(([key, p]) => {
      const acc = (typeof accounts !== "undefined" && accounts[key]) || {};
      let action;
      if (!acc.available) action = `<span class="muted">Скоро</span>`;
      else if (acc.connected) action = `<span class="badge done">Подключён · ${esc(acc.name || "")}</span>
          <button class="btn ghost" type="button" data-social-off="${key}">Отключить</button>`;
      else action = `<a class="btn primary" href="/oauth/${key}/start">${esc(p.connect)}</a>`;
      return `<div class="social-row"><div><b>${esc(p.label)}</b>
          <button class="help-link" type="button" data-help-video="connect-${key}">▶ Как подключить · ${esc(p.howto)}</button></div>
        <div class="row">${action}</div></div>`;
    }).join("");
  }
  box.addEventListener("click", async (e) => {
    const off = e.target.closest("[data-social-off]");
    if (!off) return;
    if (!confirm("Отключить аккаунт? Публиковать туда Hukko больше не сможет, пока не подключите снова.")) return;
    off.disabled = true;
    try {
      await api(`/api/accounts/${off.dataset.socialOff}`, { method: "DELETE" });
      await loadAccounts();
    } catch (err) { alert(err.message); }
    renderSocials();
  });

  // after an OAuth round trip (/app?youtube=connected) land on the Соцсети tab
  const fromOAuth = names.length && /[?&](youtube|instagram|tiktok)=/.test(location.search);
  show(fromOAuth ? "socials" : location.hash.slice(1));
  document.addEventListener("rp:accounts", () => { if (!panels.find((p) => p.dataset.view === "socials").hidden) renderSocials(); });
})();
