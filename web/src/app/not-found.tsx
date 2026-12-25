import Link from "next/link";

export default function NotFound() {
  return (
    <section className="card">
      <h1>Not found</h1>
      <p>
        There is no page or project here. <Link href="/projects">See all projects</Link>
      </p>
    </section>
  );
}
