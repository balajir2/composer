import { Suspense } from "react";

import { LlmKeysPanel } from "@/components/composer/admin/llm-keys-panel";
import { LlmModelsPanel } from "@/components/composer/admin/llm-models-panel";
import { TabbedPage } from "@/components/composer/admin/tabbed-page";

export default function AdminModelsPage() {
  return (
    <Suspense fallback={null}>
      <TabbedPage
        title="Models & keys"
        defaultTab="models"
        tabs={[
          { id: "models", label: "Models", content: <LlmModelsPanel /> },
          { id: "keys", label: "API keys", content: <LlmKeysPanel /> },
        ]}
      />
    </Suspense>
  );
}
