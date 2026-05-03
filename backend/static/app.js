const state = {
  latest: null,
};

const anchorColors = {
  A1: "#c56b2b",
  A2: "#2c7a7b",
  A3: "#5c4d7d",
  A4: "#cb4b16",
};

async function postJson(url, payload = {}) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return response.json();
}

async function refresh() {
  const response = await fetch("/api/state");
  const snapshot = await response.json();
  state.latest = snapshot;
  render(snapshot);
}

function metricCard(label, value) {
  return `
    <div class="metric-card">
      <strong>${label}</strong>
      <span>${value ?? "-"}</span>
    </div>
  `;
}

function render(snapshot) {
  const anchors = Object.values(snapshot.anchors || {});
  const tagId = Object.keys(snapshot.latest_estimate || {})[0] || "T1";
  const estimate = snapshot.latest_estimate?.[tagId];
  const scan = snapshot.latest_scan?.[tagId];
  const metrics = snapshot.metrics?.[tagId] || {};

  document.getElementById("serverTime").textContent = new Date(snapshot.server_time).toLocaleString();
  document.getElementById("tagId").textContent = tagId;
  document.getElementById("zoneLabel").textContent = estimate?.zone ? `当前区域 ${estimate.zone}` : "等待数据";

  document.getElementById("anchorList").innerHTML = anchors
    .map(
      (anchor) => `
      <div class="anchor-card">
        <span class="anchor-status ${anchor.online ? "online" : "offline"}">${anchor.online ? "ONLINE" : "OFFLINE"}</span>
        <strong>${anchor.anchor_id}</strong>
        <div>SSID: ${anchor.ssid}</div>
        <div>坐标: (${anchor.x}, ${anchor.y}) m</div>
        <div>信道: ${anchor.channel}</div>
        <div>最近心跳: ${anchor.last_seen_age_s ?? "-"} s</div>
      </div>
    `
    )
    .join("");

  document.getElementById("estimateMetrics").innerHTML = [
    metricCard("X", estimate?.x?.toFixed?.(3)),
    metricCard("Y", estimate?.y?.toFixed?.(3)),
    metricCard("残差", estimate?.residual?.toFixed?.(3)),
    metricCard("置信度", estimate?.confidence != null ? estimate.confidence.toFixed(3) : null),
    metricCard("sigma_x", estimate?.sigma_x?.toFixed?.(3)),
    metricCard("sigma_y", estimate?.sigma_y?.toFixed?.(3)),
    metricCard("GDOP", estimate?.gdop?.toFixed?.(3)),
    metricCard("有效 Anchor", estimate?.valid_anchor_count),
  ].join("");

  document.getElementById("truthMetrics").innerHTML = `
    <div class="kv-table">
      <div class="kv-row"><span>样本数</span><strong>${metrics.count ?? 0}</strong></div>
      <div class="kv-row"><span>平均误差</span><strong>${fmt(metrics.mean_error)}</strong></div>
      <div class="kv-row"><span>最大误差</span><strong>${fmt(metrics.max_error)}</strong></div>
      <div class="kv-row"><span>RMSE</span><strong>${fmt(metrics.rmse)}</strong></div>
      <div class="kv-row"><span>当前真值误差</span><strong>${fmt(estimate?.truth_error)}</strong></div>
    </div>
  `;

  const rssiEntries = Object.entries(scan?.rssis || {});
  document.getElementById("scanTable").innerHTML = `
    <div class="kv-table">
      ${rssiEntries
        .map(([anchorId, rssi]) => {
          const distance = estimate?.distances?.[anchorId];
          return `<div class="kv-row"><span>${anchorId}</span><strong>${rssi ?? "-"} dBm / ${fmt(distance)} m</strong></div>`;
        })
        .join("")}
    </div>
  `;

  renderRoom(snapshot.config, anchors, estimate, snapshot.position_history?.[tagId] || []);
  renderRssiChart(snapshot.rssi_history?.[tagId] || []);
}

function fmt(value) {
  return value == null ? "-" : Number(value).toFixed(3);
}

