import { day, number, sentence } from "@/lib/format";
import type { Monitoring } from "@/lib/types";

export function Warnings({ monitoring }: { monitoring: Monitoring }) {
  const { warnings, plan_date: planDate, purchases, statuses } = monitoring;
  if (!planDate && warnings.length === 0) {
    return <p>No procurement plan could be read for this project, so nothing can be checked.</p>;
  }
  return (
    <>
      {planDate && (
        <p>
          From {number(purchases)} planned purchases, as reported up to {day(planDate)}:{" "}
          {Object.entries(statuses)
            .sort((a, b) => b[1] - a[1])
            .map(([status, count]) => `${number(count)} ${status.toLowerCase()}`)
            .join(", ")}
          .
        </p>
      )}
      {warnings.length === 0 && <p>Nothing stands out.</p>}
      {warnings.map((warning) => (
        <section key={warning.title} className={warning.serious ? "note serious" : "note"}>
          <h3>
            <span aria-hidden="true">{warning.serious ? "▲" : "●"}</span> {warning.title}
            {warning.cases.length > 0 && ` (${number(warning.count)})`}
          </h3>
          <p>{warning.explanation}</p>
          {warning.cases.length > 0 && (
            <details>
              <summary>
                {warning.count > warning.cases.length
                  ? `Show the top ${warning.cases.length}`
                  : "Show purchases"}
              </summary>
              <ul className="evidence">
                {warning.cases.map((item) => (
                  <li key={item.reference}>
                    {item.description ? sentence(item.description) : item.reference}
                    <span className="muted">{item.detail}</span>
                    <span className="muted">
                      {item.reference} ·{" "}
                      {item.pdf_url ? (
                        <a href={item.pdf_url} target="_blank" rel="noreferrer">
                          plan of {day(item.plan_date)}
                        </a>
                      ) : (
                        `plan of ${day(item.plan_date)}`
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
      ))}
    </>
  );
}
