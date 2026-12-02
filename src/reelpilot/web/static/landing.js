// The hero ribbon: real Hukko edits on the inside of a cylinder, drifting right → left.
// Drag (mouse or finger) moves it 1:1 and flings with momentum, then the slow drift resumes.
// sections fade up once as they scroll into view
(() => {
  if (!("IntersectionObserver" in window)) return;
  const items = document.querySelectorAll(".lp-section, .lp-final");
  document.documentElement.classList.add("js-reveal");
  const io = new IntersectionObserver((entries) => entries.forEach((e) => {
    if (e.isIntersecting) { e.target.classList.add("is-in"); io.unobserve(e.target); }
  }), { threshold: .12 });
  items.forEach((el) => io.observe(el));
})();

(() => {
  const band = document.getElementById("rm-band");
  if (!band) return;
  const STYLES = [
    ["hormozi", "Хормози"], ["pulse", "Пульс"], ["neon", "Неон"], ["blogger", "Блогер"], ["sales", "Продажи"],
    ["classic", "Классика"], ["story", "Рассказ"], ["expert", "Эксперт"], ["podcast", "Подкаст"], ["minimal", "Минимал"],
  ];
  const V = "20261202";                         // bump when the preview reels are re-rendered (busts the CDN cache)
  const K = .86;                                 // cards a bit smaller than the reference so the CTA stays on screen
  const PITCH = 196 * K, SPEED = 50;             // frame units, units per second
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let cards = [], unit = 1, width = 0, half = 706, offset = 0, velocity = 0, dragging = false, lastX = 0, lastT = 0;

  function build() {
    // same scale as --u in landing.css: phones get bigger cards than the 1440 frame would give
    unit = innerWidth <= 820 ? innerWidth / 520 : Math.min(innerWidth / 1440, innerHeight / 1000);
    width = band.clientWidth / unit;              // band width in frame units
    half = Math.max(706, width / 2);
    // whole sets only, so the same style never sits next to itself
    const count = STYLES.length * Math.max(1, Math.ceil((width + 600) / PITCH / STYLES.length));
    if (cards.length === count) return;
    band.querySelectorAll(".rm-card").forEach((c) => c.remove());
    cards = Array.from({ length: count }, (_, i) => {
      const [key, name] = STYLES[i % STYLES.length];
      const el = document.createElement("div");
      el.className = "rm-card";
      el.innerHTML = `<img src="/static/styles/${key}.webp?v=${V}" alt="" decoding="async">
        ${still ? "" : `<video src="/static/styles/${key}.mp4?v=${V}" muted loop playsinline autoplay preload="auto"></video>`}
        <span class="tag">${name}</span>`;
      const v = el.querySelector("video");
      if (v) v.addEventListener("loadeddata", () => v.classList.add("ready"), { once: true });
      band.appendChild(el);
      return el;
    });
  }

  const edgeHeight = (x) => K * (280 + 92 * Math.pow(Math.min(1, Math.abs(x - width / 2) / half), 2.6));

  // A quad with rounded corners, as an SVG path in the card's own box.
  function roundedQuad(pts, r) {
    let d = "";
    for (let i = 0; i < 4; i++) {
      const p = pts[i], prev = pts[(i + 3) % 4], next = pts[(i + 1) % 4];
      const towards = (a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1;
        const k = Math.min(r, l / 2) / l; return [a[0] + dx * k, a[1] + dy * k]; };
      const a = towards(p, prev), b = towards(p, next);
      d += `${i ? "L" : "M"}${a[0].toFixed(1)},${a[1].toFixed(1)}Q${p[0].toFixed(1)},${p[1].toFixed(1)} ${b[0].toFixed(1)},${b[1].toFixed(1)}`;
    }
    return `path("${d}Z")`;
  }

  function layout() {
    const ring = cards.length * PITCH, centre = width / 2;
    cards.forEach((el, i) => {
      let t = ((i * PITCH - offset) % ring + ring) % ring;      // unpushed offset from the centre
      if (t > ring / 2) t -= ring;
      const x = centre + t * (1 + 0.083 * (t / half) ** 2);
      const dn = Math.min(1, Math.abs(x - centre) / half);
      const w = K * (170 + 48 * dn * dn);
      const xl = x - w / 2, xr = x + w / 2;
      const hl = edgeHeight(xl), hr = edgeHeight(xr), h = Math.max(hl, hr);
      const cy = 168 - 10 * dn * dn;               // vertical centre of the 340-unit band
      const top = cy - h / 2;
      if (xr < -40 || xl > width + 40) { el.style.visibility = "hidden"; return; }
      el.style.visibility = "visible";
      const u = unit;
      el.style.width = `${w * u}px`;
      el.style.height = `${h * u}px`;
      el.style.transform = `translate3d(${xl * u}px, ${top * u}px, 0)`;
      const pts = [[0, (cy - hl / 2 - top) * u], [w * u, (cy - hr / 2 - top) * u],
        [w * u, (cy + hr / 2 - top) * u], [0, (cy + hl / 2 - top) * u]];
      el.style.clipPath = roundedQuad(pts, 15 * u);
    });
  }

  let prev = performance.now();
  function frame(now) {
    const dt = Math.min(.05, (now - prev) / 1000);
    prev = now;
    if (!dragging) {
      if (Math.abs(velocity) > 1) { offset += velocity * dt; velocity *= Math.pow(.05, dt); }  // ~95% decay per second
      else velocity = 0;
      if (!still) offset += SPEED * dt;
    }
    layout();
    requestAnimationFrame(frame);
  }

  band.addEventListener("pointerdown", (e) => {
    dragging = true; velocity = 0; lastX = e.clientX; lastT = performance.now();
    band.classList.add("dragging"); band.setPointerCapture(e.pointerId);
  });
  band.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const now = performance.now(), dx = (e.clientX - lastX) / unit;
    offset -= dx;
    velocity = -dx / Math.max(.008, (now - lastT) / 1000);
    lastX = e.clientX; lastT = now;
  });
  const release = () => { dragging = false; band.classList.remove("dragging"); };
  band.addEventListener("pointerup", release);
  band.addEventListener("pointercancel", release);

  // play only while the ribbon is on screen
  new IntersectionObserver(([entry]) => {
    band.querySelectorAll("video").forEach((v) => (entry.isIntersecting ? v.play().catch(() => {}) : v.pause()));
  }).observe(band);

  addEventListener("resize", () => { build(); layout(); });
  build();
  layout();
  requestAnimationFrame(frame);
})();
