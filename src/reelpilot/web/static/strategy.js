// "My ideas": the creator's content profile and 10 ideas built on what already works for them.
(() => {
  const $ = (id) => document.getElementById(id);
  const channel = $("mine-channel"), niche = $("mine-niche"), run = $("mine-run");
  const status = $("mine-status"), result = $("mine-result");
  const when = new Intl.DateTimeFormat("ru", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  let state = null, ideas = [], started = false;

  const list = (items) => `<ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;

  function render(s) {
    const d = s.data, p = d.profile;
    ideas = d.ideas;
    const source = [d.reels ? `${d.reels} роликов из ReelPilot` : "", d.channel ? `${d.channel.videos} роликов канала «${d.channel.title}»` : ""]
      .filter(Boolean).join(" и ");
    status.textContent = `Анализ от ${when.format(s.created_at * 1000)} · по ${source}`;
    result.innerHTML = `
      <div class="strategy-grid">
        <section class="strategy-card wide"><h3>Ваш профиль</h3><p>${esc(p.summary)}</p>
          <p class="chips">${p.topics.map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</p>
          <p class="muted">Тон: ${esc(p.tone)} · Форматы: ${esc(p.formats.join(", "))} · Аудитория: ${esc(p.audience)}</p></section>
        <section class="strategy-card"><h3>Что заходит</h3>${d.works.map((w) => `<p><b>${esc(w.pattern)}</b><br><span class="muted">${esc(w.evidence)}</span></p>`).join("")}</section>
        <section class="strategy-card"><h3>Что поменять</h3>${list(d.stop)}<h3>Пробелы</h3>${list(d.gaps)}</section>
      </div>
      <h3 class="ideas-title">10 идей на эту неделю</h3>
      <div class="idea-list">${ideas.map((i, n) => `<article class="idea">
        <div class="idea-num">${n + 1}</div>
        <div><h4>${esc(i.title)}</h4><p class="muted">${esc(i.format)} · ${esc(i.why)}</p>
          <p class="first-line">«${esc(i.first_line)}»</p>
          <ol>${i.beats.map((b) => `<li>${esc(b)}</li>`).join("")}</ol>
          <button class="btn primary" type="button" data-idea="${n}">Снять это</button></div>
      </article>`).join("")}</div>`;
  }

  result.addEventListener("click", (e) => {
    const b = e.target.closest("[data-idea]");
    if (b) window.rpShoot(`«${ideas[+b.dataset.idea].title}»`, ideas[+b.dataset.idea]);
  });

  run.addEventListener("click", async () => {
    run.disabled = true;
    status.textContent = "Изучаю ваши ролики и придумываю идеи… Это займёт до минуты.";
    try {
      const s = await api("/api/strategy", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel: channel.value.trim(), niche: niche.value }) });
      render(s);
      document.dispatchEvent(new Event("rp:strategy"));
    } catch (e) {
      status.textContent = e.message;
    } finally {
      run.disabled = false;
    }
  });

  document.addEventListener("rp:ready", async () => {
    if (started) return;
    started = true;
    try {
      const [st, opts] = await Promise.all([api("/api/strategy"), api("/api/viral/options")]);
      state = st;
      niche.insertAdjacentHTML("beforeend", opts.niches.map((n) => `<option value="${n.id}">${esc(n.name)}</option>`).join(""));
      if (!st.youtube) { channel.disabled = true; channel.placeholder = "чтение YouTube ещё не настроено"; }
      if (st.latest) {
        channel.value = st.latest.channel || "";
        niche.value = st.latest.niche || "";
        render(st.latest);
      } else if (!st.available) {
        status.textContent = "Анализ контента включится, когда на сервере подключат Claude.";
        run.disabled = true;
      } else {
        status.textContent = st.reels
          ? `Найдено роликов для анализа: ${st.reels}. Добавьте канал, чтобы учесть просмотры.`
          : "Смонтируйте хотя бы один ролик или укажите свой YouTube-канал.";
      }
    } catch (e) {
      status.textContent = e.message;
    }
  });
})();
