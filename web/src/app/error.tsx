"use client";

export default function ErrorPage({ retry }: { error: unknown; retry: () => void }) {
  return (
    <section className="card">
      <h1>This page could not load</h1>
      <p>
        The API may not be running. Start it with <code>uv run procurement api</code>, then try
        again.
      </p>
      <button className="primary" onClick={() => retry()}>
        Try again
      </button>
    </section>
  );
}
