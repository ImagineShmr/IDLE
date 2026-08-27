// I.D.L.E. Web Mission Control UI Script

const statusPill = document.getElementById("system-pill");
const statusText = document.getElementById("status-text");
const micDeviceName = document.getElementById("mic-device-name");
const arcReactor = document.getElementById("arc-reactor");
const manualTriggerBtn = document.getElementById("manual-trigger-btn");
const calibrateBtn = document.getElementById("calibrate-btn");
const patternSelect = document.getElementById("pattern-select");
const patternBadge = document.getElementById("pattern-badge");
const peakVal = document.getElementById("peak-val");
const peakFill = document.getElementById("peak-fill");
const peakMarker = document.getElementById("peak-marker");
const crestVal = document.getElementById("crest-val");
const crestFill = document.getElementById("crest-fill");
const crestMarker = document.getElementById("crest-marker");
const appsList = document.getElementById("apps-list");
const enabledAppsCount = document.getElementById("enabled-apps-count");
const logStream = document.getElementById("log-stream");
const canvas = document.getElementById("oscilloscope");
const ctx = canvas.getContext("2d");

let ws = null;
let currentStatus = null;
let audioHistory = new Array(80).fill(0);

function addLog(message, type = "system") {
  const entry = document.createElement("div");
  entry.className = `log-entry ${type}`;
  const now = new Date().toTimeString().split(" ")[0];
  entry.innerHTML = `<span class="time">${now}</span> ${message}`;
  logStream.appendChild(entry);
  logStream.scrollTop = logStream.scrollHeight;
}

function updateStateUI(stateName) {
  statusText.textContent = stateName;
  statusPill.className = `system-status-pill state-${stateName.toLowerCase()}`;
  const coreLabel = arcReactor.querySelector(".core-label");
  if (coreLabel) coreLabel.textContent = stateName;

  if (stateName === "LAUNCHING") {
    arcReactor.classList.add("firing");
    setTimeout(() => arcReactor.classList.remove("firing"), 3000);
  }
}

async function fetchStatus() {
  try {
    const res = await fetch("/api/status");
    currentStatus = await res.json();
    micDeviceName.textContent = currentStatus.device || "Microphone";
    updateStateUI(currentStatus.state);
    patternSelect.value = currentStatus.pattern;
    patternBadge.textContent = currentStatus.pattern.replace("_", " ");

    const peakPct = Math.min(100, (currentStatus.peak_threshold / 1.0) * 100);
    peakMarker.style.left = `${peakPct}%`;
    const crestPct = Math.min(100, (currentStatus.crest_threshold / 10.0) * 100);
    crestMarker.style.left = `${crestPct}%`;

    renderApps(currentStatus.apps);
  } catch (err) {
    addLog(`Failed to fetch status: ${err}`, "error");
  }
}

function renderApps(apps) {
  appsList.innerHTML = "";
  let activeCount = 0;
  apps.forEach((app, idx) => {
    if (app.enabled) activeCount++;
    const row = document.createElement("div");
    row.className = "app-item";
    row.innerHTML = `
      <div class="app-info">
        <span class="app-name">${app.name}</span>
        <span class="app-target">${app.target}</span>
      </div>
      <label class="switch">
        <input type="checkbox" ${app.enabled ? "checked" : ""} data-idx="${idx}">
        <span class="slider"></span>
      </label>
    `;
    const checkbox = row.querySelector("input");
    checkbox.addEventListener("change", async (e) => {
      app.enabled = e.target.checked;
      renderAppsCount(apps);
      await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ apps }),
      });
      addLog(`Updated app ${app.name}: ${app.enabled ? "Enabled" : "Disabled"}`);
    });
    appsList.appendChild(row);
  });
  renderAppsCount(apps);
}

function renderAppsCount(apps) {
  const activeCount = apps.filter((a) => a.enabled).length;
  enabledAppsCount.textContent = `${activeCount} Active`;
}

function drawOscilloscope() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = "rgba(0, 240, 255, 0.8)";
  ctx.lineWidth = 2;
  ctx.beginPath();

  const sliceWidth = canvas.width / audioHistory.length;
  let x = 0;

  for (let i = 0; i < audioHistory.length; i++) {
    const val = audioHistory[i];
    const y = (canvas.height / 2) - (val * (canvas.height / 2) * 0.9);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
    x += sliceWidth;
  }
  ctx.stroke();

  // Draw Center Line
  ctx.strokeStyle = "rgba(0, 240, 255, 0.15)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, canvas.height / 2);
  ctx.lineTo(canvas.width, canvas.height / 2);
  ctx.stroke();

  requestAnimationFrame(drawOscilloscope);
}

function connectWebSocket() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${protocol}//${window.location.host}/ws`);

  ws.onopen = () => {
    addLog("Real-time telemetry link established.", "system");
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      if (msg.type === "audio_frame") {
        audioHistory.push(msg.peak);
        audioHistory.shift();

        peakVal.textContent = msg.peak.toFixed(2);
        const peakPct = Math.min(100, msg.peak * 100);
        peakFill.style.width = `${peakPct}%`;

        crestVal.textContent = msg.crest.toFixed(1);
        const crestPct = Math.min(100, (msg.crest / 10.0) * 100);
        crestFill.style.width = `${crestPct}%`;
      } else if (msg.type === "clap_detected") {
        addLog(`⚡ CLAP #${msg.clap_index} DETECTED (Peak: ${msg.peak.toFixed(2)}, Crest: ${msg.crest.toFixed(1)})`, "clap");
      } else if (msg.type === "state_changed") {
        updateStateUI(msg.new_state);
        addLog(`Engine State -> ${msg.new_state} (${msg.reason})`);
      } else if (msg.type === "launch_triggered") {
        addLog(`🚀 PROTOCOL FIRED via ${msg.source}! "Wake up, daddy is home."`, "launch");
      } else if (msg.type === "launch_progress") {
        const icon = msg.error ? "❌" : "✅";
        addLog(`${icon} [${msg.index}/${msg.total}] ${msg.app_name}: ${msg.status}`);
      }
    } catch (e) {
      console.error(e);
    }
  };

  ws.onclose = () => {
    setTimeout(connectWebSocket, 2000);
  };
}

manualTriggerBtn.addEventListener("click", async () => {
  addLog("Manual Protocol Trigger initiated by user...", "launch");
  await fetch("/api/trigger", { method: "POST" });
});

calibrateBtn.addEventListener("click", async () => {
  addLog("Running room noise calibration...", "system");
  const res = await fetch("/api/calibrate", { method: "POST" });
  const data = await res.json();
  addLog(`Calibration complete! New peak threshold: ${data.peak_threshold.toFixed(2)}`);
  fetchStatus();
});

patternSelect.addEventListener("change", async (e) => {
  const pattern = e.target.value;
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pattern }),
  });
  patternBadge.textContent = pattern.replace("_", " ");
  addLog(`Trigger pattern updated to ${pattern}`);
});

fetchStatus();
connectWebSocket();
requestAnimationFrame(drawOscilloscope);
