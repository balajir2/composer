import { WorkflowDocView } from "@/components/composer/docs/workflow-doc-view";

export default async function WorkflowDocPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <WorkflowDocView id={id} />;
}
