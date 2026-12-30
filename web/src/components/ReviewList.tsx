"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { COUNTRY_NAMES, day } from "@/lib/format";
import type { FeedbackItem } from "@/lib/types";
import { useReady } from "@/lib/useReady";

const REASONS: Record<string, string> = {
  wrong: "Something is wrong",
  off_topic: "Doesn’t answer the question",
  missing: "Something is missing",
  unclear: "Hard to understand",
};

function Item({ item }: { item: FeedbackItem }) {
  const router = useRouter();
  const ready = useReady();
  const [note, setNote] = useState(item.comment ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function decide(approved: string | null) {
    setBusy(true);
    setError(null);
    const response = await fetch(`/api/feedback/${item.feedback_id}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note: approved }),
    }).catch(() => null);
    // Someone else may have reviewed it already, and then the list only needs refreshing.
    if (response?.ok || response?.status === 404) router.refresh();
    else {
      setError("The decision could not be saved. Please try again.");
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h2>{item.question}</h2>
      <p className="muted">
        {[
          item.reason && REASONS[item.reason],
          item.country_code && COUNTRY_NAMES[item.country_code],
          day(item.created_at),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <details>
        <summary>The answer they saw</summary>
        {item.claims.length === 0 ? (
          <p>Not enough evidence.</p>
        ) : (
          <ul>
            {item.claims.map((claim) => (
              <li key={claim.text}>{claim.text}</li>
            ))}
          </ul>
        )}
      </details>
      <label className="review-note">
        Note to show beside answers to similar questions
        <textarea
          rows={3}
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      <p className="actions">
        <button
          className="primary"
          disabled={!ready || busy || !note.trim()}
          onClick={() => decide(note.trim())}
        >
          Approve note
        </button>
        <button className="quiet" disabled={!ready || busy} onClick={() => decide(null)}>
          Dismiss
        </button>
      </p>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function ReviewList({ items }: { items: FeedbackItem[] }) {
  return items.map((item) => <Item key={item.feedback_id} item={item} />);
}
