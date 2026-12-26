// Thin client for both services. Paths go through the nginx prefixes /api/control and /api/data.
const CONTROL = "/api/control";
const DATA = "/api/data";

async function call(base, path, { method = "GET", token, body, text = false } = {}) {
  const headers = { Accept: text ? "text/csv, application/json" : "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    const response = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const raw = await response.text();
    let data = raw;
    try { data = raw ? JSON.parse(raw) : null; } catch { data = raw; }
    return { ok: response.ok, status: response.status, data };
  } catch (error) {
    return { ok: false, status: 0, data: { detail: `network error: ${error.message}` } };
  }
}

export const control = {
  login: (user_id) => call(CONTROL, "/v1/auth/login", { method: "POST", body: { user_id } }),
  tenants: (t) => call(CONTROL, "/v1/tenants", { token: t }),
  rateCardActive: (t) => call(CONTROL, "/v1/rate-cards/active", { token: t }),
  rateCards: (t) => call(CONTROL, "/v1/rate-cards", { token: t }),
  createRateCard: (t, content, activate = false) =>
    call(CONTROL, "/v1/rate-cards", { method: "POST", token: t, body: { content, activate } }),
  policy: (t) => call(CONTROL, "/v1/policies/active", { token: t }),
  routes: (t) => call(CONTROL, "/v1/routes", { token: t }),
  putRoute: (t, route) => call(CONTROL, "/v1/routes", { method: "PUT", token: t, body: route }),
  budgets: (t, period) => call(CONTROL, `/v1/budgets?period=${period}`, { token: t }),
  budgetStatus: (t, tenant, period) => call(CONTROL, `/v1/budgets/${tenant}/${period}/status`, { token: t }),
  setBudget: (t, tenant, period, amount) =>
    call(CONTROL, `/v1/budgets/${tenant}/${period}`, { method: "PUT", token: t, body: { amount } }),
  approve: (t, tenant, period, amount, reason) =>
    call(CONTROL, `/v1/budgets/${tenant}/${period}/approvals`, { method: "POST", token: t, body: { amount, reason } }),
  forecast: (t, period) => call(CONTROL, `/v1/forecast/${period}`, { token: t }),
  invoice: (t, period) => call(CONTROL, `/v1/provider-invoices/${period}`, { token: t }),
  reconcile: (t, period, lines) =>
    call(CONTROL, `/v1/reconciliations/${period}`, { method: "POST", token: t, body: lines ? { lines } : {} }),
  allocate: (t, period) => call(CONTROL, `/v1/shared-costs/${period}/allocations`, { method: "POST", token: t }),
  chargeback: (t, period, tenant) =>
    call(CONTROL, `/v1/chargeback/${period}${tenant ? `?tenant_id=${tenant}` : ""}`, { token: t, text: true }),
  dashboard: (t, period, tenant) =>
    call(CONTROL, `/v1/dashboard/unit-economics?period=${period}${tenant ? `&tenant_id=${tenant}` : ""}`, { token: t }),
  audit: (t) => call(CONTROL, "/v1/audit/events?limit=200", { token: t }),
  openapi: () => call(CONTROL, "/openapi.json"),
  health: () => call(CONTROL, "/health"),
};

export const data = {
  query: (t, body) => call(DATA, "/v1/query", { method: "POST", token: t, body }),
  telemetry: (t, records) => call(DATA, "/v1/telemetry/usage", { method: "POST", token: t, body: { records } }),
  ingest: (t) => call(DATA, "/v1/ingest", { method: "POST", token: t }),
  usage: (t) => call(DATA, "/v1/usage/recent", { token: t }),
  corpus: (t) => call(DATA, "/v1/corpus/status", { token: t }),
  openapi: () => call(DATA, "/openapi.json"),
  health: () => call(DATA, "/health"),
};