function renderRoom(config, anchors, estimate, history) {
  const canvas = document.getElementById("roomCanvas");
  const ctx = canvas.getContext("2d");
  const padding = 40;
  const width = canvas.width - padding * 2;
  const height = canvas.height - padding * 2;
  const roomWidth = config.room.width;
  const roomHeight = config.room.height;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = "#1d2a34";
  ctx.lineWidth = 2;
  ctx.strokeRect(padding, padding, width, height);

  for (let i = 1; i < config.room.zones_x; i += 1) {
    const x = padding + (width * i) / config.room.zones_x;
    ctx.strokeStyle = "rgba(29,42,52,0.12)";
    ctx.beginPath();
    ctx.moveTo(x, padding);
    ctx.lineTo(x, padding + height);
    ctx.stroke();
  }
  for (let i = 1; i < config.room.zones_y; i += 1) {
    const y = padding + (height * i) / config.room.zones_y;
    ctx.beginPath();
    ctx.moveTo(padding, y);
    ctx.lineTo(padding + width, y);
    ctx.stroke();
  }

  const toCanvas = (x, y) => ({
    x: padding + (x / roomWidth) * width,
    y: padding + height - (y / roomHeight) * height,
  });

  const trail = history.slice(-24);
  if (trail.length > 1) {
    ctx.strokeStyle = "rgba(44,122,123,0.55)";
    ctx.lineWidth = 3;
    ctx.beginPath();
    trail.forEach((point, index) => {
      const p = toCanvas(point.x, point.y);
      if (index === 0) {
        ctx.moveTo(p.x, p.y);
      } else {
        ctx.lineTo(p.x, p.y);
      }
    });
    ctx.stroke();
  }

  anchors.forEach((anchor) => {
    const p = toCanvas(anchor.x, anchor.y);
    ctx.fillStyle = anchorColors[anchor.anchor_id] || "#c56b2b";
    ctx.beginPath();
    ctx.arc(p.x, p.y, 10, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#1d2a34";
    ctx.font = "14px sans-serif";
    ctx.fillText(anchor.anchor_id, p.x + 12, p.y - 12);
  });

  if (estimate?.x != null && estimate?.y != null) {
    const p = toCanvas(estimate.x, estimate.y);
    ctx.fillStyle = "#111";
    ctx.beginPath();
    ctx.arc(p.x, p.y, 11, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(17,17,17,0.2)";
    ctx.lineWidth = 8;
    ctx.beginPath();
    ctx.arc(p.x, p.y, 22, 0, Math.PI * 2);
    ctx.stroke();
  }
}

function renderRssiChart(history) {
  const canvas = document.getElementById("rssiCanvas");
  const ctx = canvas.getContext("2d");
  const padding = 34;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = "rgba(29,42,52,0.18)";
  ctx.strokeRect(padding, padding, canvas.width - padding * 2, canvas.height - padding * 2);

  const anchors = ["A1", "A2", "A3", "A4"];
  const plotWidth = canvas.width - padding * 2;
  const plotHeight = canvas.height - padding * 2;
  const minRssi = -90;
  const maxRssi = -30;
  const values = history.slice(-60);
  if (!values.length) {
    return;
  }

  anchors.forEach((anchorId) => {
    ctx.beginPath();
    ctx.lineWidth = 2;
    ctx.strokeStyle = anchorColors[anchorId];
    let moved = false;
    values.forEach((entry, index) => {
      const value = entry.rssis?.[anchorId];
      if (value == null) {
        return;
      }
      const x = padding + (index / Math.max(values.length - 1, 1)) * plotWidth;
      const y = padding + ((maxRssi - value) / (maxRssi - minRssi)) * plotHeight;
      if (!moved) {
        ctx.moveTo(x, y);
        moved = true;
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.stroke();
  });
}

document.getElementById("startSim").addEventListener("click", () => postJson("/api/sim/start"));
document.getElementById("stopSim").addEventListener("click", () => postJson("/api/sim/stop"));
document.getElementById("clearTruth").addEventListener("click", () =>
  postJson("/api/truth", { x: null, y: null, tag_id: "T1" })
);
document.getElementById("truthForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const x = parseFloat(document.getElementById("truthX").value);
  const y = parseFloat(document.getElementById("truthY").value);
  postJson("/api/truth", { x, y, tag_id: "T1" });
});

refresh();
setInterval(refresh, 1000);

