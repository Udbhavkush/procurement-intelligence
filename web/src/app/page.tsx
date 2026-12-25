import { Suspense } from "react";
import { Planner } from "@/components/Planner";
import { load } from "@/lib/server";
import type { Options } from "@/lib/types";

async function LoadedPlanner() {
  const options = await load<Options>("/api/options");
  return <Planner options={options!} />;
}

export default function PlanPage() {
  return (
    <>
      <h1>Plan a tender</h1>
      <p className="lead">
        See how long a health procurement is likely to take, what went wrong in similar ones, and
        the report page behind each point.
      </p>
      <Suspense fallback={<p className="muted">Loading the form…</p>}>
        <LoadedPlanner />
      </Suspense>
    </>
  );
}
