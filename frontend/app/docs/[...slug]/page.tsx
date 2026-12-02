import { DocPageView } from "@/components/composer/docs/doc-page-view";

export default async function DocPage({ params }: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await params;
  // Each segment arrives percent-decoded already; the API call re-encodes them.
  return <DocPageView slug={slug.join("/")} />;
}
