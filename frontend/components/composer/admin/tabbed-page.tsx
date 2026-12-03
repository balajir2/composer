"use client";

import type { ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export interface TabbedPageTab {
  id: string;
  label: string;
  content: ReactNode;
}

/** One admin page with several panels; the active one lives in `?tab=`. */
export function TabbedPage({
  title,
  description,
  tabs,
  defaultTab,
}: {
  title: string;
  description?: string;
  tabs: TabbedPageTab[];
  defaultTab: string;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const requested = useSearchParams()?.get("tab") ?? null;
  const active = tabs.some((t) => t.id === requested) ? requested! : defaultTab;

  const select = (id: string) => {
    router.replace(`${pathname}?tab=${id}`, { scroll: false });
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-2xl font-semibold">{title}</h2>
        {description ? <p className="text-sm text-muted-foreground">{description}</p> : null}
      </div>
      <Tabs value={active} onValueChange={(v) => select(String(v))}>
        <TabsList>
          {tabs.map((t) => (
            <TabsTrigger key={t.id} value={t.id}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {tabs.map((t) => (
          <TabsContent key={t.id} value={t.id}>
            {t.content}
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
