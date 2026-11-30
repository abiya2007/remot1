const state = {
  ws: null,
  activeTab: "ble",
  scanResults: { ble: [], classic: [], serial: [] },
  connection: { mode: "none", connected: false, device: null, selected_characteristic: null },
  tv: { power: true, channel: 3, channel_name: "Discovery HD", volume: 24, muted: false, input_source: "HDMI 1 / TV", digit_buffer: "" },
  favorites: [],
  keyMap: {},
  gatt: [],
  digitTimer: null,
};

const el = (id) => document.getElementById(id);

function appendLog(msg, level = "info") {
  const feed = el("log-feed");
  const entry = document.createElement("div");
  entry.className = `log-entry log-${level}`;
  const now = new Date().toLocaleTimeString([], { hour12: false });
  entry.innerHTML = `<span class="log-time">[${now}]</span>${escapeHtml(msg)}`;
  feed.prepend(entry);
  while (feed.children.length > 80) {
    feed.removeChild(feed.lastChild);
  }
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = String(text ?? "");
  return div.innerHTML;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  }
  return data;
}

function renderTV() {
  const tv = state.tv;
  const screen = el("oled-screen");
  screen.classList.toggle("standby", !tv.power);

  const pwrBadge = el("oled-power");
  pwrBadge.textContent = tv.power ? "ON" : "STANDBY";
  pwrBadge.className = tv.power ? "badge-on" : "badge-off";

  el("oled-source").textContent = tv.input_source || "HDMI 1 / TV";

  const modeLabel = {
    none: "NO LINK",
    ble: "BLE LINK",
    serial: "SPP LINK",
    simulator: "SIMULATOR",
  }[state.connection.mode] || "NO LINK";
  el("oled-mode").textContent = modeLabel;

  if (tv.digit_buffer) {
    el("oled-channel").textContent = `CH ${tv.digit_buffer}_`;
    el("oled-channel-name").textContent = "Tuning channel...";
  } else {
    const chStr = String(tv.channel).padStart(3, "0");
    el("oled-channel").textContent = `CH ${chStr}`;
    el("oled-channel-name").textContent = tv.channel_name || `Channel ${tv.channel}`;
  }

  el("oled-vol-label").textContent = `VOL ${tv.volume}%`;
  el("oled-vol-bar").style.width = `${tv.volume}%`;
  el("oled-mute").classList.toggle("hidden", !tv.muted);

  renderFavorites();
}

function renderConnection() {
  const conn = state.connection;
  const pill = el("conn-pill");
  const btLed = el("bt-led");
  const btnDis = el("btn-disconnect");

  btLed.classList.remove("active", "sim");
  if (!conn.connected) {
    pill.textContent = "Disconnected";
    pill.className = "pill pill-offline";
    btnDis.classList.add("hidden");
  } else if (conn.mode === "simulator") {
    pill.textContent = `Simulator: ${conn.device?.name || "Virtual TV"}`;
    pill.className = "pill pill-sim";
    btLed.classList.add("sim");
    btnDis.classList.remove("hidden");
  } else {
    pill.textContent = `${conn.mode.toUpperCase()}: ${conn.device?.name || conn.device?.address}`;
    pill.className = "pill pill-online";
    btLed.classList.add("active");
    btnDis.classList.remove("hidden");
  }
  renderTV();
}

function renderDiagnostics(diag) {
  if (!diag) return;
  const box = el("adapter-info");
  const radioBadge = diag.radio_state === "ON"
    ? `<strong style="color:#34d399">ON</strong>`
    : `<strong style="color:#f87171">${escapeHtml(diag.radio_state)}</strong>`;

  const btnRadio = el("btn-radio-on");
  btnRadio.textContent = diag.radio_state === "ON" ? "Turn BT OFF" : "Turn BT ON";
  btnRadio.dataset.target = diag.radio_state === "ON" ? "off" : "on";

  box.innerHTML = `
    <div><strong>Radio:</strong> ${escapeHtml(diag.radio_name)} (${radioBadge}) ·
    <strong>LE:</strong> ${diag.low_energy_supported ? "Yes" : "No"} ·
    <strong>Classic:</strong> ${diag.classic_supported ? "Yes" : "No"} ·
    <strong>BLE Central:</strong> ${diag.central_role_supported ? "Yes" : "No"} ·
    <strong>BLE Peripheral HID:</strong> ${diag.peripheral_role_supported ? "Yes" : "Unsupported"}</div>
    <div style="color:#94a3b8; margin-top:4px;">${escapeHtml(diag.note)}</div>
  `;
}

