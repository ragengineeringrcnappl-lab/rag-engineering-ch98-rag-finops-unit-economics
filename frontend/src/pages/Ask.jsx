import React, { useEffect, useState } from "react";
import { control, data } from "../api.js";
import Gauge from "../components/Gauge.jsx";
import Stepper from "../components/Stepper.jsx";

const EXAMPLES = {
  "tn-acme": ["How long after purchase can an annual plan be refunded in full?", "How many rows can one dashboard export file contain?", "What is the weekly fishing forecast for Lisbon?"],
  "tn-brightpath": ["How many weeks of paid parental leave are offered?", "What is the meal expense limit per day?"],
  "tn-cobalt": ["When is a delayed shipment escalated to the duty dispatcher?", "How many hours may a driver drive in one day?"],
  "tn-delta": ["What are the store opening hours?"],
};

export default function Ask({ session }) {
  const [products, setProducts] = useState({});
  const [product, setProduct] = useState("");
  const [workflow, setWorkflow] = useState("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!session) return;
    control.tenants(session.token).then((r) => {
      if (!r.ok) return;
      const mine = Object.entries(r.data.products).filter(([, p]) => p.tenant_id === session.tenant_id);
      const map = Object.fromEntries(mine);
      setProducts(map);
      const first = mine[0];
      if (first) { setProduct(first[0]); setWorkflow(first[1].workflows[0] || ""); }
      setQuestion((EXAMPLES[session.tenant_id] || [""])[0]);
      setResult(null);
    });
  }, [session?.token]);

  if (!session) return <p className="muted">Sign in as a tenant user to ask a metered question.</p>;
  const canAsk = session.roles.some((r) => ["end_user", "tenant_admin", "product_manager"].includes(r));
  if (!canAsk) return <div className="card"><p>Platform roles do not ask tenant questions. Use the dashboards. (The gate refuses this on purpose.)</p></div>;

  async function ask() {
    setBusy(true);
    const r = await data.query(session.token, { question, product_id: product || null, workflow_id: workflow || null, top_k: 3 });
    setResult({ status: r.status, body: r.data && typeof r.data === "object" ? r.data : { reason: String(r.data) } });
    setBusy(false);
  }

  const body = result?.body || {};
  const steps = buildSteps(result);
  const tone = result ? (result.status === 200 ? "ok" : result.status === 202 || result.status === 402 || result.status === 429 ? "warn" : "bad") : "";

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Ask (metered)</h1>
        <p>Every question is priced and budget-gated before retrieval. The budget gate can change only the generator model. Access and grounding always run.</p>
      </header>
      <div className="card form-card">
        <div className="form-row">
          <label className="small muted">Product
            <select aria-label="product" value={product} onChange={(e) => { setProduct(e.target.value); setWorkflow(products[e.target.value]?.workflows[0] || ""); }}>
              {Object.keys(products).map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </label>
          <label className="small muted">Workflow
            <select aria-label="workflow" value={workflow} onChange={(e) => setWorkflow(e.target.value)}>
              {(products[product]?.workflows || []).map((w) => <option key={w} value={w}>{w}</option>)}
            </select>
          </label>
        </div>
        <textarea aria-label="question" value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} />
        <div className="examples">
          {(EXAMPLES[session.tenant_id] || []).map((ex) => (
            <button key={ex} className="example" onClick={() => setQuestion(ex)}>{ex}</button>
          ))}
        </div>
        <button className="btn primary" onClick={ask} disabled={busy || question.trim().length < 3}>{busy ? "Asking..." : "Ask"}</button>
      </div>

      {result && (
        <div className="grid-2">
          <div className={`card answer-card fade-in ${tone}`}>
            <div className="verdict-row">
              <span className={`pill ${tone}`}>HTTP {result.status}</span>
              <span className="pill subtle">{body.outcome || "no outcome"}</span>
              <span className="pill subtle">{body.attribution_status || "-"}</span>
            </div>
            {body.answer ? <p className="answer-text">{body.answer}</p> : <p className="muted">{body.reason}</p>}
            {body.citations?.length > 0 && (
              <div className="citations">{body.citations.map((c) => <span key={c.doc_id} className="cite">[{c.number}] {c.title}</span>)}</div>
            )}
            <div className="small muted">Model: {body.model_id || "not called"} · Usage record {body.usage_id?.slice(0, 12) || "-"}</div>
          </div>
          <div className="card fade-in">
            <h3>Budget decision</h3>
            {body.budget ? (
              <>
                <Gauge budget={body.budget.budget} actual={body.budget.actual} threshold={body.budget.threshold} forecast={body.budget.forecast} state={body.budget.state} />
                <p><span className={`pill ${body.budget.state === "ok" ? "ok" : body.budget.state === "warn" ? "warn" : "bad"}`}>{body.budget.state}</span> action <b>{body.budget.action}</b>{body.budget.route_model ? ` to ${body.budget.route_model}` : ""}</p>
                <p className="small muted">{body.budget.reason}</p>
                <p className="small mono">policy {body.budget.policy_version} · rate card {body.budget.rate_card_version}</p>
              </>
            ) : <p className="muted">No decision: the control plane did not answer, so the request failed closed.</p>}
          </div>
        </div>
      )}

      {result && (
        <div className="grid-2">
          <div className="card fade-in">
            <h3>Pipeline</h3>
            <Stepper steps={steps} />
          </div>
          <div className="card fade-in table-wrap">
            <h3>Cost lines written to the ledger</h3>
            {body.cost_lines?.length ? (
              <table>
                <thead><tr><th>Resource</th><th>Quantity</th><th>Cost</th><th>Basis</th></tr></thead>
                <tbody>{body.cost_lines.map((l) => (
                  <tr key={l.resource_type}><td>{l.resource_type}</td><td className="mono small">{l.quantity}</td><td className="mono small">${Number(l.cost).toFixed(6)}</td><td><span className="chip">{l.cost_type}</span></td></tr>
                ))}</tbody>
              </table>
            ) : <p className="muted">No cost lines: the request was refused before any model call. It is still recorded.</p>}
            <p className="small"><b>Total ${Number(body.total_cost || 0).toFixed(6)}</b></p>
          </div>
        </div>
      )}
    </section>
  );
}

