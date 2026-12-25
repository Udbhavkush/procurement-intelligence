"use client";

import { useState } from "react";
import { COUNTRY_NAMES } from "@/lib/format";
import { useReady } from "@/lib/useReady";
import { AnswerView } from "./AnswerView";

const EXAMPLES = [
  "What delays medical equipment procurement?",
  "How did weak contract management affect health construction works?",
  "What helped projects avoid medicine stock-outs?",
];

export function AskForm() {
  const ready = useReady();
  const [question, setQuestion] = useState("");
  const [country, setCountry] = useState("");
  const [asked, setAsked] = useState<{ id: number; question: string; country?: string } | null>(
    null,
  );
  const ask = (text: string) =>
    setAsked({ id: Date.now(), question: text.trim(), country: country || undefined });

  return (
    <>
      <form
        className="card ask-form"
        onSubmit={(event) => {
          event.preventDefault();
          ask(question);
        }}
      >
        <label className="wide">
          Question
          <input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            required
            minLength={5}
            maxLength={500}
          />
        </label>
        <label>
          Look first in
          <select value={country} onChange={(event) => setCountry(event.target.value)}>
            <option value="">All countries</option>
            {Object.entries(COUNTRY_NAMES).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={!ready}>Ask</button>
        <div className="wide examples">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              className="link"
              onClick={() => {
                setQuestion(example);
                ask(example);
              }}
            >
              {example}
            </button>
          ))}
        </div>
      </form>
      {asked && (
        <section className="card">
          <h2>{asked.question}</h2>
          <AnswerView key={asked.id} question={asked.question} countryCode={asked.country} />
        </section>
      )}
    </>
  );
}