function renderDeviceList() {
  const list = el("device-list");
  el("count-ble").textContent = state.scanResults.ble.length;
  el("count-classic").textContent = state.scanResults.classic.length;
  el("count-serial").textContent = state.scanResults.serial.length;

  const items = state.scanResults[state.activeTab] || [];
  if (!items.length) {
    list.innerHTML = `<div class="empty-state">No ${escapeHtml(state.activeTab.toUpperCase())} devices listed yet. Run a Bluetooth scan or switch tabs.</div>`;
    return;
  }

  list.innerHTML = "";
  for (const dev of items) {
    const row = document.createElement("div");
    row.className = `device-item ${dev.tv_brand ? "is-tv" : ""}`;

    const brandHtml = dev.tv_brand ? `<span class="tv-tag">${escapeHtml(dev.tv_brand)}</span>` : "";
    const meta = document.createElement("div");
    meta.className = "device-meta";
    meta.innerHTML = `
      <strong>${escapeHtml(dev.name)} ${brandHtml}</strong>
      <span>${escapeHtml(dev.address)} · ${escapeHtml(dev.details || "")}</span>
    `;

    const btn = document.createElement("button");
    btn.className = "btn btn-sm btn-primary";
    if (dev.kind === "classic") {
      btn.textContent = dev.paired ? "Paired (Info)" : "Pair in Windows";
      btn.className = "btn btn-sm btn-secondary";
      btn.onclick = () => {
        appendLog(`Classic BT device "${dev.name}": if it exposes an SPP COM port, connect via the Serial / IR Ports tab, or use BLE Nearby if it supports BLE GATT.`, "warn");
      };
    } else {
      btn.textContent = "Connect";
      btn.onclick = () => connectDevice(dev);
    }

    row.appendChild(meta);
    row.appendChild(btn);
    list.appendChild(row);
  }
}

function renderFavorites() {
  const grid = el("favorites-grid");
  grid.innerHTML = "";
  for (const fav of state.favorites) {
    const tile = document.createElement("div");
    tile.className = `fav-tile ${state.tv.channel === fav.channel ? "active" : ""}`;
    tile.onclick = (e) => {
      if (e.target.closest(".fav-del")) return;
      sendCommand("CH_SET", fav.channel);
    };
    tile.innerHTML = `
      <div>
        <span class="fav-ch-num">CH ${fav.channel}</span>
        <span class="fav-ch-name">${escapeHtml(fav.name)}</span>
      </div>
    `;

    const delBtn = document.createElement("button");
    delBtn.className = "fav-del";
    delBtn.title = "Remove favorite";
    delBtn.textContent = "✕";
    delBtn.onclick = async () => {
      const next = state.favorites.filter((f) => f.channel !== fav.channel);
      if (!next.length) return;
      await saveFavorites(next);
    };

    tile.appendChild(delBtn);
    grid.appendChild(tile);
  }
}

