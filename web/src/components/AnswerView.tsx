"use client";

import { useEffect, useState } from "react";
import { askQuestion } from "@/lib/answers";
import { day, pageLabel, reportTitle, reportType } from "@/lib/format";
import type { Answer } from "@/lib/types";
import { ConflictNote } from "./ConflictNote";
import { PassageButton } from "./PassageButton";

// Each event names the step that just finished, so the text describes the one after it.
const NOW_DOING: Record<string, string> = {
  start: "Searching the reports",
  waiting: "Waiting for another answer to finish",
  search: "Weighing the evidence and writing",
  rewrite: "Searching again in different words",
  write: "Checking every claim against its source",
};

const KINDS = [
  ["risk", "What went wrong"],
  ["lesson", "Lessons from the reports"],
  ["finding", "Other findings"],
] as const;

type Props = { question: string; countryCode?: string; projectId?: string };

/** Give this a new key for each question, so an old answer never shows under a new one. */
export function AnswerView({ question, countryCode, projectId }: Props) {
  const [step, setStep] = useState("start");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    askQuestion(
      { question, country_code: countryCode, project_id: projectId },
      setStep,
      controller.signal,
    )
      .then(setAnswer)
      .catch((problem: Error) => {
        if (!controller.signal.aborted) setError(problem.message);
      });
    return () => controller.abort();
  }, [question, countryCode, projectId]);

  if (error) return <p role="alert">{error}</p>;
  if (!answer) {
    return (
      <p role="status" className="working">
        {NOW_DOING[step] ?? "Finishing"}… <span className="muted">Usually about 20 seconds.</span>
      </p>
    );
  }
  if (answer.status !== "ok") {
    return (
      <section className="note">
        <h3>Not enough evidence</h3>
        <p>
          The reports don’t support a reliable answer to this question, so none is given. Try naming
          a type of purchase, a country or a problem.
        </p>
      </section>
    );
  }

  const order = new Map(answer.sources.map((source, i) => [source.passage_id, i + 1]));
  return (
    <div className="answer">
      {KINDS.map(([kind, title]) => {
        const claims = answer.claims.filter((claim) => claim.kind === kind);
        return (
          claims.length > 0 && (
            <section key={kind}>
              <h3>{title}</h3>
              <ul className="claims">
                {claims.map((claim) => (
                  <li key={claim.text}>
                    {claim.text}{" "}
                    {claim.passage_ids.map((id) => (
                      <PassageButton
                        key={id}
                        id={id}
                        className="cite"
                        label={`Read source ${order.get(id)}`}
                      >
                        {order.get(id)}
                      </PassageButton>
                    ))}
                  </li>
                ))}
              </ul>
            </section>
          )
        );
      })}
      {answer.conflicts.map((conflict) => (
        <ConflictNote key={conflict.project_id} conflict={conflict} linked />
      ))}
      <section>
        <h3>Sources</h3>
        <ol className="sources">
          {answer.sources.map((source) => (
            <li key={source.passage_id}>
              <PassageButton id={source.passage_id}>{reportTitle(source.title)}</PassageButton>
              <span className="muted">
                {reportType(source.doc_type)}
                {source.country && `, ${source.country}`}, {day(source.published_on)},{" "}
                {pageLabel(source.page_start)}
              </span>
            </li>
          ))}
        </ol>
        {answer.removed_claims > 0 && (
          <p className="muted">
            {answer.removed_claims} drafted{" "}
            {answer.removed_claims === 1 ? "claim was" : "claims were"} removed because the sources
            did not clearly support {answer.removed_claims === 1 ? "it" : "them"}.
          </p>
        )}
      </section>
    </div>
  );
}
