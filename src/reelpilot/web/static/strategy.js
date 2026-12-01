// "My ideas": the creator's content profile and 10 ideas built on what already works for them.
// Connected YouTube / Instagram are analysed automatically; an unconnected channel is found by name.
(() => {
  const $ = (id) => document.getElementById(id);
  const input = $("mine-channel"), find = $("mine-find"), suggest = $("mine-suggest");
  const niche = $("mine-niche"), run = $("mine-run"), sources = $("mine-sources");
  const status = $("mine-status"), result = $("mine-result");
  const when = new Intl.DateTimeFormat("ru", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  const fmt = new Intl.NumberFormat("ru");
  let ideas = [], started = false, picked = null, timer = null, found = [], active = -1;

  const list = (items) => `<ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;

  function renderSources(st, accounts) {
    const src = [];
    const one = (key, label, name) => {
      if (name) return `<button type="button" class="source on" data-source="${key}" title="Проанализировать только ${label}">${label} · ${esc(name)}</button>`;
      if (accounts?.[key]?.available) return `<span class="source">${label} · <a href="/oauth/${key}/start">подключить</a></span>`;
      return "";
    };
    src.push(one("youtube", "YouTube", st.connected));
    src.push(one("instagram", "Instagram", st.instagram));
    if (st.reels) src.push(`<button type="button" class="source on" data-source="reelpilot" title="Проанализировать только ролики Hukko">Hukko · ${st.reels} роликов</button>`);
    sources.innerHTML = src.filter(Boolean).join("");
    find.hidden = !!st.connected || !st.youtube;   // connected channel: nothing to type
  }

  function render(s) {
    const d = s.data, p = d.profile;
    ideas = d.ideas;
    const from = [
      d.channel ? `YouTube «${d.channel.title}» (${d.channel.videos})${d.channel.analytics ? " с удержанием и аудиторией" : ""}` : "",
      d.instagram ? `Instagram @${d.instagram.username} (${d.instagram.posts})${d.instagram.insights ? " с охватом и сохранениями" : ""}` : "",
      d.reels ? `${d.reels} роликов Hukko` : "",
    ].filter(Boolean).join(" · ");
    status.textContent = `Анализ от ${when.format(s.created_at * 1000)} · ${from}` +
      ((d.notes || []).length ? ` · ${d.notes.join("; ")}` : "");
    const ideasHtml = `<div class="idea-list">${ideas.map((i, n) => `<article class="idea">
        <div class="idea-num">${n + 1}</div>
        <div><h4>${esc(i.title)}</h4><p class="muted">${esc(i.format)} · ${esc(i.why)}</p>
          <p class="first-line">«${esc(i.first_line)}»</p>
          <ol>${i.beats.map((b) => `<li>${esc(b)}</li>`).join("")}</ol>
          <button class="btn primary" type="button" data-idea="${n}">Снять это</button></div>
      </article>`).join("")}</div>`;
    const panes = [
      ["ideas", `💡 10 идей`, ideasHtml],
      ["profile", "👤 Профиль", `<section class="strategy-card"><p>${esc(p.summary)}</p>
          <p class="chips">${p.topics.map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</p>
          <p class="muted"><b>Тон:</b> ${esc(p.tone)}</p><p class="muted"><b>Форматы:</b> ${esc(p.formats.join(", "))}</p>
          <p class="muted"><b>Аудитория:</b> ${esc(p.audience)}</p></section>`],
      ["works", "📈 Что заходит", `<section class="strategy-card">${d.works.map((w) => `<p><b>${esc(w.pattern)}</b><br><span class="muted">${esc(w.evidence)}</span></p>`).join("")}</section>`],
      ["change", "🛠 Что поменять", `<section class="strategy-card"><h3>Что поменять</h3>${list(d.stop)}<h3>Пробелы — чего ждёт аудитория</h3>${list(d.gaps)}</section>`],
    ];
    result.innerHTML = `<div class="subtabs" role="tablist" aria-label="Результат анализа">
        ${panes.map(([k, label], i) => `<button type="button" role="tab" data-pane="${k}" aria-selected="${i === 0}">${label}</button>`).join("")}
      </div>
      ${panes.map(([k, , html], i) => `<div class="subpane" data-pane="${k}" role="tabpanel" ${i ? "hidden" : ""}>${html}</div>`).join("")}`;
  }

  // --- channel search (only when YouTube is not connected) ---
  function close() { suggest.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }
  function choose(c) {
    picked = c;
    input.value = c.title;
    close();
    status.textContent = `Выбран канал «${c.title}». Нажмите «Проанализировать мой контент».`;
  }
  function paint() {
    suggest.innerHTML = found.length
      ? found.map((c, i) => `<li role="option" id="sg-${i}" aria-selected="${i === active}" data-i="${i}">
          ${c.thumb ? `<img src="${esc(c.thumb)}" alt="">` : ""}
          <span>${esc(c.title)}<small>${esc(c.handle)} · ${fmt.format(c.subscribers)} подписчиков</small></span></li>`).join("")
      : `<li aria-disabled="true">Ничего не найдено</li>`;
    suggest.hidden = false;
    input.setAttribute("aria-expanded", "true");
    input.setAttribute("aria-activedescendant", active >= 0 ? `sg-${active}` : "");
  }
  input.addEventListener("input", () => {
    picked = null;
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) return close();
    timer = setTimeout(async () => {
      try {
        found = await api(`/api/strategy/channels?q=${encodeURIComponent(q)}`);
        active = -1;
        if (input.value.trim() === q) paint();
      } catch (e) { status.textContent = e.message; }
    }, 400);
  });
  input.addEventListener("keydown", (e) => {
    if (suggest.hidden || !found.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + found.length) % found.length;
      paint();
    } else if (e.key === "Enter" && active >= 0) { e.preventDefault(); choose(found[active]); }
    else if (e.key === "Escape") close();
  });
  suggest.addEventListener("mousedown", (e) => {
    const li = e.target.closest("[data-i]");
    if (li) { e.preventDefault(); choose(found[+li.dataset.i]); }
  });
  input.addEventListener("blur", () => setTimeout(close, 150));

  result.addEventListener("click", (e) => {
    const tab = e.target.closest(".subtabs [data-pane]");
    if (tab) {
      result.querySelectorAll(".subtabs [data-pane]").forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      result.querySelectorAll(".subpane").forEach((p) => { p.hidden = p.dataset.pane !== tab.dataset.pane; });
      return;
    }
    const b = e.target.closest("[data-idea]");
    if (b) window.rpShoot(`«${ideas[+b.dataset.idea].title}»`, ideas[+b.dataset.idea]);
  });

  async function analyse(only = []) {
    const names = { youtube: "YouTube", instagram: "Instagram", reelpilot: "ролики Hukko" };
    run.disabled = true;
    sources.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    status.textContent = `Изучаю ${only.length ? names[only[0]] : "ваш контент"} и придумываю идеи… Это займёт до минуты.`;
    try {
      const s = await api("/api/strategy", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel: find.hidden ? "" : (picked?.id || ""), niche: niche.value, sources: only }) });
      render(s);
      document.dispatchEvent(new Event("rp:strategy"));
    } catch (e) {
      status.textContent = e.message;
    } finally {
      run.disabled = false;
      sources.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    }
  }
  run.addEventListener("click", () => analyse());
  sources.addEventListener("click", (e) => {
    const b = e.target.closest("[data-source]");
    if (b) analyse([b.dataset.source]);
  });

  document.addEventListener("rp:ready", async () => {
    if (started) return;
    started = true;
    try {
      const [st, opts, accounts] = await Promise.all([api("/api/strategy"), api("/api/viral/options"),
        api("/api/accounts").catch(() => null)]);
      niche.insertAdjacentHTML("beforeend", opts.niches.map((n) => `<option value="${n.id}">${esc(n.name)}</option>`).join(""));
      renderSources(st, accounts);
      if (st.latest) {
        niche.value = st.latest.niche || "";
        render(st.latest);
      } else if (!st.available) {
        status.textContent = "Анализ контента включится, когда на сервере подключат Claude.";
        run.disabled = true;
      } else if (st.connected || st.instagram) {
        status.textContent = "Нажмите «Проанализировать» — я изучу подключённые аккаунты.";
      } else {
        status.textContent = "Подключите YouTube или Instagram — или найдите свой канал по названию.";
      }
    } catch (e) {
      status.textContent = e.message;
    }
  });
})();
