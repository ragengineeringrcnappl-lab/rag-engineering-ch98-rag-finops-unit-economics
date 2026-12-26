import React, { useState } from "react";
import { control } from "../api.js";

const PERIOD = "2026-12";

export default function Finance({ session }) {
  const [alloc, setAlloc] = useState(null);
  const [recon, setRecon] = useState(null);
  const [csv, setCsv] = useState("");
  const [msg, setMsg] = useState("");
  const roles = session?.roles || [];

  if (!session) return <p className="muted">Sign in as a FinOps analyst or finance controller.</p>;
  if (!roles.some((r) => ["finops_analyst", "finance_controller", "auditor"].includes(r))) {
    return <div className="card"><p>Chargeback and reconciliation are for FinOps and finance roles.</p></div>;
  }

  async function allocate() {
    const r = await control.allocate(session.token, PERIOD);
    setAlloc(r.data); setMsg(r.ok ? "Shared pool allocated (idempotent)." : r.data?.detail);
  }
  async function reconcile(duplicate = false) {
    let lines = null;
    if (duplicate) {
      const inv = await control.invoice(session.token, PERIOD);
      const first = inv.data.lines[0];
      lines = [...inv.data.lines, { ...first }];
    }
    const r = await control.reconcile(session.token, PERIOD, lines);
    setRecon(r.data); setMsg(r.ok ? `Reconciliation ${r.data.status}.` : r.data?.detail);
  }
  async function exportCsv() {
    const r = await control.chargeback(session.token, PERIOD);
    setCsv(typeof r.data === "string" ? r.data : JSON.stringify(r.data, null, 2));
  }

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Chargeback and reconciliation</h1>
        <p>Period close runs in order: allocate the shared pool, reconcile the ledger to the invoice within a declared tolerance, then export chargeback.</p>
      </header>
      {msg && <div className="banner fade-in">{msg}</div>}
      <div className="close-steps">
        <button className="btn" onClick={allocate} disabled={!roles.includes("finops_analyst")}>1. Allocate shared pool</button>
        <button className="btn" onClick={() => reconcile(false)} disabled={!roles.includes("finance_controller")}>2. Reconcile to invoice</button>
        <button className="btn" onClick={() => reconcile(true)} disabled={!roles.includes("finance_controller")}>Reconcile with a duplicated line</button>
        <button className="btn primary" onClick={exportCsv}>3. Chargeback export</button>
      </div>
      <p className="small muted">Tolerance rule: a resource reconciles when |billed minus ledger| is at most the larger of 0.5 percent of billed and 0.01 USD, both inclusive.</p>

      {alloc && (
        <div className="card fade-in table-wrap">
          <h3>Shared pool allocation</h3>
          <p className="small">Pool <b>{alloc.pool}</b> allocated <b>{alloc.allocated_total}</b>. Split by request share, so the amounts add up exactly.</p>
          <table><thead><tr><th>Tenant</th><th>Amount</th></tr></thead>
            <tbody>{alloc.allocations.map((a) => <tr key={a.tenant_id}><td>{a.tenant_id}</td><td className="mono small">{a.cost}</td></tr>)}</tbody></table>
        </div>
      )}

      {recon && (
        <div className="card fade-in table-wrap">
          <div className="verdict-row"><h3>Reconciliation</h3><span className={`pill ${recon.status === "pass" ? "ok" : "bad"}`}>{recon.status}</span></div>
          <p className="small">Ledger <b>{recon.total_ledger}</b> · billed <b>{recon.total_billed}</b> · variance <b>{recon.total_variance}</b> · invoice source: {recon.invoice_source}</p>
          {recon.duplicate_invoice_lines.length > 0 && <p className="small"><span className="pill bad">duplicate lines</span> {recon.duplicate_invoice_lines.join(", ")} counted once</p>}
          {recon.missing_in_invoice.length > 0 && <p className="small"><span className="pill bad">not billed</span> {recon.missing_in_invoice.join(", ")}</p>}
          {recon.missing_in_ledger.length > 0 && <p className="small"><span className="pill bad">not in ledger</span> {recon.missing_in_ledger.join(", ")}</p>}
          <table>
            <thead><tr><th>Resource</th><th>Ledger</th><th>Billed</th><th>Variance</th><th>Tolerance</th><th></th></tr></thead>
            <tbody>{recon.rows.map((r, i) => (
              <tr key={r.resource_type} className="row-in" style={{ animationDelay: `${i * 50}ms` }}>
                <td>{r.resource_type}</td><td className="mono small">{r.ledger}</td><td className="mono small">{r.billed}</td>
                <td className="mono small">{r.variance}</td><td className="mono small">{r.tolerance}</td>
                <td>{r.within_tolerance ? <span className="pill ok">within</span> : <span className="pill bad">outside</span>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}

      {csv && (
        <div className="card fade-in">
          <div className="verdict-row">
            <h3>Chargeback export (CSV)</h3>
            <a className="btn" href={`data:text/csv;charset=utf-8,${encodeURIComponent(csv)}`} download={`chargeback-${PERIOD}.csv`}>Download</a>
          </div>
          <pre className="json">{csv.split("\n").slice(0, 24).join("\n")}{csv.split("\n").length > 24 ? "\n..." : ""}</pre>
        </div>
      )}
    </section>
  );
}