function renderGatt() {
  const container = el("gatt-section");
  if (state.connection.mode !== "ble") {
    container.innerHTML = `<div class="muted-note">Connect to a BLE device to inspect its writable GATT characteristics, or customize keycodes below for Serial/BLE bridges.</div>`;
    return;
  }

  if (!state.gatt.length) {
    container.innerHTML = `<div class="muted-note">Connected over BLE, but no GATT characteristics were discovered.</div>`;
    return;
  }

  const list = document.createElement("div");
  list.className = "gatt-list";
  for (const ch of state.gatt) {
    const selected = state.connection.selected_characteristic === ch.uuid;
    const row = document.createElement("div");
    row.className = `gatt-row ${selected ? "selected" : ""}`;
    row.innerHTML = `
      <div>
        <strong>${escapeHtml(ch.description)}</strong> (${escapeHtml(ch.properties.join(", "))})<br/>
        <span style="color:#8b98b8; font-family:Consolas,monospace;">${escapeHtml(ch.uuid)}</span>
      </div>
    `;
    if (ch.writable) {
      const btn = document.createElement("button");
      btn.className = `btn btn-sm ${selected ? "btn-accent" : "btn-secondary"}`;
      btn.textContent = selected ? "Selected" : "Use for Remote";
      btn.onclick = async () => {
        try {
          await api("/api/bluetooth/gatt/select", {
            method: "POST",
            body: JSON.stringify({ uuid: ch.uuid }),
          });
          state.connection.selected_characteristic = ch.uuid;
          renderGatt();
          appendLog(`Selected GATT characteristic ${ch.uuid}`, "ok");
        } catch (err) {
          appendLog(err.message, "err");
        }
      };
      row.appendChild(btn);
    }
    list.appendChild(row);
  }
  container.innerHTML = "";
  container.appendChild(list);
}

function renderKeyMapEditor() {
  const editor = el("keymap-editor");
  editor.innerHTML = "";
  const priorityKeys = ["POWER", "CH_UP", "CH_DOWN", "CH_SET", "VOL_UP", "VOL_DOWN", "MUTE", "INPUT", "OK", "BACK", "HOME", "DIGIT_0", "DIGIT_1", "DIGIT_2", "DIGIT_3", "DIGIT_4", "DIGIT_5", "DIGIT_6", "DIGIT_7", "DIGIT_8", "DIGIT_9"];
  const keys = [...new Set([...priorityKeys, ...Object.keys(state.keyMap)])];
  for (const k of keys) {
    if (!(k in state.keyMap)) continue;
    const wrap = document.createElement("div");
    wrap.className = "keymap-field";
    wrap.innerHTML = `<label>${escapeHtml(k)}</label>`;
    const input = document.createElement("input");
    input.value = state.keyMap[k];
    input.dataset.key = k;
    wrap.appendChild(input);
    editor.appendChild(wrap);
  }
}

async function connectDevice(dev) {
  appendLog(`Connecting to ${dev.name} (${dev.kind.toUpperCase()})...`, "info");
  try {
    const res = await api("/api/bluetooth/connect", {
      method: "POST",
      body: JSON.stringify({
        kind: dev.kind,
        address: dev.address,
        port: dev.port,
        name: dev.name,
      }),
    });
    state.connection = {
      mode: res.mode,
      connected: true,
      device: res.device,
      selected_characteristic: res.selected_characteristic || null,
    };
    state.gatt = res.characteristics || [];
    renderConnection();
    renderGatt();
    appendLog(`Connected to ${dev.name}`, "ok");
  } catch (err) {
    appendLog(`Connection failed: ${err.message}`, "err");
  }
}

async function sendCommand(command, value = null) {
  if (navigator.vibrate) {
    navigator.vibrate(15);
  }
  const led = el("tx-led");
  led.classList.add("flash");
  setTimeout(() => led.classList.remove("flash"), 140);

  if (command.startsWith("DIGIT_")) {
    clearTimeout(state.digitTimer);
    state.digitTimer = setTimeout(() => {
      sendCommand("COMMIT_DIGITS");
    }, 1400);
  } else {
    clearTimeout(state.digitTimer);
  }

  try {
    const res = await api("/api/remote/command", {
      method: "POST",
      body: JSON.stringify({ command, value }),
    });
    state.tv = res.tv_state;
    renderTV();
    if (!res.transmitted && state.connection.mode !== "simulator") {
      appendLog(`${res.note} — ${res.transport_note}`, "warn");
    }
  } catch (err) {
    appendLog(`Command error: ${err.message}`, "err");
  }
}

