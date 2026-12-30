"use client";

import Link from "next/link";
import { useState } from "react";
import { day, money, sentence } from "@/lib/format";
import type { Options, PlanResult } from "@/lib/types";
import { useReady } from "@/lib/useReady";
import { AnswerView } from "./AnswerView";
import { DurationResult } from "./DurationResult";
import { TenderCheck } from "./TenderCheck";

type Shown = { id: number; country: string; noticeDate?: string; result: PlanResult };

export function Planner({ options }: { options: Options }) {
  const ready = useReady();
  const [country, setCountry] = useState("KE");
  const [category, setCategory] = useState("GO");
  const [method, setMethod] = useState("Request for Bids");
  const [shown, setShown] = useState<Shown | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const methodsFor = (code: string) =>
    options.methods.filter((option) => option.procurement_group === code);
  const methods = methodsFor(category);

  function changeCategory(code: string) {
    setCategory(code);
    const available = methodsFor(code);
    if (!available.some((option) => option.method === method)) {
      setMethod(available[0]?.method ?? "");
    }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const filled = Object.fromEntries([...form].filter(([, value]) => value !== ""));
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/plans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filled),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = body?.detail;
        throw new Error(
          (Array.isArray(detail) ? detail[0]?.msg.replace("Value error, ", "") : detail) ??
            "The estimate could not be made. Is the API running?",
        );
      }
      setShown({
        id: Date.now(),
        country,
        noticeDate: filled.notice_date as string | undefined,
        result: body,
      });
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className="card plan-form" onSubmit={submit}>
        <label className="wide">
          What are you buying?
          <input
            name="description"
            required
            minLength={3}
            maxLength={500}
            placeholder="Medical equipment for county hospitals"
          />
        </label>
        <label>
          Country
          <select name="country_code" value={country} onChange={(e) => setCountry(e.target.value)}>
            {options.countries.map((option) => (
              <option key={option.code} value={option.code}>
                {option.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Category
          <select
            name="procurement_group"
            value={category}
            onChange={(e) => changeCategory(e.target.value)}
          >
            {options.categories.map((option) => (
              <option key={option.code} value={option.code}>
                {option.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Method
          <select name="method" value={method} onChange={(e) => setMethod(e.target.value)}>
            {methods.map((option) => (
              <option key={option.method}>{option.method}</option>
            ))}
          </select>
        </label>
        <label>
          <span>
            Project <span className="muted">(optional)</span>
          </span>
          <select name="project_id" key={country}>
            <option value="">None</option>
            {options.projects
              .filter((option) => option.country_code === country)
              .map((option) => (
                <option key={option.project_id} value={option.project_id}>
                  {option.name}
                </option>
              ))}
          </select>
        </label>
        <label>
          <span>
            Notice date <span className="muted">(optional)</span>
          </span>
          <input type="date" name="notice_date" />
        </label>
        <label>
          <span>
            Bid deadline <span className="muted">(optional)</span>
          </span>
          <input type="date" name="deadline" />
        </label>
        <label>
          <span>
            Estimated cost in USD <span className="muted">(optional)</span>
          </span>
          <input type="number" name="estimated_usd" min="1" max="10000000000" step="any" />
        </label>
        <button className="primary" disabled={busy || !ready}>
          {busy ? "Estimating…" : "Estimate"}
        </button>
        {error && (
          <p role="alert" className="wide">
            {error}
          </p>
        )}
      </form>

      {shown && (
        <div className={busy ? "results stale" : "results"} key={shown.id}>
          <section className="card">
            <h2>How long it is likely to take</h2>
            <DurationResult prediction={shown.result.prediction} noticeDate={shown.noticeDate} />
          </section>
          <section className="card">
            <h2>Tender check</h2>
            <TenderCheck checks={shown.result.checks} />
          </section>
          <section className="card">
            <h2>Risks and lessons</h2>
            <AnswerView question={shown.result.question} countryCode={shown.country} />
          </section>
          <section className="card">
            <h2>Similar past contracts</h2>
            {shown.result.similar_contracts.length === 0 ? (
              <p>No similar contracts were found.</p>
            ) : (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Contract</th>
                      <th>Method</th>
                      <th>Signed</th>
                      <th className="num">Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.result.similar_contracts.map((contract) => (
                      <tr key={contract.contract_number}>
                        <td>
                          {sentence(contract.description)}
                          <span className="muted">
                            {contract.suppliers.join(", ")} ·{" "}
                            <Link href={`/projects/${contract.project_id}`}>
                              {contract.project_name}
                            </Link>
                          </span>
                        </td>
                        <td>{contract.method ?? "—"}</td>
                        <td className="nowrap">{day(contract.signing_date)}</td>
                        <td className="num">{money(contract.amount_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
