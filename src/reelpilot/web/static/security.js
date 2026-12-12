// Two-factor sign-in settings: turn on with an authenticator app (QR + code), show backup codes, turn off.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dialog = $("security-dialog");
  const box = $("security-box");

  async function call(path, body) {
    const res = await fetch(path, { method: body === undefined ? "GET" : "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Ошибка сервера");
    return data;
  }

  function off() {
    box.innerHTML = `<p>Сейчас для входа нужен только пароль. Включите второй шаг: после пароля Hukko спросит
      6-значный код из приложения-аутентификатора (Google Authenticator, Microsoft Authenticator, 1Password и др.).</p>
      <button class="btn primary" type="button" id="tfa-start">Включить</button>`;
    $("tfa-start").onclick = () => start().catch((e) => { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; });
  }

  async function start() {
    const s = await call("/api/2fa/setup", {});
    box.innerHTML = `<p>1. Отсканируйте QR-код приложением-аутентификатором.</p>
      <div class="tfa-qr" style="background:#fff;display:inline-block;padding:6px;border-radius:8px">${s.qr}</div>
      <p class="muted small">Не сканируется? Введите ключ вручную: <code>${esc(s.secret)}</code></p>
      <label for="tfa-code">2. Введите код из приложения</label>
      <input id="tfa-code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="123456">
      <div class="err" id="tfa-err" role="alert"></div>
      <button class="btn primary" type="button" id="tfa-enable">Подтвердить</button>`;
    $("tfa-enable").onclick = async () => {
      try {
        const r = await call("/api/2fa/enable", { code: $("tfa-code").value.trim() });
        box.innerHTML = `<p><b>Двухфакторный вход включён.</b></p>
          <p>Сохраните резервные коды — каждый работает один раз, если телефона нет под рукой.
          Больше мы их не покажем.</p>
          <pre class="tfa-backup">${r.backup_codes.map(esc).join("\n")}</pre>
          <button class="btn" type="button" id="tfa-done">Я сохранил коды</button>`;
        $("tfa-done").onclick = () => dialog.close();
      } catch (e) { $("tfa-err").textContent = e.message; }
    };
  }

  function on(status) {
    box.innerHTML = `<p><b>Включён.</b> При входе Hukko спрашивает код из приложения.
      Резервных кодов осталось: ${status.backup_left}.</p>
      <p class="muted small">Чтобы выключить, введите пароль и код из приложения (или резервный код).</p>
      <label for="tfa-pass">Пароль</label><input id="tfa-pass" type="password" autocomplete="current-password">
      <label for="tfa-code">Код</label><input id="tfa-code" inputmode="numeric" autocomplete="one-time-code" maxlength="9">
      <div class="err" id="tfa-err" role="alert"></div>
      <button class="btn" type="button" id="tfa-disable">Выключить двухфакторный вход</button>`;
    $("tfa-disable").onclick = async () => {
      try {
        await call("/api/2fa/disable", { password: $("tfa-pass").value, code: $("tfa-code").value.trim() });
        off();
      } catch (e) { $("tfa-err").textContent = e.message; }
    };
  }

  $("security-open").addEventListener("click", async () => {
    box.innerHTML = `<p class="muted">Загружаю…</p>`;
    dialog.showModal();
    try {
      const status = await call("/api/2fa");
      status.enabled ? on(status) : off();
    } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  });
  $("security-close").addEventListener("click", () => dialog.close());
})();