function buildSteps(result) {
  if (!result) return [];
  const b = result.body || {};
  const names = ["Identity", "Attribution", "Budget gate", "Access", "Retrieval", "Generation", "Grounding", "Metering", "Audit"];
  const notes = {
    Identity: "token claims and role", "Budget gate": b.budget ? `${b.budget.state} to ${b.budget.action}` : "control plane decision",
    Attribution: b.attribution_status || "tags resolved", Access: "tenant scope checked", Retrieval: "tenant-scoped pgvector search",
    Generation: b.model_id ? `answer with ${b.model_id}` : "not called", Grounding: b.grounded ? "citations verified" : "no verifiable citation",
    Metering: "usage row and cost lines in one transaction", Audit: "append-only outcome row",
  };
  // Where the workflow stopped. Metering and audit always run, so every request leaves evidence.
  const budgetHalts = ["blocked_tenant", "approval_required", "rate_limited", "queued", "budget_unavailable"];
  let haltAt = null;
  if (b.outcome === "denied") haltAt = 0;
  else if (budgetHalts.includes(b.outcome)) haltAt = 2;
  else if (b.outcome === "refused_ungrounded") haltAt = 6;
  return names.map((name, i) => {
    let status = "done";
    if (haltAt !== null && i === haltAt) status = "blocked";
    else if (haltAt !== null && i > haltAt && i < 7) status = "skipped";
    if (!result.body?.outcome && i > 0) status = "pending";
    return { name, status, note: notes[name] };
  });
}
