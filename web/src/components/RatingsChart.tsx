"use client";

import { useState } from "react";
import { day, reportType } from "@/lib/format";
import type { Rating } from "@/lib/types";

const SCALE = [
  "Highly Satisfactory",
  "Satisfactory",
  "Moderately Satisfactory",
  "Moderately Unsatisfactory",
  "Unsatisfactory",
  "Highly Unsatisfactory",
];
const WIDTH = 860;
const ROW = 34;
const LEFT = 180;
const RIGHT = 24;
const TOP = 14;
const BOTTOM = TOP + ROW * (SCALE.length - 1);

const SERIES = [
  { key: "progress", name: "Progress reports", color: "var(--series-1)" },
  { key: "own", name: "Project team’s completion report", color: "var(--series-2)" },
  { key: "independent", name: "Independent evaluators", color: "var(--series-3)" },
];

const seriesOf = (source: string) =>
  source === "ISR" ? "progress" : source === "ICR" ? "own" : "independent";

/** Ratings of whether the project met its goals: what the conflict note compares. */
export function RatingsChart({ ratings }: { ratings: Rating[] }) {
  const [active, setActive] = useState<Rating | null>(null);
  const points = ratings
    .filter(
      (r) =>
        SCALE.includes(r.value) &&
        r.dimension === (r.source === "ISR" ? "objective_progress" : "outcome"),
    )
    .sort((a, b) => a.rated_on.localeCompare(b.rated_on));
  if (points.length === 0) return <p>No outcome ratings have been published yet.</p>;

  const time = (value: string) => new Date(value).getTime();
  const firstYear = new Date(points[0].rated_on).getUTCFullYear();
  const lastYear = new Date(points[points.length - 1].rated_on).getUTCFullYear() + 1;
  const start = Date.UTC(firstYear, 0, 1);
  const x = (at: number) =>
    LEFT + ((at - start) / (Date.UTC(lastYear, 0, 1) - start)) * (WIDTH - LEFT - RIGHT);
  const y = (r: Rating) => TOP + SCALE.indexOf(r.value) * ROW;
  const color = (r: Rating) => SERIES.find((s) => s.key === seriesOf(r.source))!.color;

  // A rating holds until the next report, so the line moves in steps.
  const path = points
    .filter((r) => r.source === "ISR")
    .map((r, i) => (i ? `H${x(time(r.rated_on))}V${y(r)}` : `M${x(time(r.rated_on))},${y(r)}`))
    .join("");
  const years = Array.from({ length: lastYear - firstYear + 1 }, (_, i) => firstYear + i);
  const every = Math.ceil(years.length / 9);
  const present = SERIES.filter((s) => points.some((r) => seriesOf(r.source) === s.key));

  return (
    <figure className="chart">
      <ul className="legend">
        {present.map((s) => (
          <li key={s.key}>
            <span style={{ background: s.color }} />
            {s.name}
          </li>
        ))}
      </ul>
      <div className="scroll">
        <svg viewBox={`0 0 ${WIDTH} ${BOTTOM + 40}`} role="group" aria-label="Outcome ratings">
          {SCALE.map((label, i) => (
            <g key={label}>
              <line x1={LEFT} x2={WIDTH - RIGHT} y1={TOP + i * ROW} y2={TOP + i * ROW} />
              <text x={LEFT - 14} y={TOP + i * ROW + 4} textAnchor="end">
                {label}
              </text>
            </g>
          ))}
          {years
            .filter((_, i) => i % every === 0)
            .map((year) => (
              <text key={year} x={x(Date.UTC(year, 0, 1))} y={BOTTOM + 30} textAnchor="middle">
                {year}
              </text>
            ))}
          <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={2} />
          {points.map((r) => (
            <g
              key={`${r.source}${r.rated_on}`}
              tabIndex={0}
              role="img"
              aria-label={`${reportType(r.source)}, ${day(r.rated_on)}: ${r.value}`}
              onPointerEnter={() => setActive(r)}
              onPointerLeave={() => setActive(null)}
              onFocus={() => setActive(r)}
              onBlur={() => setActive(null)}
            >
              <circle cx={x(time(r.rated_on))} cy={y(r)} r={13} fill="transparent" />
              <circle
                cx={x(time(r.rated_on))}
                cy={y(r)}
                r={r.source === "ISR" ? 4 : 7}
                fill={color(r)}
                className="point"
              />
            </g>
          ))}
        </svg>
      </div>
      <figcaption>
        {active ? (
          <>
            <strong>{active.value}</strong> · {reportType(active.source)}, {day(active.rated_on)}
          </>
        ) : (
          <span className="muted">Point at a rating for its date.</span>
        )}
      </figcaption>
      <details>
        <summary>Show as a table</summary>
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Rated by</th>
              <th>Rating</th>
            </tr>
          </thead>
          <tbody>
            {points.map((r) => (
              <tr key={`${r.source}${r.rated_on}`}>
                <td>{day(r.rated_on)}</td>
                <td>{reportType(r.source)}</td>
                <td>{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
