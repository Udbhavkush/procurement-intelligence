import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";
import { Suspense } from "react";
import { COUNTRY_NAMES, day, money, number } from "@/lib/format";
import { load } from "@/lib/server";
import type { ProjectSummary } from "@/lib/types";

export const metadata: Metadata = { title: "Projects" };

async function ProjectList({ searchParams }: Pick<PageProps<"/projects">, "searchParams">) {
  const { search } = await searchParams;
  const term = typeof search === "string" ? search.slice(0, 100) : "";
  const projects = await load<ProjectSummary[]>(`/api/projects?search=${encodeURIComponent(term)}`);
  return (
    <>
      <Form action="/projects" className="card ask-form">
        <label className="wide">
          Name, country or project ID
          <input type="search" name="search" defaultValue={term} key={term} maxLength={100} />
        </label>
        <button className="primary">Search</button>
      </Form>
      <section className="card">
        {projects!.length === 0 ? (
          <p>
            No project matches “{term}”. <Link href="/projects">Show all</Link>
          </p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Approved</th>
                  <th className="num">Financing</th>
                  <th className="num">Contracts</th>
                  <th className="num">Reports</th>
                </tr>
              </thead>
              <tbody>
                {projects!.map((project) => (
                  <tr key={project.project_id}>
                    <td>
                      <Link href={`/projects/${project.project_id}`}>{project.name}</Link>
                      <span className="muted">
                        {COUNTRY_NAMES[project.country_code]}
                        {project.status && `, ${project.status.toLowerCase()}`}
                      </span>
                    </td>
                    <td className="nowrap">{day(project.approval_date)}</td>
                    <td className="num">{money(project.commitment_usd)}</td>
                    <td className="num">{number(project.contracts)}</td>
                    <td className="num">{number(project.reports)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

export default function ProjectsPage({ searchParams }: PageProps<"/projects">) {
  return (
    <>
      <h1>Projects</h1>
      <p className="lead">Health projects in Ethiopia, Kenya, Rwanda, Tanzania and Uganda.</p>
      <Suspense fallback={<p className="muted">Loading projects…</p>}>
        <ProjectList searchParams={searchParams} />
      </Suspense>
    </>
  );
}
