"use client";

import { Suspense } from "react";
import { InsightsPage } from "@/components/composer/insights/insights-page";
import { Skeleton } from "@/components/ui/skeleton";

export default function DesignerInsightsPage() {
  return (
    <Suspense fallback={<Skeleton className="h-40 w-full" />}>
      <InsightsPage audience="designer" />
    </Suspense>
  );
}
