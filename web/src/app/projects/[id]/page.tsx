import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { ConflictNote } from "@/components/ConflictNote";
import { PassageButton } from "@/components/PassageButton";
import { RatingsChart } from "@/components/RatingsChart";
import { Warnings } from "@/components/Warnings";
import { day, money, number, pageLabel, reportTitle, reportType, sentence, snippet } from "@/lib/format";
import { load } from "@/lib/server";
import type { ProjectDetail } from "@/lib/types";

async function Project({ params }: Pick<PageProps<"/projects/[id]">, "params">) {
  const { id } = await params;
  const project = await load<ProjectDetail>(`/api/projects/${encodeURIComponent(id)}`);
  if (!project) notFound();
  const { contract_totals: totals } = project;
  return (
    <>
      <title>{`${project.name} · Procurement Intelligence`}</title>
      <h1>{project.name}</h1>
      <p className="lead">
        {[project.country, project.project_id, project.status].filter(Boolean).join(" · ")}
      </p>
      <dl className="tiles">
        <div>
          <dt>Approved</dt>
          <dd>{day(project.approval_date)}</dd>
        </div>
        <div>
          <dt>Financing</dt>
          <dd>{money(project.commitment_usd)}</dd>
        </div>
        <div>
          <dt>Contracts</dt>
          <dd>{number(totals.contracts)}</dd>
        </div>
        <div>
          <dt>Contract value</dt>
          <dd>{money(totals.amount_usd)}</dd>
        </div>
      </dl>
      {project.objective && (
        <section className="card">
          <h2>Objective</h2>
          <p>{project.objective}</p>
          {project.implementing_agency && (
            <p className="muted">Run by {project.implementing_agency}</p>
          )}
        </section>
      )}
      <section className="card">
        <h2>Early warnings</h2>
        <Warnings monitoring={project.monitoring} />
      </section>
      <section className="card">
        <h2>Did it meet its goals?</h2>
        {project.conflict && <ConflictNote conflict={project.conflict} />}
        <RatingsChart ratings={project.ratings} />
      </section>
      {project.evidence.length > 0 && (
        <section className="card">
          <h2>Report passages linked to its contracts</h2>
          <p className="muted">
            Matched by subject, so a passage may not be about that exact contract.
          </p>
          <ul className="evidence">
            {project.evidence.map((item) => (
              <li key={item.passage_id}>
                <PassageButton id={item.passage_id}>{reportTitle(item.title)}</PassageButton>
                <span className="muted">
                  {reportType(item.doc_type)}, {pageLabel(item.page_start)} · {item.contracts} linked{" "}
                  {item.contracts === 1 ? "contract" : "contracts"}, such as “
                  {sentence(item.contract).slice(0, 90)}
                  {item.contract.length > 90 && "…"}”
                </span>
                <p className="clamp">{snippet(item.text)}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="card">
        <h2>
          {totals.contracts > project.contracts.length
            ? `Largest ${project.contracts.length} of ${number(totals.contracts)} contracts`
            : "Contracts"}
        </h2>
        {project.contracts.length === 0 ? (
          <p>No contracts are on record.</p>
        ) : (
          <div className="scroll tall" tabIndex={0} role="region" aria-label="Contracts">
            <table>
              <thead>
                <tr>
                  <th>Contract</th>
                  <th>Method</th>
                  <th>Signed</th>
                  <th className="num">Days from notice</th>
                  <th className="num">Value</th>
                </tr>
              </thead>
              <tbody>
                {project.contracts.map((contract) => (
                  <tr key={contract.contract_number}>
                    <td>
                      {contract.description ? sentence(contract.description) : "No description"}
                      <span className="muted">{contract.suppliers.join(", ")}</span>
                    </td>
                    <td>{contract.method ?? "—"}</td>
                    <td className="nowrap">{day(contract.signing_date)}</td>
                    <td className="num">{contract.duration_days ?? "—"}</td>
                    <td className="num">{money(contract.amount_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="card">
        <h2>Reports</h2>
        {project.reports.length === 0 && <p>No reports are on record.</p>}
        <ul className="evidence">
          {project.reports.map((report) => (
            <li key={report.document_id}>
              {report.pdf_url ? (
                <a href={report.pdf_url} target="_blank" rel="noreferrer">
                  {reportTitle(report.title)}
                </a>
              ) : (
                reportTitle(report.title)
              )}
              <span className="muted">
                {reportType(report.doc_type)}, {day(report.published_on)}
                {report.file_status === "unavailable" && " · not searchable: download failed"}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

export default function ProjectPage({ params }: PageProps<"/projects/[id]">) {
  return (
    <>
      <p>
        <Link href="/projects">All projects</Link>
      </p>
      <Suspense fallback={<p className="muted">Loading project…</p>}>
        <Project params={params} />
      </Suspense>
    </>
  );
}
