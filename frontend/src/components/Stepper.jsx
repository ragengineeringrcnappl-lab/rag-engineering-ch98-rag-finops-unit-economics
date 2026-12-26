import React from "react";

// Animated pipeline stepper. Each step has a status: done, blocked, skipped or pending.
export default function Stepper({ steps }) {
  return (
    <ol className="stepper">
      {steps.map((s, i) => (
        <li key={s.name} className={`step-item ${s.status}`} style={{ animationDelay: `${i * 90}ms` }}>
          <span className="step-dot">{s.status === "done" ? "✓" : s.status === "blocked" ? "✕" : s.status === "skipped" ? "–" : i + 1}</span>
          <div>
            <div className="step-name">{s.name}</div>
            <div className="small muted">{s.note}</div>
          </div>
        </li>
      ))}
    </ol>
  );
}
