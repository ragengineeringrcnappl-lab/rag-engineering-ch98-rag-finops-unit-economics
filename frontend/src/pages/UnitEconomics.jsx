import React, { useEffect, useState } from "react";
import { control } from "../api.js";
import Counter from "../components/Counter.jsx";

const PERIOD = "2026-12";

export default function UnitEconomics({ session }) {
  const [dash, setDash] = useState(null);
  const [error, setError] = useState("");
  const [tenants, setTenants] = useState([]);
  const [tenant, setTenant] = useState("");
  const platform = session?.roles?.some((r) => ["finops_analyst", "finance_controller", "auditor"].includes(r));

  useEffect(() => {
    if (!session?.token || !platform) return;
    control.tenants(session.token).then((r) => r.ok && setTenants(r.data.tenants));
  }, [session?.token, platform]);

  useEffect(() => {
    if (!session?.token) return;
    setDash(null);
    control.dashboard(session.token, PERIOD, tenant || null).then((r) => {
      if (r.ok) { setDash(r.data); setError(""); } else setError(r.data?.detail || "could not load");
    });
  }, [session?.token, tenant]);

  if (!session) return <p className="muted">Sign in to view unit economics.</p>;
  if (error) return <div className="card"><p>{error}</p></div>;
  if (!dash) return <div className="card shimmer"><p className="muted">Loading unit economics...</p></div>;

  const t = dash.totals, u = dash.unit_economics, ct = dash.cost_types;
  const total = Number(dash.totals.cost_unrounded) || 0;
  const share = (v) => (total > 0 ? (Number(v) / total) * 100 : 0);
  const maxProduct = Math.max(0.000001, ...dash.per_product.map((p) => Number(p.cost)));
  const maxDay = Math.max(1, ...dash.per_day.map((d) => d.requests));
  const points = dash.per_day.map((d, i) => `${(i / Math.max(1, dash.per_day.length - 1)) * 300},${70 - (d.requests / maxDay) * 62}`).join(" ");

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Unit economics</h1>
        <p>{PERIOD} · {dash.scope}. Cost per successful grounded answer is the headline metric. Cost per token hides retrieval, storage and overhead.</p>
      </header>
      {platform && (
        <div className="toolbar">
          <label className="small muted">Tenant
            <select value={tenant} onChange={(e) => setTenant(e.target.value)} aria-label="tenant filter">
              <option value="">All tenants</option>
              {tenants.filter((x) => x.tenant_id !== "unattributed").map((x) => <option key={x.tenant_id} value={x.tenant_id}>{x.name}</option>)}
            </select>
          </label>
        </div>
      )}
      <div className="stat-grid">
        <Stat label="Total cost (USD)" value={<Counter value={t.cost} decimals={2} prefix="$" />} hint="rounded to cents" />
        <Stat label="Requests" value={<Counter value={t.requests} />} hint={`${t.grounded_answers} grounded, ${t.refused_answers} refused`} />
        <Stat label="Cost per request" value={<Counter value={u.cost_per_request} decimals={6} prefix="$" />} />
        <Stat label="Cost per grounded answer" value={<Counter value={u.cost_per_successful_grounded_answer} decimals={6} prefix="$" />} highlight />
        <Stat label="Cost per user" value={<Counter value={u.cost_per_user} decimals={4} prefix="$" />} hint={`${t.distinct_users} users`} />
        <Stat label="Attribution complete" value={<Counter value={dash.attribution.attribution_completeness_percent} decimals={1} suffix="%" />} hint={`${dash.attribution.not_fully_attributed_requests} partial, rejected or unattributed`} />
      </div>

      <div className="grid-2">
        <div className="card fade-in">
          <h3>Cost by basis</h3>
          <p className="small muted">Direct measured, allocated shared and estimated are kept apart on purpose.</p>
          <div className="stack-bar" role="img" aria-label="cost type split">
            <span className="seg measured" style={{ width: `${share(ct.direct_measured)}%` }} />
            <span className="seg allocated" style={{ width: `${share(ct.allocated_shared)}%` }} />
            <span className="seg estimated" style={{ width: `${share(ct.estimated)}%` }} />
          </div>
          <ul className="legend">
            <li><i className="dot measured" /> Direct measured <b>${Number(ct.direct_measured).toFixed(6)}</b></li>
            <li><i className="dot allocated" /> Allocated shared <b>${Number(ct.allocated_shared).toFixed(6)}</b></li>
            <li><i className="dot estimated" /> Estimated <b>${Number(ct.estimated).toFixed(6)}</b></li>
          </ul>
        </div>
        <div className="card fade-in">
          <h3>Requests per day</h3>
          <svg className="spark" viewBox="0 0 300 80" preserveAspectRatio="none" role="img" aria-label="requests per day">
            <polyline className="spark-line" points={points} />
            {dash.per_day.map((d, i) => (
              <circle key={d.day} className="spark-dot" style={{ animationDelay: `${i * 40}ms` }}
                cx={(i / Math.max(1, dash.per_day.length - 1)) * 300} cy={70 - (d.requests / maxDay) * 62} r="2.6" />
            ))}
          </svg>
          <p className="small muted">{dash.per_day.length} active days in {PERIOD}</p>
        </div>
      </div>

      <div className="card fade-in">
        <h3>Cost by product</h3>
        {dash.per_product.map((p, i) => (
          <div key={p.product_id} className="bar-row">
            <span className="bar-label mono small">{p.product_id}</span>
            <div className="bar-track"><div className="bar-fill" style={{ width: `${(Number(p.cost) / maxProduct) * 100}%`, animationDelay: `${i * 80}ms` }} /></div>
            <span className="mono small">${Number(p.cost).toFixed(6)}</span>
          </div>
        ))}
      </div>
      <div className="card explain-card fade-in">
        <h3>How to read this</h3>
        <p>Cost per grounded answer divides all cost in scope by the answers that passed grounding. A refused or blocked request still costs something, so the metric shows waste as well as spend. Unattributed cost is kept in the totals and shown here, so nothing disappears from the books.</p>
      </div>
    </section>
  );
}

function Stat({ label, value, hint, highlight }) {
  return (
    <div className={`stat fade-in ${highlight ? "highlight" : ""}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="small muted">{hint}</div>}
    </div>
  );
}
