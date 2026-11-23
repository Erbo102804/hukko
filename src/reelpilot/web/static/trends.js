(() => {
  const panel = document.getElementById("trends");
  const region = document.getElementById("trend-region");
  const order = document.getElementById("trend-order");
  const refresh = document.getElementById("trend-refresh");
  const status = document.getElementById("trend-status");
  const list = document.getElementById("trend-list");
  const date = new Intl.DateTimeFormat("ru", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
  let latest = null;
  let requestNumber = 0;

  function render() {
    if (!latest) return;
    const sorted = [...latest.items].sort((a, b) => b[order.value] - a[order.value]);
    status.textContent = (latest.stale ? "Последние сохранённые данные от " : "Данные Google Trends от ") +
      date.format(latest.updated * 1000) + (sorted.length ? "" : " · Свежих тем пока нет");
    list.innerHTML = sorted.slice(0, 6).map(row => `<article class="trend-item">
      <small>${esc(date.format(row.started * 1000))}${row.volume ? " · " + row.volume.toLocaleString("ru") + "+ запросов" : ""}</small>
      <h3>${esc(row.title)}</h3>
      <p><b>Идея ролика</b><br>${esc(row.idea)}</p>
      ${row.article ? `<a href="${esc(row.article)}" target="_blank" rel="noopener noreferrer">${esc(row.headline || "Материал по теме")} ↗</a>` : ""}
      <a href="${esc(row.source)}" target="_blank" rel="noopener noreferrer">Спрос в Google Trends ↗</a>
    </article>`).join("");
  }

  async function load() {
    const current = ++requestNumber;
    latest = null;
    list.replaceChildren();
    status.textContent = "Загружаем тренды…";
    refresh.disabled = true;
    try {
      const data = await api("/api/trends?region=" + encodeURIComponent(region.value));
      if (current !== requestNumber) return;
      latest = data;
      render();
    } catch (error) {
      if (current === requestNumber) status.textContent = error.message;
    } finally {
      if (current === requestNumber) refresh.disabled = false;
    }
  }

  panel.addEventListener("toggle", () => { if (panel.open && !panel.closest("[hidden]")) load(); });
  region.addEventListener("change", load);
  order.addEventListener("change", render);
  refresh.addEventListener("click", load);
})();
