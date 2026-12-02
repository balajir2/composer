import { Badge } from "@/components/ui/badge";

const VARIANT = {
  production: "default",
  template: "secondary",
  draft: "outline",
} as const;

/** draft / template / production, styled so the three read differently at a glance. */
export function WorkflowStatusBadge({ status }: { status: string }) {
  const variant = VARIANT[status as keyof typeof VARIANT] ?? "outline";
  return <Badge variant={variant}>{status}</Badge>;
}
