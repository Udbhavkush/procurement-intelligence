import type { Answer, AnswerEvent } from "./types";

/** Ask a question and report each step as the server finishes it. */
export async function askQuestion(
  body: { question: string; country_code?: string; project_id?: string },
  onStep: (step: string) => void,
  signal: AbortSignal,
): Promise<Answer> {
  const response = await fetch("/api/answers", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error("The question could not be sent. Is the API running?");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    pending += value;
    const lines = pending.split("\n");
    pending = lines.pop() ?? "";
    for (const line of lines) {
      const event: AnswerEvent = JSON.parse(line);
      if (event.type === "step") onStep(event.step);
      if (event.type === "answer") return event.answer;
      if (event.type === "error") throw new Error(event.message);
    }
  }
  throw new Error("The connection closed before the answer was finished.");
}
