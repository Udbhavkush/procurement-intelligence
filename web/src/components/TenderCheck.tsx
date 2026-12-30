import type { Check } from "@/lib/types";

const RESULTS = {
  ok: ["✓", "In line"],
  look: ["▲", "Look again"],
  info: ["●", "For information"],
  unknown: ["○", "Not checked"],
} as const;

export function TenderCheck({ checks }: { checks: Check[] }) {
  return (
    <>
      <ul className="checks">
        {checks.map((check) => {
          const [icon, label] = RESULTS[check.result];
          return (
            <li key={check.name} className={check.result}>
              <strong>
                <span aria-hidden="true">{icon}</span> {check.name}
              </strong>
              <span className="muted">{label}</span>
              <p>{check.message}</p>
            </li>
          );
        })}
      </ul>
      <p className="muted">
        These compare your tender with past ones. They are not World Bank rules. Costs and
        cancellations come from procurement plans in the five focus countries.
      </p>
    </>
  );
}
