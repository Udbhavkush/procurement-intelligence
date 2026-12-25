import Link from "next/link";
import { day } from "@/lib/format";
import type { Conflict } from "@/lib/types";

export function ConflictNote({ conflict, linked }: { conflict: Conflict; linked?: boolean }) {
  return (
    <section className={conflict.serious ? "note serious" : "note"}>
      <h3>
        <span aria-hidden="true">{conflict.serious ? "▲" : "●"}</span>{" "}
        {conflict.serious ? "Evaluators disagree" : "Evaluators differ slightly"}
        {linked && (
          <>
            {" on "}
            <Link href={`/projects/${conflict.project_id}`}>{conflict.project_name}</Link>
          </>
        )}
      </h3>
      <p>{conflict.summary}</p>
      <ul className="opinions">
        {conflict.opinions.map((opinion, i) => (
          <li key={opinion.source}>
            <strong>{opinion.value}</strong>
            <span className="muted">
              {opinion.label}, {day(opinion.rated_on)}
              {i === 0 && " · carries most weight"}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
