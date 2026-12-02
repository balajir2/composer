"use client";

import { Children, isValidElement, type ComponentProps, type ReactNode } from "react";
import Link from "next/link";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSlug from "rehype-slug";
import { CodeBlock } from "./code-block";
import { DocImage } from "./doc-image";
import { MermaidBlock } from "./mermaid-block";

const ASSET_PREFIX = "/documents/assets/";

function heading(Tag: "h1" | "h2" | "h3" | "h4" | "h5" | "h6") {
  function Heading({ id, children }: ComponentProps<"h1">) {
    return (
      <Tag id={id} className="group scroll-mt-20">
        {children}
        {id ? (
          <a
            href={`#${id}`}
            aria-label="Link to section"
            className="ml-2 text-muted-foreground no-underline opacity-0 transition-opacity focus:opacity-100 group-hover:opacity-100 print:hidden"
          >
            #
          </a>
        ) : null}
      </Tag>
    );
  }
  return Heading;
}

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return "";
}

function Anchor({ href, children }: ComponentProps<"a">) {
  if (!href) return <>{children}</>;
  if (href.startsWith("/")) return <Link href={href}>{children}</Link>;
  if (href.startsWith("#")) return <a href={href}>{children}</a>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

function Pre({ children }: ComponentProps<"pre">) {
  const only = Children.toArray(children)[0];
  if (!isValidElement<{ className?: string; children?: ReactNode }>(only)) {
    return <pre>{children}</pre>;
  }
  const language = /language-([\w+#-]+)/.exec(only.props.className ?? "")?.[1] ?? "text";
  const code = textOf(only.props.children).replace(/\n$/, "");
  if (language === "mermaid") return <MermaidBlock code={code} />;
  return <CodeBlock code={code} language={language} />;
}

function Img({ src, alt }: ComponentProps<"img">) {
  // Only the app's own authenticated assets are loaded; remote images are never fetched.
  if (typeof src === "string" && src.startsWith(ASSET_PREFIX)) {
    return <DocImage src={src} alt={alt ?? ""} />;
  }
  return alt ? <span className="italic text-muted-foreground">{alt}</span> : null;
}

const COMPONENTS: Components = {
  h1: heading("h1"),
  h2: heading("h2"),
  h3: heading("h3"),
  h4: heading("h4"),
  h5: heading("h5"),
  h6: heading("h6"),
  a: Anchor,
  pre: Pre,
  img: Img,
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
};

const REMARK_PLUGINS = [remarkGfm];
const REHYPE_PLUGINS = [rehypeSlug];

/**
 * Renders documentation Markdown. Raw HTML is never enabled (no `rehype-raw`), so HTML in a
 * document shows as text. Heading ids come from `rehype-slug`, which uses github-slugger, the
 * same rules the backend uses for the table of contents.
 */
export function MarkdownView({ markdown }: { markdown: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={REMARK_PLUGINS}
      rehypePlugins={REHYPE_PLUGINS}
      components={COMPONENTS}
    >
      {markdown}
    </ReactMarkdown>
  );
}
