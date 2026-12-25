import type { Metadata } from "next";
import { Suspense } from "react";
import { Nav, NavLinks } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Procurement Intelligence", template: "%s · Procurement Intelligence" },
  description: "Tender timelines, risks and lessons from World Bank health projects",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <div>
            <span className="brand">Procurement Intelligence</span>
            <nav>
              <Suspense fallback={<NavLinks />}>
                <Nav />
              </Suspense>
            </nav>
          </div>
        </header>
        <main>{children}</main>
        <footer>
          Built on World Bank open data. Estimates and answers support a decision; they don’t replace
          a procurement specialist’s review.
        </footer>
      </body>
    </html>
  );
}
