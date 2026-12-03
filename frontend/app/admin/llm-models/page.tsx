import { redirect } from "next/navigation";

import { adminRedirect } from "@/components/composer/admin/redirect-target";

// Old URL kept alive (bookmarks, the MCP OAuth callback); the query survives.
export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  redirect(adminRedirect("/admin/models", "models", await searchParams));
}
