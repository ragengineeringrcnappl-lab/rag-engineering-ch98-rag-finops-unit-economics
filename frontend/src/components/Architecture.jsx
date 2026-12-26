import React from "react";

// Animated architecture of the FinOps flow. Dashes run along the arrows to show the data direction.
const NODES = [
  { id: "t", x: 10, y: 20, label: "Usage telemetry", sub: "gateways, questions" },
  { id: "a", x: 190, y: 20, label: "Attribution", sub: "tenant, product, workflow" },
  { id: "l", x: 370, y: 20, label: "Cost ledger", sub: "rate version, cost type" },
  { id: "b", x: 370, y: 130, label: "Budget engine", sub: "state, forecast, policy" },
  { id: "e", x: 190, y: 130, label: "Enforcement", sub: "warn, route, limit, approve" },
  { id: "d", x: 10, y: 130, label: "Dashboards and exports", sub: "per grounded answer, CSV" },
];
const EDGES = [["t", "a"], ["a", "l"], ["l", "b"], ["b", "e"], ["e", "d"]];

export default function Architecture() {
  const at = (id) => NODES.find((n) => n.id === id);
  return (
    <svg className="arch-svg" viewBox="0 0 560 210" role="img" aria-label="FinOps architecture">
      <defs>
        <linearGradient id="g1" x1="0" x2="1"><stop offset="0" stopColor="#6366f1" /><stop offset="1" stopColor="#14b8a6" /></linearGradient>
      </defs>
      {EDGES.map(([from, to], i) => {
        const a = at(from), b = at(to);
        return (
          <line key={`${from}${to}`} className="arch-edge" x1={a.x + 80} y1={a.y + 36} x2={b.x + 80} y2={b.y + 36}
            style={{ animationDelay: `${i * 0.3}s` }} />
        );
      })}
      {NODES.map((n, i) => (
        <g key={n.id} className="arch-node" style={{ animationDelay: `${i * 0.12}s` }}>
          <rect x={n.x} y={n.y} width="160" height="72" rx="14" />
          <text x={n.x + 80} y={n.y + 30} textAnchor="middle" className="arch-title">{n.label}</text>
          <text x={n.x + 80} y={n.y + 50} textAnchor="middle" className="arch-sub">{n.sub}</text>
        </g>
      ))}
    </svg>
  );
}
