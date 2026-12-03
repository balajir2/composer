import { Suspense } from "react";

import { BuiltInToolsPanel } from "@/components/composer/admin/built-in-tools-panel";
import { McpServersPanel } from "@/components/composer/admin/mcp-servers-panel";
import { TabbedPage } from "@/components/composer/admin/tabbed-page";

export default function AdminToolsPage() {
  return (
    <Suspense fallback={null}>
      <TabbedPage
        title="Tools & MCP"
        defaultTab="builtin"
        tabs={[
          { id: "builtin", label: "Built-in tools", content: <BuiltInToolsPanel /> },
          { id: "mcp", label: "MCP servers", content: <McpServersPanel /> },
        ]}
      />
    </Suspense>
  );
}