async function saveFavorites(favorites) {
  const res = await api("/api/config", {
    method: "POST",
    body: JSON.stringify({ favorites }),
  });
  state.favorites = res.favorites;
  renderFavorites();
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  const wsPill = el("ws-pill");

  ws.onopen = () => {
    wsPill.textContent = "WS Live";
    wsPill.className = "pill pill-online";
  };

  ws.onclose = () => {
    wsPill.textContent = "WS Reconnecting...";
    wsPill.className = "pill pill-offline";
    setTimeout(connectWebSocket, 2000);
  };

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === "snapshot") {
      state.connection = {
        mode: msg.mode,
        connected: msg.connected,
        device: msg.device,
        selected_characteristic: msg.selected_characteristic,
      };
      state.tv = msg.tv_state;
      renderConnection();
    } else if (msg.type === "remote_event") {
      state.tv = msg.tv_state;
      renderTV();
      const level = msg.transmitted ? "ok" : msg.mode === "none" ? "warn" : "err";
      appendLog(`${msg.note} | ${msg.transport_note}`, level);
    } else if (msg.type === "connection") {
      state.connection = {
        mode: msg.mode,
        connected: msg.connected,
        device: msg.device,
        selected_characteristic: msg.selected_characteristic || null,
      };
      if (!msg.connected) state.gatt = [];
      renderConnection();
      renderGatt();
      appendLog(msg.message || "Connection state changed", msg.connected ? "ok" : "warn");
    } else if (msg.type === "gatt_notify") {
      appendLog(`TV Notify (${msg.uuid.slice(0, 8)}): ${msg.text} [${msg.hex}]`, "info");
    } else if (msg.type === "diagnostics") {
      renderDiagnostics(msg.diagnostics);
    } else if (msg.type === "config") {
      state.favorites = msg.favorites;
      renderFavorites();
    }
  };
}

