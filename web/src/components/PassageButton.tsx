"use client";

import { useRef, useState } from "react";
import { day, reportTitle, reportType } from "@/lib/format";
import type { Passage } from "@/lib/types";

/** Opens the exact passage behind a claim, with the text around it. */
export function PassageButton({
  id,
  children,
  className = "link",
  label,
}: {
  id: number;
  children: React.ReactNode;
  className?: string;
  label?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [passage, setPassage] = useState<Passage | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function open() {
    dialog.current?.showModal();
    if (passage) return;
    setError(null);
    try {
      const response = await fetch(`/api/passages/${id}`);
      if (response.status === 404) throw new Error("This passage has since been replaced.");
      if (!response.ok) throw new Error("The passage could not be loaded.");
      setPassage(await response.json());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The passage could not be loaded.");
    }
  }

  return (
    <>
      <button type="button" className={className} onClick={open} aria-label={label}>
        {children}
      </button>
      <dialog
        ref={dialog}
        className="viewer"
        aria-label="Source passage"
        onClick={(event) => event.target === dialog.current && dialog.current?.close()}
      >
        <div className="viewer-body">
          <form method="dialog">
            <button className="quiet">Close</button>
          </form>
          {error && <p role="alert">{error}</p>}
          {!error && !passage && <p className="muted">Loading passage…</p>}
          {passage && (
            <>
              <p className="muted">
                {reportType(passage.doc_type)} · {day(passage.published_on)}
              </p>
              <h2>{reportTitle(passage.title)}</h2>
              <p className="muted">
                {passage.page_start === null && "Page unknown: this report’s text has no page breaks"}
                {passage.page_start !== null && `Page ${passage.page_start}`}
                {passage.page_end !== passage.page_start && `–${passage.page_end}`}
                {passage.section && ` · ${passage.section}`}
              </p>
              {passage.before.map((text) => (
                <p key={text} className="context">
                  {text}
                </p>
              ))}
              <blockquote>{passage.text}</blockquote>
              {passage.after.map((text) => (
                <p key={text} className="context">
                  {text}
                </p>
              ))}
              {passage.pdf_url && (
                <a
                  href={`${passage.pdf_url}${passage.page_start ? `#page=${passage.page_start}` : ""}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open the report{passage.page_start && ` at page ${passage.page_start}`}
                </a>
              )}
            </>
          )}
        </div>
      </dialog>
    </>
  );
}
