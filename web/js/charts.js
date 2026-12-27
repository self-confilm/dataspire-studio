/** Reusable Chart.js wrapper with automatic instance cleanup and dark theme defaults. */

const activeCharts = new Map();

export function destroyAllCharts() {
  for (const chart of activeCharts.values()) {
    chart.destroy();
  }
  activeCharts.clear();
}

export function renderChart(canvasId, config) {
  if (typeof Chart === "undefined") return null;
  const el = document.getElementById(canvasId);
  if (!el) return null;
  if (activeCharts.has(canvasId)) {
    activeCharts.get(canvasId).destroy();
  }
  const merged = {
    ...config,
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { color: "#cbd5e1", font: { size: 12 } } },
        ...(config.options?.plugins || {}),
      },
      scales: config.options?.scales || {
        x: { ticks: { color: "#94a3b8", maxRotation: 45 }, grid: { color: "rgba(51,65,85,0.35)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.35)" } },
      },
      ...(config.options || {}),
    },
  };
  const instance = new Chart(el, merged);
  activeCharts.set(canvasId, instance);
  return instance;
}
