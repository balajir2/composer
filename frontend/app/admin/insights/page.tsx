"use client";

import { Suspense } from "react";
import { InsightsPage } from "@/components/composer/insights/insights-page";
import { Skeleton } from "@/components/ui/skeleton";

export default function AdminInsightsPage() {
  return (
    <Suspense fallback={<Skeleton className="h-40 w-full" />}>
      <InsightsPage audience="admin" />
    </Suspense>
  );
}
