import React, { useState } from "react";
import Quiz from "../components/Quiz.jsx";
import { QUIZZES } from "../content/kb.js";

// One quiz per Knowledge Base topic, with at least seven questions each.
export default function CheckUnderstanding() {
  const topics = Object.entries(QUIZZES);
  const [topic, setTopic] = useState(topics[0][0]);
  const current = QUIZZES[topic];
  return (
    <section>
      <header className="page-head fade-in">
        <h1>Check My Understanding</h1>
        <p>{current.questions.length} questions per topic. Pick a topic, answer each question, and read the explanation.</p>
      </header>
      <div className="topic-tabs">
        {topics.map(([key, q]) => (
          <button key={key} className={`tab ${topic === key ? "active" : ""}`} onClick={() => setTopic(key)}>
            {q.title} <span className="chip subtle">{q.questions.length}</span>
          </button>
        ))}
      </div>
      <Quiz key={topic} questions={current.questions} />
    </section>
  );
}
