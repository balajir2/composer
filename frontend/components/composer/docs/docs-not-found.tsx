"use client";

import Link from "next/link";
import { FocusHeading } from "./focus-heading";
import { DocsSearchButton } from "./docs-search-button";
import { DocsShell } from "./docs-shell";

export const DOC_SECTIONS = [
  { label: "User manuals", href: "/docs/manuals/getting-started" },
  { label: "Flow definitions", href: "/docs/flows/steps" },
  { label: "Architecture", href: "/docs/architecture/architecture" },
  { label: "Operations", href: "/docs/operations/overview" },
  { label: "API reference", href: "/docs/api/reference" },
];

export function DocsNotFound({ message }: { message?: string } = {}) {
  return (
    <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }, { label: "Not found" }]}>
      <FocusHeading>Page not found</FocusHeading>
      <p>
        {message ??
          "That documentation page does not exist, or it has moved. Try searching, or browse by section."}
      </p>
      <div className="not-prose my-6">
        <DocsSearchButton className="w-full max-w-md justify-start" />
      </div>
      <ul>
        {DOC_SECTIONS.map((s) => (
          <li key={s.href}>
            <Link href={s.href}>{s.label}</Link>
          </li>
        ))}
      </ul>
    </DocsShell>
  );
}
