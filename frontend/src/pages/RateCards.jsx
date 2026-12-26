import React, { useEffect, useState } from "react";
import { control } from "../api.js";

export default function RateCards({ session }) {
  const [card, setCard] = useState(null);
  const [policy, setPolicy] = useState(null);
  const [routes, setRoutes] = useState([]);
  const [msg, setMsg] = useState("");

  function load() {
    if (!session) return;
    control.rateCardActive(session.token).then((r) => r.ok && setCard(r.data));
    control.policy(session.token).then((r) => r.ok && setPolicy(r.data));
    control.routes(session.token).then((r) => r.ok && setRoutes(r.data));
  }
  useEffect(load, [session?.token]);

  if (!session) return <p className="muted">Sign in to view rate cards and routes.</p>;
  const roles = session.roles || [];

  async function draftCard() {
    const content = JSON.parse(JSON.stringify(card));
    content.version = `rc-ui-${Date.now()}`;
    content.effective_from = "2026-12-27";
    content.model_rates["gpt-4o"].output_per_1k = (Number(content.model_rates["gpt-4o"].output_per_1k) * 1.1).toFixed(5);
    const r = await control.createRateCard(session.token, content, false);
    setMsg(r.ok ? `Draft ${r.data.version} created. It prices nothing until it is activated.` : `Refused: ${r.data?.detail}`);
  }
  async function toggleRoute(route) {
    const r = await control.putRoute(session.token, { ...route, approved: !route.approved });
    setMsg(r.ok ? `Route ${route.fallback_model} ${!route.approved ? "approved" : "withdrawn"}. Audited.` : `Refused: ${r.data?.detail}`);
    load();
  }

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Rate cards and routes</h1>
        <p>Unit prices are versioned. A new card prices only the records metered after activation. Routes are used only when the security owner has approved them and they are index-compatible.</p>
      </header>
      {msg && <div className="banner fade-in">{msg}</div>}
      {card && (
        <div className="grid-2">
          <div className="card table-wrap fade-in">
            <div className="verdict-row"><h3>Active rate card</h3><span className="pill subtle mono">{card.version}</span></div>
            <table>
              <thead><tr><th>Model</th><th>Input per 1K tokens</th><th>Output per 1K tokens</th></tr></thead>
              <tbody>{Object.entries(card.model_rates).map(([m, r], i) => (
                <tr key={m} className="row-in" style={{ animationDelay: `${i * 70}ms` }}><td className="mono small">{m}</td><td className="mono small">{r.input_per_1k}</td><td className="mono small">{r.output_per_1k}</td></tr>
              ))}</tbody>
            </table>
            <table>
              <thead><tr><th>Unit rate</th><th>Value</th></tr></thead>
              <tbody>{Object.entries(card.unit_rates).map(([k, v]) => <tr key={k}><td className="mono small">{k}</td><td className="mono small">{v}</td></tr>)}</tbody>
            </table>
            {roles.includes("finance_controller") && <button className="btn" onClick={draftCard}>Draft a card with +10% output price</button>}
          </div>
          <div className="card fade-in">
            <h3>Budget policy</h3>
            {policy && (
              <>
                <p className="small mono">{policy.version}</p>
                <p>Soft limit at <b>{Number(policy.soft_threshold_ratio) * 100}%</b> of the effective budget. Overrun cap <b>{Number(policy.max_overrun_ratio) * 100}%</b> of the budget.</p>
                <ul className="bullets">
                  <li>ok: <b>{policy.actions.ok}</b></li>
                  <li>warn: <b>{policy.actions.warn}</b></li>
                  <li>exhausted: <b>{policy.actions.exhausted}</b>, otherwise <b>{policy.exhausted_fallback}</b></li>
                  <li>rate limit: <b>{policy.rate_limit_per_minute}</b> requests per minute</li>
                </ul>
                <h4>Tenant overrides</h4>
                <ul className="bullets">{Object.entries(policy.tenant_overrides || {}).map(([t, o]) => <li key={t}>{t}: exhausted to <b>{o.exhausted}</b></li>)}</ul>
              </>
            )}
          </div>
        </div>
      )}
      <div className="card table-wrap fade-in">
        <h3>Lower-cost routes</h3>
        <table>
          <thead><tr><th>Primary</th><th>Fallback</th><th>Embedding model</th><th>Index</th><th>Approved</th><th></th></tr></thead>
          <tbody>{routes.map((r, i) => (
            <tr key={`${r.primary_model}-${r.fallback_model}`} className="row-in" style={{ animationDelay: `${i * 60}ms` }}>
              <td className="mono small">{r.primary_model}</td><td className="mono small">{r.fallback_model}</td>
              <td className="mono small">{r.embedding_model}</td><td className="mono small">{r.index_name}</td>
              <td>{r.approved ? <span className="pill ok">approved</span> : <span className="pill bad">not approved</span>}</td>
              <td>{roles.includes("security_owner") && <button className="btn small-btn" onClick={() => toggleRoute(r)}>{r.approved ? "Withdraw" : "Approve"}</button>}</td>
            </tr>
          ))}</tbody>
        </table>
        <p className="small muted">A route with a different index or embedding model is never used. That keeps retrieval and grounding identical.</p>
      </div>
    </section>
  );
}
