import React, { useEffect, useState } from "react";
import { data } from "../api.js";
import Counter from "../components/Counter.jsx";

export default function Telemetry({ session }) {
  const [result, setResult] = useState(null);
  const [corpus, setCorpus] = useState(null);
  const [recent, setRecent] = useState(null);
  const [ingest, setIngest] = useState(null);
  const [msg, setMsg] = useState("");
  const isPlatform = session?.roles?.includes("platform_engineer");
  const isAdmin = session?.roles?.includes("tenant_admin");

  useEffect(() => {
    if (!session) return;
    data.corpus(session.token).then((r) => r.ok && setCorpus(r.data.tenants));
    if (!isPlatform) data.usage(session.token).then((r) => r.ok && setRecent(r.data.records));
  }, [session?.token]);

  if (!session) return <p className="muted">Sign in as a platform engineer to send telemetry, or a tenant admin to ingest a corpus.</p>;

  async function sendBatch() {
    const id = `ui-${Date.now()}`;
    const base = { tenant_id: "tn-acme", product_id: "prod-insights", workflow_id: "wf-qa", user_id: "end-acme",
      model_id: "gpt-4o", embedding_model: "local-hash-1536", input_tokens: 320, output_tokens: 95, embedding_units: 24,
      retrieval_count: 1, rerank_units: 3, duration_ms: 180, network_bytes: 4100, outcome: "grounded",
      occurred_at: "2026-12-20T09:30:00+00:00" };
    const records = [
      { ...base, request_id: id },
      { ...base, request_id: id },
      { ...base, request_id: `${id}-b`, product_id: "prod-hrhelp", workflow_id: "wf-policy-qa" },
    ];
    const r = await data.telemetry(session.token, records);
    setResult(r.ok ? r.data : { error: r.data?.detail || "refused" });
  }
  async function runIngest() {
    const r = await data.ingest(session.token);
    setIngest(r.ok ? r.data.runs : []);
    setMsg(r.ok ? "Corpus ingested. One usage record per tenant run." : `Refused: ${r.data?.detail}`);
  }

  return (
    <section>
      <header className="page-head fade-in">
        <h1>Telemetry and ingestion</h1>
        <p>Gateways report usage here. Re-sending a record is a duplicate and writes no cost. The same request id with different content is a conflict. Ingestion is metered too.</p>
      </header>
      {msg && <div className="banner fade-in">{msg}</div>}
      <div className="grid-2">
        <div className="card fade-in">
          <h3>Usage telemetry</h3>
          {isPlatform ? (
            <>
              <p className="small muted">Sends one new record, the same record again (a duplicate), and one record that claims another tenant's product (tag rejected).</p>
              <button className="btn primary" onClick={sendBatch}>Send sample batch</button>
              {result && !result.error && (
                <div className="counts">
                  <div><Counter value={result.recorded} /><span>recorded</span></div>
                  <div><Counter value={result.duplicates} /><span>duplicates</span></div>
                  <div><Counter value={result.conflicts} /><span>conflicts</span></div>
                  <div><Counter value={result.rejected} /><span>rejected</span></div>
                </div>
              )}
              {result?.results && <ul className="legend small">{result.results.map((x, i) => <li key={i}><span className="mono">{x.request_id}</span> {x.status}, {x.attribution_status}</li>)}</ul>}
              {result?.error && <p className="muted">{result.error}</p>}
            </>
          ) : <p className="muted">Platform engineers send telemetry. Tenant tokens may report only their own tenant.</p>}
        </div>
        <div className="card fade-in">
          <h3>Corpus ingestion</h3>
          <p className="small muted">Chunk with LangChain's recursive splitter, embed, store in pgvector. Metered as one record per run.</p>
          {isAdmin || isPlatform ? <button className="btn primary" onClick={runIngest}>Run corpus ingestion</button> : <p className="muted">Tenant admins and platform engineers may ingest.</p>}
          {ingest && ingest.map((run) => (
            <p key={run.tenant_id} className="small"><b>{run.tenant_id}</b>: {run.documents} documents, {run.chunks} chunks, charge {run.total_cost}</p>
          ))}
          {corpus && <table className="small"><thead><tr><th>Tenant</th><th>Documents</th><th>Chunks</th></tr></thead>
            <tbody>{corpus.map((t) => <tr key={t.tenant_id}><td>{t.tenant_id}</td><td>{t.documents}</td><td>{t.chunks}</td></tr>)}</tbody></table>}
        </div>
      </div>
      {recent && (
        <div className="card table-wrap fade-in">
          <h3>Recent usage for your tenant</h3>
          <table>
            <thead><tr><th>Request</th><th>Product</th><th>Workflow</th><th>Model</th><th>Outcome</th><th>Attribution</th><th>Rate version</th></tr></thead>
            <tbody>{recent.slice(0, 12).map((r) => (
              <tr key={r.usage_id}><td className="mono small">{r.request_id}</td><td>{r.product_id}</td><td>{r.workflow_id}</td><td className="mono small">{r.model_id}</td><td>{r.outcome}</td><td>{r.attribution_status}</td><td className="mono small">{r.rate_version}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
