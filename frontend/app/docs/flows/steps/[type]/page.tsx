import { StepPage } from "@/components/composer/docs/step-reference";

export default async function StepTypePage({ params }: { params: Promise<{ type: string }> }) {
  const { type } = await params;
  return <StepPage type={type} />;
}