async function init() {
  // Bind remote buttons
  document.querySelectorAll("[data-cmd]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendCommand(btn.dataset.cmd);
    });
  });

  // Tabs
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.activeTab = tab.dataset.tab;
      renderDeviceList();
    });
  });

  // Radio toggle
  el("btn-radio-on").addEventListener("click", async () => {
    const turnOn = el("btn-radio-on").dataset.target !== "off";
    try {
      const res = await api("/api/bluetooth/radio", {
        method: "POST",
        body: JSON.stringify({ turn_on: turnOn }),
      });
      appendLog(res.message, res.ok ? "ok" : "warn");
      const status = await api("/api/status");
      renderDiagnostics(status.diagnostics);
    } catch (err) {
      appendLog(err.message, "err");
    }
  });

  // Scan button
  el("btn-scan").addEventListener("click", async () => {
    const btn = el("btn-scan");
    btn.disabled = true;
    btn.textContent = "Scanning (5s)...";
    appendLog("Scanning for nearby BLE devices, paired Bluetooth & Serial ports...", "info");
    try {
      const res = await api("/api/bluetooth/scan", {
        method: "POST",
        body: JSON.stringify({ timeout: 5.0 }),
      });
      state.scanResults = { ble: res.ble || [], classic: res.classic || [], serial: res.serial || [] };
      renderDiagnostics(res.diagnostics);
      renderDeviceList();
      for (const w of res.warnings || []) appendLog(w, "warn");
      appendLog(`Scan complete: ${state.scanResults.ble.length} BLE, ${state.scanResults.classic.length} Classic, ${state.scanResults.serial.length} Serial`, "ok");
    } catch (err) {
      appendLog(`Scan failed: ${err.message}`, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "Scan Bluetooth Devices";
    }
  });

  // Simulator button
  el("btn-sim").addEventListener("click", async () => {
    await connectDevice({ kind: "simulator", name: "Living Room Smart TV (Simulator)" });
  });

  // Disconnect button
  el("btn-disconnect").addEventListener("click", async () => {
    await api("/api/bluetooth/disconnect", { method: "POST" });
  });

  // Add favorite
  el("fav-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ch = parseInt(el("fav-ch").value, 10);
    const name = el("fav-name").value.trim();
    if (!ch || !name) return;
    const filtered = state.favorites.filter((f) => f.channel !== ch);
    filtered.push({ channel: ch, name });
    filtered.sort((a, b) => a.channel - b.channel);
    await saveFavorites(filtered);
    el("fav-ch").value = "";
    el("fav-name").value = "";
    appendLog(`Saved favorite CH ${ch} (${name})`, "ok");
  });

  // Save payload format
  el("btn-save-format").addEventListener("click", async () => {
    await api("/api/config", {
      method: "POST",
      body: JSON.stringify({
        payload_format: el("payload-format").value,
        append_newline: el("append-newline").checked,
      }),
    });
    appendLog(`Saved payload format: ${el("payload-format").value}`, "ok");
  });

  // Save keymap
  el("btn-save-keymap").addEventListener("click", async () => {
    const updated = {};
    el("keymap-editor").querySelectorAll("input[data-key]").forEach((inp) => {
      updated[inp.dataset.key] = inp.value;
    });
    await api("/api/config", {
      method: "POST",
      body: JSON.stringify({ key_map: updated }),
    });
    state.keyMap = { ...state.keyMap, ...updated };
    appendLog("Saved custom Bluetooth remote keycodes", "ok");
  });

  el("btn-clear-log").addEventListener("click", () => {
    el("log-feed").innerHTML = "";
  });

  // Keyboard shortcuts (ignore while typing in inputs)
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    const map = {
      PageUp: "CH_UP",
      PageDown: "CH_DOWN",
      ArrowUp: "UP",
      ArrowDown: "DOWN",
      ArrowLeft: "LEFT",
      ArrowRight: "RIGHT",
      Enter: "OK",
      Escape: "BACK",
      Backspace: "PREV_CH",
      "+": "VOL_UP",
      "=": "VOL_UP",
      "-": "VOL_DOWN",
      "_": "VOL_DOWN",
      m: "MUTE",
      M: "MUTE",
      p: "POWER",
      P: "POWER",
      i: "INPUT",
      I: "INPUT",
    };
    if (/^[0-9]$/.test(e.key)) {
      e.preventDefault();
      sendCommand(`DIGIT_${e.key}`);
      return;
    }
    const cmd = map[e.key];
    if (cmd) {
      e.preventDefault();
      sendCommand(cmd);
    }
  });

  // Mobile bottom navigation
  document.querySelectorAll(".mobile-nav-btn").forEach((navBtn) => {
    navBtn.addEventListener("click", () => {
      const target = navBtn.dataset.mobileTab;
      document.querySelectorAll(".mobile-nav-btn").forEach((b) => b.classList.toggle("active", b === navBtn));
      document.querySelectorAll(".mobile-view").forEach((view) => {
        view.classList.toggle("active", view.dataset.mobileView === target);
      });
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });

  // Load mobile LAN QR code & URL
  try {
    const net = await api("/api/network");
    state.mobilePrimaryUrl = net.primary_url;
    el("mobile-qr").innerHTML = net.qr_svg || "";
    const urlList = el("mobile-url-list");
    urlList.innerHTML = "";
    const urls = net.urls && net.urls.length ? net.urls : [net.primary_url];
    for (const u of urls) {
      const a = document.createElement("a");
      a.className = "mobile-url-chip";
      a.href = u;
      a.textContent = u;
      urlList.appendChild(a);
    }
    if (!net.has_lan_ip) {
      appendLog("No Wi-Fi/LAN IP detected — connect your PC to Wi-Fi or a hotspot to open from mobile.", "warn");
    }
  } catch (err) {
    el("mobile-qr").textContent = "QR unavailable";
  }

  el("btn-copy-url").addEventListener("click", async () => {
    const url = state.mobilePrimaryUrl || location.origin;
    try {
      await navigator.clipboard.writeText(url);
      appendLog(`Copied mobile URL: ${url}`, "ok");
    } catch {
      appendLog(`Mobile URL: ${url}`, "info");
    }
  });

  // Initial status load
  try {
    const status = await api("/api/status");
    renderDiagnostics(status.diagnostics);
    state.connection = status.connection;
    state.tv = status.connection.tv_state;
    state.favorites = status.config.favorites || [];
    state.keyMap = status.config.key_map || {};
    el("payload-format").value = status.config.payload_format || "text";
    el("append-newline").checked = Boolean(status.config.append_newline);
    renderKeyMapEditor();
    renderConnection();

    if (status.connection.mode === "ble") {
      const gatt = await api("/api/bluetooth/gatt");
      state.gatt = gatt.characteristics || [];
      renderGatt();
    }
  } catch (err) {
    appendLog(`Failed to load initial status: ${err.message}`, "err");
  }

  connectWebSocket();
}

init();
