import React, { useEffect, useState } from "react";
import { control } from "../api.js";
import Gauge from "../components/Gauge.jsx";

const PERIOD = "2026-12";

export default function Budgets({ session }) {
  const [rows, setRows] = useState([]);
  const [forecast, setForecast] = useState([]);
  const [msg, setMsg] = useState("");
  const [amounts, setAmounts] = useState({});
  const [reason, setReason] = useState("Quarter-end campaign, approved by finance");
  const isFinance = session?.roles?.includes("finance_controller");
  const isFinOps = session?.roles?.some((r) => ["finops_analyst", "auditor"].includes(r));

  function load() {
    if (!session) return;
    control.budgets(session.token, PERIOD).then(async (r) => {
      if (!r.ok) { setMsg(r.data?.detail || "could not load budgets"); return; }
      const statuses = await Promise.all(r.data.map((b) => control.budgetStatus(session.token, b.tenant_id, PERIOD)));
      setRows(r.data.map((b, i) => ({ ...b, status: statuses[i].data })));
    });
    if (isFinOps || isFinance) control.forecast(session.token, PERIOD).then((r) => r.ok && setForecast(r.data));
  }
  useEffect(load, [session?.token]);

  if (!session) return <p className="muted">Sign in to view budgets.</p>;

  async function approve(tenant) {
    const r = await control.approve(session.token, tenant, PERIOD, "0.05", reason);
    setMsg(r.ok ? `Approved 0.05 extra for ${tenant}. Audited.` : `Refused: ${r.data?.detail}`);
    load();
  }
  async function setBudget(tenant) {
    const r = await control.setBudget(session.token, tenant, PERIOD, amounts[tenant]);
    setMsg(r.ok ? `Budget for ${tenant} set to ${r.data.amount}.` : `Refused: ${r.data?.detail}`);
    load();
  }

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Budgets and forecast</h1>
        <p>{PERIOD}. The soft limit warns; the budget itself exhausts the tenant and triggers the policy action. The forecast is a linear run-rate.</p>
      </header>
      {msg && <div className="banner fade-in">{msg}</div>}
      <div className="budget-grid">
        {rows.map((b, i) => (
          <div key={b.tenant_id} className="card budget-card fade-in" style={{ animationDelay: `${i * 80}ms` }}>
            <div className="verdict-row">
              <h3>{b.tenant_id}</h3>
              {b.status && <span className={`pill ${b.status.state === "ok" ? "ok" : b.status.state === "warn" ? "warn" : "bad"}`}>{b.status.state}</span>}
            </div>
            {b.status && (
              <>
                <Gauge budget={b.status.budget} actual={b.status.actual} threshold={b.status.threshold} forecast={b.status.forecast} state={b.status.state} />
                <p className="small">Action <b>{b.status.action}</b>. Approved overrun {Number(b.approved_overrun).toFixed(6)}.</p>
                <p className="small muted">{b.status.reason}</p>
              </>
            )}
            {isFinance && (
              <div className="form-row">
                <input aria-label={`budget ${b.tenant_id}`} placeholder="new amount" value={amounts[b.tenant_id] ?? ""} onChange={(e) => setAmounts({ ...amounts, [b.tenant_id]: e.target.value })} />
                <button className="btn" onClick={() => setBudget(b.tenant_id)} disabled={!amounts[b.tenant_id]}>Set budget</button>
                <button className="btn primary" onClick={() => approve(b.tenant_id)}>Approve 0.05 overrun</button>
              </div>
            )}
          </div>
        ))}
      </div>
      {isFinance && (
        <div className="card form-card">
          <label className="small muted">Approval reason (audited)
            <input aria-label="approval reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
        </div>
      )}
      {forecast.length > 0 && (
        <div className="card table-wrap fade-in">
          <h3>Forecast and variance</h3>
          <table>
            <thead><tr><th>Tenant</th><th>Actual</th><th>Forecast</th><th>Budget</th><th>Variance to budget</th><th>Projected breach</th></tr></thead>
            <tbody>{forecast.map((f) => (
              <tr key={f.tenant_id}><td>{f.tenant_id}</td><td className="mono small">{f.actual}</td><td className="mono small">{f.forecast}</td><td className="mono small">{f.budget}</td><td className="mono small">{f.variance_to_budget}</td><td>{f.projected_breach ? <span className="pill warn">yes</span> : <span className="pill ok">no</span>}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
