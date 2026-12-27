/** Typed API client & auto-reconnecting WebSocket helper for DataSpire Studio. */

export async function apiGet(path) {
  const res = await fetch(path);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function apiPost(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

export function fmtBRL(val) {
  if (val === null || val === undefined) return "-";
  return `R$ ${Number(val).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export function fmtNum(val) {
  if (val === null || val === undefined) return "-";
  return Number(val).toLocaleString("en-US");
}

export function riskBadge(tier) {
  const cls = `badge badge-${(tier || "low").toLowerCase()}`;
  return `<span class="${cls}">${tier}</span>`;
}
