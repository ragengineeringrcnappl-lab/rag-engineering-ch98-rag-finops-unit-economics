import React, { useState } from "react";
import Architecture from "../components/Architecture.jsx";
import { ABOUT, GLOSSARY, TOOLS, CODE_GUIDE } from "../content/kb.js";

export default function KnowledgeBase({ section }) {
  if (section === "kb-about") return <About />;
  if (section === "kb-glossary") return <Glossary />;
  if (section === "kb-tools") return <Tools />;
  return <Code />;
}

function About() {
  return (
    <section>
      <header className="page-head fade-in"><h1>{ABOUT.title}</h1><p>{ABOUT.summary}</p></header>
      <div className="card"><Architecture /></div>
      <div className="grid-2">
        <div className="card fade-in"><h3>Goals</h3><ul className="bullets">{ABOUT.goals.map((g) => <li key={g}>{g}</li>)}</ul></div>
        <div className="card fade-in"><h3>Architecture</h3><ul className="bullets">{ABOUT.architecture.map((g) => <li key={g}>{g}</li>)}</ul></div>
      </div>
      <div className="card fade-in">
        <h3>Personas</h3>
        <div className="persona-grid">
          {ABOUT.personas.map(([name, text], i) => (
            <div key={name} className="persona fade-in" style={{ animationDelay: `${i * 70}ms` }}><b>{name}</b><span>{text}</span></div>
          ))}
        </div>
      </div>
      <div className="card table-wrap fade-in">
        <h3>Acceptance criteria</h3>
        <table>
          <thead><tr><th>Area</th><th>Requirement</th><th>Evidence</th></tr></thead>
          <tbody>{ABOUT.acceptance.map(([t, r, e]) => <tr key={t}><td><span className="chip">{t}</span></td><td>{r}</td><td className="muted small">{e}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}

function Glossary() {
  const [filter, setFilter] = useState("");
  const rows = GLOSSARY.filter(([t, d]) => `${t} ${d}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <section>
      <header className="page-head fade-in"><h1>Term Glossary</h1><p>{GLOSSARY.length} terms used in the code, the UI and the book.</p></header>
      <input className="search" placeholder="Search terms" value={filter} onChange={(e) => setFilter(e.target.value)} />
      <div className="glossary">
        {rows.map(([term, def], i) => (
          <div key={term} className="card term fade-in" style={{ animationDelay: `${Math.min(i, 12) * 30}ms` }}>
            <div className="term-name">{term}</div>
            <div className="muted">{def}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

function Tools() {
  return (
    <section>
      <header className="page-head fade-in"><h1>Tools & Frameworks</h1><p>Every technology used in this project, and where it lives in the code.</p></header>
      {TOOLS.map((group, gi) => (
        <div key={group.group} className="card fade-in">
          <h3>{group.group}</h3>
          <div className="tool-grid">
            {group.items.map(([name, purpose, where], i) => (
              <div key={name} className="tool fade-in" style={{ animationDelay: `${(gi * 4 + i) * 40}ms` }}>
                <div className="tool-name">{name}</div>
                <div>{purpose}</div>
                <div className="mono small muted">{where}</div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

function Code() {
  return (
    <section>
      <header className="page-head fade-in"><h1>Explain the Code</h1><p>Follow one metered question from the browser to the audit trail. Each step names the file that implements it.</p></header>
      <ol className="code-flow">
        {CODE_GUIDE.map((step, i) => (
          <li key={step.title} className="card code-step fade-in" style={{ animationDelay: `${i * 50}ms` }}>
            <div className="code-title">{step.title}</div>
            <div className="mono small file">{step.file}</div>
            <p>{step.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
