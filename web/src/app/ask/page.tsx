import type { Metadata } from "next";
import { AskForm } from "@/components/AskForm";

export const metadata: Metadata = { title: "Ask the reports" };

export default function AskPage() {
  return (
    <>
      <h1>Ask the reports</h1>
      <p className="lead">
        Answers come only from World Bank reports on African health projects. Every claim is checked
        against its source, and weak evidence gets no answer.
      </p>
      <AskForm />
    </>
  );
}
