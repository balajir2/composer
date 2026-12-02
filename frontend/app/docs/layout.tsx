import { requireSession } from "@/lib/composer-session";
import { AppShell } from "@/components/composer/app-shell";
import { DocsSearchProvider } from "@/components/composer/docs/docs-search-provider";
import { ErrorBoundary } from "@/components/composer/error-boundary";

export default async function DocsLayout({ children }: { children: React.ReactNode }) {
  await requireSession();
  return (
    <AppShell role="docs">
      <DocsSearchProvider>
        <ErrorBoundary>{children}</ErrorBoundary>
      </DocsSearchProvider>
    </AppShell>
  );
}
