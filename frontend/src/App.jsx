import React, { useState } from "react";
import { control } from "./api.js";
import UnitEconomics from "./pages/UnitEconomics.jsx";
import Ask from "./pages/Ask.jsx";
import Budgets from "./pages/Budgets.jsx";
import Finance from "./pages/Finance.jsx";
import RateCards from "./pages/RateCards.jsx";
import Telemetry from "./pages/Telemetry.jsx";
import Audit from "./pages/Audit.jsx";
import ApiReference from "./pages/ApiReference.jsx";
import KnowledgeBase from "./pages/KnowledgeBase.jsx";
import CheckUnderstanding from "./pages/CheckUnderstanding.jsx";

export const DEMO_USERS = [
  { id: "ten-acme-admin", label: "Maya Lindqvist · Tenant admin (Acme)" },
  { id: "pm-acme", label: "Owen Park · Product manager (Acme)" },
  { id: "end-acme", label: "Priya Shah · End user (Acme)" },
  { id: "end-brightpath", label: "Leo Marsh · End user (BrightPath)" },
  { id: "end-cobalt", label: "Dana Okoro · End user (Cobalt, exhausted)" },
  { id: "end-delta", label: "Ray Kim · Suspended tenant (Delta)" },
  { id: "fin-lee", label: "Sun Lee · FinOps analyst" },
  { id: "fin-ortiz", label: "Elena Ortiz · Finance controller" },
  { id: "sec-haddad", label: "Karim Haddad · Security owner" },
  { id: "eng-novak", label: "Ivan Novak · Platform engineer" },
  { id: "aud-yilmaz", label: "Deniz Yilmaz · Auditor" },
];

const MENU = [
  { key: "unit", label: "Unit economics", icon: "◔" },
  { key: "ask", label: "Ask (metered)", icon: "◎" },
  { key: "budgets", label: "Budgets & forecast", icon: "▮" },
  { key: "finance", label: "Chargeback & reconciliation", icon: "⇄" },
  { key: "rates", label: "Rate cards & routes", icon: "¤" },
  { key: "telemetry", label: "Telemetry & ingestion", icon: "⇊" },
  { key: "audit", label: "Audit trail", icon: "☰" },
  { key: "api", label: "API reference", icon: "</>" },
];

const KB_MENU = [
  { key: "kb-about", label: "About this Project", icon: "ⓘ" },
  { key: "kb-glossary", label: "Term Glossary", icon: "Aa" },
  { key: "kb-tools", label: "Tools & Frameworks", icon: "⚙" },
  { key: "kb-code", label: "Explain the Code", icon: "{ }" },
];

export default function App() {
  const [view, setView] = useState("unit");
  const [userId, setUserId] = useState("ten-acme-admin");
  const [session, setSession] = useState(null);
  const [loginError, setLoginError] = useState("");
  const [menuOpen, setMenuOpen] = useState(true);

  async function signIn(id) {
    setUserId(id);
    const res = await control.login(id);
    if (res.ok) {
      setSession({ ...res.data, token: res.data.access_token });
      setLoginError("");
      setView(id.startsWith("end-") || id.startsWith("ten-") || id.startsWith("pm-") ? "ask" : "unit");
    } else {
      setSession(null);
      setLoginError(res.data?.detail || "login failed");
    }
  }

  function Item({ item }) {
    const active = view === item.key;
    return (
      <button className={`nav-item ${active ? "active" : ""}`} onClick={() => setView(item.key)}>
        <span className="nav-icon">{item.icon}</span>
        <span>{item.label}</span>
      </button>
    );
  }

  const kbActive = KB_MENU.some((k) => k.key === view);
  const roles = session?.roles || [];

  return (
    <div className={`shell ${menuOpen ? "" : "collapsed"}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">FO</div>
          <div>
            <div className="brand-title">RAG FinOps</div>
            <div className="brand-sub">Chapter 98 · Unit economics</div>
          </div>
        </div>

        <nav className="menu">
          <div className="menu-label">Workspace</div>
          {MENU.map((item) => <Item key={item.key} item={item} />)}

          <div className="menu-label">Knowledge Base</div>
          <div className={`kb-group ${kbActive ? "open" : ""}`}>
            {KB_MENU.map((item) => <Item key={item.key} item={item} />)}
          </div>
        </nav>

        <div className="menu-bottom">
          <button className={`nav-item ${view === "check" ? "active" : ""}`} onClick={() => setView("check")}>
            <span className="nav-icon">✓</span>
            <span>Check My Understanding</span>
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="ghost" onClick={() => setMenuOpen(!menuOpen)} aria-label="toggle menu">☰</button>
          <div className="signin">
            <select value={userId} onChange={(e) => signIn(e.target.value)} aria-label="demo identity">
              {DEMO_USERS.map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
            </select>
            {session ? (
              <span className="chip">{session.name} · {roles.join(", ")} · {session.tenant_id}</span>
            ) : (
              <span className="chip warn">{loginError || "signing in…"}</span>
            )}
            <span className="chip subtle"><a href="http://localhost:8114/docs" target="_blank" rel="noreferrer">Control Swagger</a></span>
            <span className="chip subtle"><a href="http://localhost:8115/docs" target="_blank" rel="noreferrer">Data Swagger</a></span>
          </div>
        </header>

        <main className="content" key={view}>
          {view === "unit" && <UnitEconomics session={session} />}
          {view === "ask" && <Ask session={session} />}
          {view === "budgets" && <Budgets session={session} />}
          {view === "finance" && <Finance session={session} />}
          {view === "rates" && <RateCards session={session} />}
          {view === "telemetry" && <Telemetry session={session} />}
          {view === "audit" && <Audit session={session} />}
          {view === "api" && <ApiReference />}
          {view.startsWith("kb-") && <KnowledgeBase section={view} />}
          {view === "check" && <CheckUnderstanding />}
        </main>
      </div>
    </div>
  );
}
