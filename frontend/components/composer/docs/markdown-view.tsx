"use client";

import {
  Children,
  isValidElement,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import Link from "next/link";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSlug from "rehype-slug";
import { CodeBlock } from "./code-block";
import { DocImage } from "./doc-image";
import { MermaidBlock } from "./mermaid-block";

const ASSET_PREFIX = "/documents/assets/";

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return "";
}

type HeadingTag = "h1" | "h2" | "h3" | "h4" | "h5" | "h6";

function heading(Tag: HeadingTag) {
  function Heading({ id, children }: ComponentProps<"h1">) {
    const [copied, setCopied] = useState(false);
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
    useEffect(
      () => () => {
        if (timer.current) clearTimeout(timer.current);
      },
      []
    );

    // The link still navigates (so the hash updates); it also copies the full URL.
    async function copyLink() {
      if (!id) return;
      try {
        await navigator.clipboard.writeText(new URL(`#${id}`, window.location.href).href);
      } catch {
        return;
      }
      setCopied(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 2000);
    }

    return (
      <Tag id={id} className="group scroll-mt-20 outline-none">
        {children}
        {id ? (
          <>
            <a
              href={`#${id}`}
              aria-label={`Link to section: ${textOf(children)}`}
              onClick={copyLink}
              className="ml-2 text-muted-foreground no-underline opacity-0 transition-opacity focus-visible:opacity-100 group-hover:opacity-100 print:hidden [@media(pointer:coarse)]:opacity-60"
            >
              #
            </a>
            <span role="status" aria-live="polite" className="sr-only">
              {copied ? "Link copied" : ""}
            </span>
          </>
        ) : null}
      </Tag>
    );
  }
  return Heading;
}

function Anchor({ href, children }: ComponentProps<"a">) {
  if (!href) return <>{children}</>;
  // "//host/path" is protocol-relative, i.e. another site, not an in-app path.
  if (href.startsWith("/") && !href.startsWith("//")) return <Link href={href}>{children}</Link>;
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
  const language = /language-([\w+#-]+)/.exec(only.props.className ?? "")?.[1] ?? "";
  const code = textOf(only.props.children).replace(/\n$/, "");
  if (language === "mermaid") return <MermaidBlock code={code} />;
  return <CodeBlock code={code} language={language} />;
}

/** The asset path the backend serves, or null for anything else (other origins, `..` escapes). */
function assetPath(src: string): string | null {
  if (!src.startsWith("/") || src.startsWith("//")) return null;
  // URL resolves "." and ".." segments (also when percent-encoded), so check the result.
  const url = new URL(src, "http://assets.invalid");
  if (url.origin !== "http://assets.invalid" || !url.pathname.startsWith(ASSET_PREFIX)) return null;
  return url.pathname + url.search;
}

function Img({ src, alt }: ComponentProps<"img">) {
  // Only the app's own authenticated assets are loaded; remote images are never fetched.
  const path = typeof src === "string" ? assetPath(src) : null;
  if (path) return <DocImage src={path} alt={alt ?? ""} />;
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
// Same ids as the H1 (they come from the text), just not a second page title.
const DEMOTED_COMPONENTS: Components = { ...COMPONENTS, h1: heading("h2") };

const REMARK_PLUGINS = [remarkGfm];
const REHYPE_PLUGINS = [rehypeSlug];

/**
 * Renders documentation Markdown. Raw HTML is never enabled (no `rehype-raw`), so HTML in a
 * document shows as text. Heading ids come from `rehype-slug`, which uses github-slugger, the
 * same rules the backend uses for the table of contents; the Markdown is rendered whole (a
 * leading H1 included) so duplicate-heading numbering matches the server.
 */
export function MarkdownView({
  markdown,
  demoteTitle = false,
}: {
  markdown: string;
  /** Show a leading H1 as an H2, for a page that already has its own title. */
  demoteTitle?: boolean;
}) {
  return (
    <ReactMarkdown
      remarkPlugins={REMARK_PLUGINS}
      rehypePlugins={REHYPE_PLUGINS}
      components={demoteTitle ? DEMOTED_COMPONENTS : COMPONENTS}
    >
      {markdown}
    </ReactMarkdown>
  );
}
