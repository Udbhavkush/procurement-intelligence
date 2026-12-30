"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [
  ["/", "Plan a tender"],
  ["/ask", "Ask the reports"],
  ["/projects", "Projects"],
  ["/feedback", "Feedback"],
  ["/health", "Model and data"],
] as const;

export function NavLinks({ path }: { path?: string }) {
  return PAGES.map(([href, name]) => {
    const current = path === href || (href !== "/" && path?.startsWith(`${href}/`));
    return (
      <Link key={href} href={href} aria-current={current ? "page" : undefined}>
        {name}
      </Link>
    );
  });
}

export function Nav() {
  return <NavLinks path={usePathname()} />;
}
