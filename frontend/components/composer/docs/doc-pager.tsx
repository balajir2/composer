import Link from "next/link";
import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import type { PageLinkType } from "./types";

function PagerCard({ page, direction }: { page: PageLinkType; direction: "Previous" | "Next" }) {
  const next = direction === "Next";
  return (
    <Link
      href={`/docs/${page.slug}`}
      className={`flex flex-1 flex-col gap-1 rounded-lg border p-4 no-underline transition-colors hover:bg-muted ${next ? "items-end text-right" : ""}`}
    >
      <span className="flex items-center gap-1 text-xs text-muted-foreground">
        {!next && <ChevronLeftIcon aria-hidden className="size-3" />}
        {direction}
        {next && <ChevronRightIcon aria-hidden className="size-3" />}
      </span>
      <span className="font-medium">{page.title}</span>
    </Link>
  );
}

/** Previous and next cards under a document. */
export function DocPager({
  prev,
  next,
}: {
  prev?: PageLinkType | null;
  next?: PageLinkType | null;
}) {
  if (!prev && !next) return null;
  return (
    <nav aria-label="Previous and next pages" className="mt-10 flex gap-4 print:hidden">
      {prev ? <PagerCard page={prev} direction="Previous" /> : <span className="flex-1" />}
      {next ? <PagerCard page={next} direction="Next" /> : <span className="flex-1" />}
    </nav>
  );
}
