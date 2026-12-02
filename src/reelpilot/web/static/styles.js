// Video carousel of editing styles: each card is a real reel rendered by our engine.
// mountStyleCarousel(container, { selectable, autoAdvance, inputName })
(function () {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const remember = {
    get() { try { return localStorage.getItem("rp_style"); } catch { return null; } },
    set(v) { try { localStorage.setItem("rp_style", v); } catch {} },
  };

  async function mountStyleCarousel(root, opts = {}) {
    const { selectable = false, autoAdvance = false, inputName = "edit_style" } = opts;
    let styles;
    try {
      styles = await fetch("/api/styles").then((r) => r.json());
    } catch {
      root.innerHTML = `<p class="muted">Не удалось загрузить стили. Обновите страницу.</p>`;
      return;
    }
    const saved = remember.get();
    const initial = styles.some((s) => s.id === saved) ? saved : styles[0].id;

    root.classList.add("reel-carousel");
    root.innerHTML = `
      <button type="button" class="reel-arrow prev" aria-label="Предыдущие стили">‹</button>
      <div class="reel-track" tabindex="-1">
        ${styles.map((s) => `
          <div class="reel${selectable && s.id === initial ? " selected" : ""}" data-id="${s.id}">
            ${s.video ? `<video muted loop playsinline preload="none" poster="${esc(s.poster || "")}" src="${esc(s.video)}"></video>
            <button type="button" class="reel-sound" aria-label="Включить звук: ${esc(s.name)}" aria-pressed="false">🔇</button>`
              : `<div class="reel-soon" aria-hidden="true"><b>${esc(s.name)}</b><span>Новый стиль · пример скоро</span></div>`}
            ${selectable ? `<label class="reel-pick">
              <input type="radio" name="${inputName}" value="${s.id}" ${s.id === initial ? "checked" : ""}>
              <span class="reel-check" aria-hidden="true">✓</span></label>` : ""}
            <div class="reel-copy"><strong>${esc(s.name)}</strong><small>${esc(s.tagline)}</small></div>
          </div>`).join("")}
      </div>
      <button type="button" class="reel-arrow next" aria-label="Следующие стили">›</button>`;

    const track = root.querySelector(".reel-track");
    const cards = [...root.querySelectorAll(".reel")];
    const videos = cards.map((c) => c.querySelector("video")).filter(Boolean);
    const step = () => (cards[0]?.getBoundingClientRect().width || 220) + 14;
    let touched = false;

    root.querySelector(".prev").addEventListener("click", () => { touched = true; track.scrollBy({ left: -step() * 2, behavior: "smooth" }); });
    root.querySelector(".next").addEventListener("click", () => { touched = true; track.scrollBy({ left: step() * 2, behavior: "smooth" }); });

    // Play what is on screen, pause the rest (saves battery and bandwidth).
    const play = (v) => v.play().catch(() => {});
    if (!reduceMotion && "IntersectionObserver" in window) {
      const io = new IntersectionObserver((entries) => {
        for (const e of entries) e.isIntersecting ? play(e.target) : e.target.pause();
      }, { root: track, threshold: 0.6 });
      videos.forEach((v) => io.observe(v));
    } else {
      cards.forEach((c) => {
        const v = c.querySelector("video");
        if (!v) return;
        c.addEventListener("mouseenter", () => play(v));
        c.addEventListener("mouseleave", () => v.pause());
      });
    }

    root.addEventListener("click", (e) => {
      const sound = e.target.closest(".reel-sound");
      if (sound) {
        const video = sound.parentElement.querySelector("video");
        const on = video.muted;
        videos.forEach((v) => {
          v.muted = true;
          const b = v.parentElement.querySelector(".reel-sound");
          b.textContent = "🔇";
          b.setAttribute("aria-pressed", "false");
        });
        if (on) {
          video.muted = false;
          video.currentTime = 0;
          play(video);
          sound.textContent = "🔊";
          sound.setAttribute("aria-pressed", "true");
        }
        touched = true;
        return;
      }
      const card = e.target.closest(".reel");
      if (!card || !selectable) return;
      const input = card.querySelector("input");
      input.checked = true;
      cards.forEach((c) => c.classList.toggle("selected", c === card));
      remember.set(input.value);
      touched = true;
      document.dispatchEvent(new CustomEvent("rp:style", { detail: input.value }));
    });
    root.addEventListener("change", (e) => {
      if (e.target.name !== inputName) return;
      cards.forEach((c) => c.classList.toggle("selected", c.dataset.id === e.target.value));
      remember.set(e.target.value);
    });

    if (selectable) {
      const pos = cards.findIndex((c) => c.dataset.id === initial);
      if (pos > 1) track.scrollLeft = step() * (pos - 1);
    }

    if (autoAdvance && !reduceMotion) {
      ["pointerdown", "wheel", "touchstart", "focusin"].forEach((t) => root.addEventListener(t, () => { touched = true; }, { passive: true }));
      let hovered = false;
      root.addEventListener("mouseenter", () => { hovered = true; });
      root.addEventListener("mouseleave", () => { hovered = false; });
      setInterval(() => {
        if (touched || hovered || document.hidden) return;
        const end = track.scrollLeft + track.clientWidth >= track.scrollWidth - 4;
        track.scrollTo({ left: end ? 0 : track.scrollLeft + step(), behavior: "smooth" });
      }, 3800);
    }
  }

  window.mountStyleCarousel = mountStyleCarousel;
})();
