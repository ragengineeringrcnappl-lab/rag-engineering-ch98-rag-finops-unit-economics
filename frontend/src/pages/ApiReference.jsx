import React, { useEffect, useState } from "react";
import { control, data } from "../api.js";

// Renders the live OpenAPI documents of both services, so the UI and Swagger never disagree.
function endpoints(spec, service) {
  if (!spec?.paths) return [];
  return Object.entries(spec.paths).flatMap(([path, methods]) =>
    Object.entries(methods).map(([method, op]) => ({
      service, method: method.toUpperCase(), path, summary: op.summary || "", description: op.description || "",
      tags: op.tags || [], auth: JSON.stringify(op.parameters || []).includes("authorization") || (op.security || []).length > 0 ? "bearer" : "none",
      responses: Object.keys(op.responses || {}),
    }))
  );
}

export default function ApiReference() {
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState(null);
  useEffect(() => {
    Promise.all([control.openapi(), data.openapi()]).then(([c, d]) => {
      setRows([...endpoints(c.data, "control"), ...endpoints(d.data, "data")]);
    });
  }, []);
  const shown = rows.filter((r) => `${r.method} ${r.path} ${r.summary} ${r.tags.join(" ")}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <section>
      <header className="page-head">
        <h1>API reference</h1>
        <p>Generated from the running services' OpenAPI documents. Interactive docs: <a href="http://localhost:8114/docs" target="_blank" rel="noreferrer">control Swagger</a> · <a href="http://localhost:8115/docs" target="_blank" rel="noreferrer">data Swagger</a>.</p>
      </header>
      <input className="search" placeholder="Filter by method, path, tag or summary" value={filter} onChange={(e) => setFilter(e.target.value)} />
      <div className="api-list">
        {shown.map((r) => {
          const key = `${r.service}-${r.method}-${r.path}`;
          return (
            <div key={key} className="card api-row fade-in" onClick={() => setOpen(open === key ? null : key)}>
              <div className="api-head">
                <span className={`method ${r.method.toLowerCase()}`}>{r.method}</span>
                <span className="mono">{r.path}</span>
                <span className="svc">{r.service}</span>
                {r.auth === "bearer" && <span className="lock" title="requires bearer token">🔒</span>}
                <span className="muted">{r.summary}</span>
              </div>
              {open === key && (
                <div className="api-body">
                  <p>{r.description || "No description."}</p>
                  <div className="chips">
                    {r.tags.map((t) => <span key={t} className="chip subtle">{t}</span>)}
                    {r.responses.map((code) => <span key={code} className="chip">{code}</span>)}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
      {rows.length === 0 && <p className="muted">Loading API documents. Start the services with docker compose up.</p>}
    </section>
  );
}
