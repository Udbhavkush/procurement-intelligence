"use client";

import { useState } from "react";
import type { Answer } from "@/lib/types";

const REASONS = [
  ["wrong", "Something is wrong"],
  ["off_topic", "It doesn’t answer the question"],
  ["missing", "Something important is missing"],
  ["unclear", "It is hard to understand"],
] as const;

type Props = { question: string; countryCode?: string; projectId?: string; answer: Answer };

export function GiveFeedback({ question, countryCode, projectId, answer }: Props) {
  const [state, setState] = useState<"ask" | "explain" | "sending" | "sent">("ask");
  const [failed, setFailed] = useState(false);

  async function send(helpful: boolean, reason?: string, comment?: string) {
    const before = state;
    setState("sending");
    setFailed(false);
    const response = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        country_code: countryCode,
        project_id: projectId,
        helpful,
        reason,
        comment: comment || undefined,
        claims: answer.claims,
      }),
    }).catch(() => null);
    setFailed(!response?.ok);
    setState(response?.ok ? "sent" : before);
  }

  if (state === "sent") return <p role="status">Thank you. A person will review any problem.</p>;
  return (
    <section className="feedback">
      {state === "explain" ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            send(false, String(form.get("reason")), String(form.get("comment")).trim());
          }}
        >
          <label>
            What was the problem?
            <select name="reason">
              {REASONS.map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>
              What should it have said? <span className="muted">(optional)</span>
            </span>
            <textarea name="comment" rows={3} maxLength={1000} />
          </label>
          <button className="primary">Send</button>
        </form>
      ) : (
        <p>
          Was this helpful?{" "}
          <button className="quiet" disabled={state === "sending"} onClick={() => send(true)}>
            Yes
          </button>{" "}
          <button
            className="quiet"
            disabled={state === "sending"}
            onClick={() => setState("explain")}
          >
            No
          </button>
        </p>
      )}
      {failed && <p role="alert">Your feedback could not be sent. Please try again.</p>}
    </section>
  );
}
