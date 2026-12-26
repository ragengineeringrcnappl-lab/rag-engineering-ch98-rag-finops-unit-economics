import React, { useEffect, useState } from "react";
import { control } from "../api.js";

export default function Audit({ session }) {
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    if (!session) return;
    control.audit(session.token).then((r) => (r.ok ? setRows(r.data) : setError(r.data?.detail || "forbidden")));
  }, [session?.token]);

  if (!session) return <p className="muted">Sign in as the auditor to read the trail.</p>;
  if (error) return <div className="card"><p>{error}. The audit trail is read by auditors only.</p></div>;
  const shown = rows.filter((r) => `${r.action} ${r.decision} ${r.reason || ""} ${r.tenant_id || ""}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <section>
      <header className="page-head fade-in">
        <h1>Audit trail</h1>
        <p>Append-only. A database trigger rejects UPDATE and DELETE. Every charge, budget decision, approval and rejected tag is here, with its policy version.</p>
      </header>
      <input className="search" placeholder="Filter by action, decision, tenant or reason" value={filter} onChange={(e) => setFilter(e.target.value)} />
      <div className="card table-wrap fade-in">
        <table>
          <thead><tr><th>Time</th><th>Action</th><th>Decision</th><th>Tenant</th><th>Policy</th><th>Reason</th></tr></thead>
          <tbody>{shown.slice(0, 120).map((r, i) => (
            <tr key={r.id} className="row-in" style={{ animationDelay: `${Math.min(i, 20) * 25}ms` }}>
              <td className="mono small">{r.event_time.slice(11, 19)}</td>
              <td><span className="chip">{r.action}</span></td>
              <td>{r.decision}</td>
              <td className="mono small">{r.tenant_id || "-"}</td>
              <td className="mono small">{r.policy_version || "-"}</td>
              <td className="small">{r.reason || ""}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  );
}
