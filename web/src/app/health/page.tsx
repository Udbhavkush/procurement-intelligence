import type { Metadata } from "next";
import { Suspense } from "react";
import { BarTable } from "@/components/BarTable";
import { day, number } from "@/lib/format";
import { load } from "@/lib/server";
import type { Status } from "@/lib/types";

export const metadata: Metadata = { title: "Model and data" };

const MATCHING: Record<string, [string, string]> = {
  usable: ["Usable", "The model learns from these"],
  no_contract: ["No matching contract", "Cancelled, still open or numbered differently"],
  signed_before_notice: ["Signed on or before the notice", "The notice was probably posted late"],
  notice_after_deadline: ["Notice after the bid deadline", "Dates contradict each other"],
  signed_before_deadline: ["Signed before the bid deadline", "Dates contradict each other"],
  too_long: ["Implausibly long", "Probably the wrong contract"],
};

const GROUPS: Record<string, string> = {
  all: "All tenders",
  new_projects: "Projects the model had not seen",
  focus_countries: "The five focus countries, any sector",
  focus_health: "The five focus countries, health only",
};

const CATEGORIES: Record<string, string> = {
  GO: "goods",
  CW: "works",
  CS: "consultants",
  NC: "other services",
};

const STEPS: Record<string, string> = {
  projects: "Projects",
  contracts: "Contracts",
  notices: "Notices",
  tenders: "Matching tenders to contracts",
  ratings: "Independent ratings",
  governance: "Governance scores",
  reports: "Report downloads",
  convert: "PDF conversion",
  passages: "Splitting reports into passages",
  embeddings: "Search embeddings",
  links: "Links from contracts to evidence",
  plan_catalog: "Finding procurement plans",
  plan_entries: "Reading procurement plans",
  train: "Model training",
};

const round = Math.round;
const percent = (share: number) => `${round(share * 100)}%`;

async function Health() {
  const status = (await load<Status>("/api/status"))!;
  const { counts, model } = status;
  return (
    <>
      <section className="card">
        <h2>Duration model</h2>
        {!model ? (
          <p>
            The prediction service is not running. Start it with{" "}
            <code>uv run procurement model serve</code>.
          </p>
        ) : (
          <>
            <p>
              Version {model.model_version} was tested on tenders from{" "}
              {day(model.evaluation.test_period[0])} to {day(model.evaluation.test_period[1])}, which
              it had never seen. It is compared with the usual duration for the same method and
              category.
            </p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Tested on</th>
                    <th className="num">Tenders</th>
                    <th className="num">Typical error, model</th>
                    <th className="num">Typical error, baseline</th>
                    <th className="num">Fell within the 80% range</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(GROUPS).map(([key, name]) => {
                    const group = model.evaluation.results[key];
                    return (
                      group && (
                        <tr key={key}>
                          <td>
                            {name}
                            {group.tenders < 50 && (
                              <span className="muted">Too few to rely on</span>
                            )}
                          </td>
                          <td className="num">{number(group.tenders)}</td>
                          <td className="num">
                            <strong>{round(group.model.median_error_days)} days</strong>
                          </td>
                          <td className="num">{round(group.baseline.median_error_days)} days</td>
                          <td className="num">{percent(group.model.coverage)}</td>
                        </tr>
                      )
                    );
                  })}
                </tbody>
              </table>
            </div>
            <h3>Where it does better and worse</h3>
            <BarTable
              heading="Method and category"
              unit="Typical error in days"
              rows={Object.entries(model.evaluation.median_error_by_group)
                .sort((a, b) => a[1] - b[1])
                .map(([group, value]) => {
                  const [method, category] = group.split(" / ");
                  return { label: `${method}, ${CATEGORIES[category] ?? category}`, value };
                })}
            />
          </>
        )}
      </section>
      <section className="card">
        <h2>Data held</h2>
        <dl className="tiles inside">
          {(
            [
              ["Projects", counts.projects],
              ["Contracts", counts.contracts],
              ["Notices", counts.notices],
              ["Reports", counts.reports],
              ["Searchable passages", counts.passages],
              ["Procurement plans", counts.plans],
              ["Planned purchases", counts.planned_purchases],
            ] as const
          ).map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{number(value)}</dd>
            </div>
          ))}
        </dl>
        {counts.missing_reports > 0 && (
          <p>
            {number(counts.missing_reports)} more reports are listed by the World Bank but could not
            be downloaded, so answers can’t use them.
          </p>
        )}
        <h3>Can each tender be timed?</h3>
        <BarTable
          heading="Tender notice compared with signed contract"
          unit="Tenders"
          rows={status.tender_matching.map((row) => {
            const [label, note] = MATCHING[row.status] ?? [row.status, ""];
            return { label, note, value: row.tenders };
          })}
        />
      </section>
      <section className="card">
        <h2>Last refresh</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Step</th>
                <th>Result</th>
                <th>Started</th>
              </tr>
            </thead>
            <tbody>
              {status.steps
                .toSorted((a, b) => b.started_at.localeCompare(a.started_at))
                .map((step) => (
                  <tr key={step.step}>
                    <td>{STEPS[step.step] ?? step.step}</td>
                    <td>
                      <span className={`state ${step.status}`}>
                        <span aria-hidden="true">
                          {{ succeeded: "✓", failed: "✕" }[step.status] ?? "…"}
                        </span>{" "}
                        {step.status}
                      </span>
                      {step.error && <span className="muted">{step.error.slice(0, 160)}</span>}
                    </td>
                    <td className="nowrap">{day(step.started_at)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export default function HealthPage() {
  return (
    <>
      <h1>Model and data</h1>
      <p className="lead">How accurate the estimates are, and how complete the data behind them is.</p>
      <Suspense fallback={<p className="muted">Loading…</p>}>
        <Health />
      </Suspense>
    </>
  );
}
