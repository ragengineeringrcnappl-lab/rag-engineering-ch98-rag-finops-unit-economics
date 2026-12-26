import React from "react";

// Budget gauge: actual spend against the soft limit and the budget, with the forecast marked.
export default function Gauge({ budget, actual, threshold, forecast, state }) {
  const b = Number(budget) || 0;
  const scale = Math.max(b, Number(actual) || 0, Number(forecast) || 0, 0.000001);
  const pct = (v) => `${Math.min(100, ((Number(v) || 0) / scale) * 100).toFixed(2)}%`;
  return (
    <div className={`gauge ${state}`} aria-label={`budget gauge ${state}`}>
      <div className="gauge-track">
        <div className="gauge-fill" style={{ width: pct(actual) }} />
        <div className="gauge-mark soft" style={{ left: pct(threshold) }} title="soft limit" />
        <div className="gauge-mark hard" style={{ left: pct(budget) }} title="budget" />
        <div className="gauge-mark fc" style={{ left: pct(forecast) }} title="forecast" />
      </div>
      <div className="gauge-legend small muted">
        <span>actual {Number(actual).toFixed(6)}</span>
        <span>soft {Number(threshold).toFixed(6)}</span>
        <span>budget {b.toFixed(6)}</span>
        <span>forecast {Number(forecast).toFixed(6)}</span>
      </div>
    </div>
  );
}
