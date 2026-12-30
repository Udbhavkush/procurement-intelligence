import type { Metadata } from "next";
import { Suspense } from "react";
import { ReviewList } from "@/components/ReviewList";
import { number } from "@/lib/format";
import { load } from "@/lib/server";
import type { FeedbackPage } from "@/lib/types";

export const metadata: Metadata = { title: "Feedback" };

async function Feedback() {
  const { waiting, totals } = (await load<FeedbackPage>("/api/feedback"))!;
  return (
    <>
      <dl className="tiles">
        <div>
          <dt>Answers rated</dt>
          <dd>{number(totals.answers)}</dd>
        </div>
        <div>
          <dt>Rated helpful</dt>
          <dd>{number(totals.helpful)}</dd>
        </div>
        <div>
          <dt>Approved notes</dt>
          <dd>{number(totals.approved)}</dd>
        </div>
        <div>
          <dt>Waiting for review</dt>
          <dd>{number(waiting.length)}</dd>
        </div>
      </dl>
      {waiting.length === 0 && <p>Nothing is waiting for review.</p>}
      <ReviewList items={waiting} />
    </>
  );
}

export default function FeedbackReviewPage() {
  return (
    <>
      <h1>Feedback</h1>
      <p className="lead">
        Approved notes appear beside answers to similar questions. They never change the answer.
      </p>
      <Suspense fallback={<p className="muted">Loading…</p>}>
        <Feedback />
      </Suspense>
    </>
  );
}
