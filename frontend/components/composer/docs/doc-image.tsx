"use client";

import { useEffect, useState } from "react";
import { apiFetchBlob } from "@/lib/api/client";

type Loaded = { src: string; url: string | null };

/**
 * An image served by `/documents/assets/...`. That route needs the bearer token, which an
 * `<img src>` cannot send, so the file is fetched as a blob and shown from an object URL.
 */
export function DocImage({ src, alt }: { src: string; alt: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    apiFetchBlob(src)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setLoaded({ src, url: objectUrl });
      })
      .catch(() => {
        if (!cancelled) setLoaded({ src, url: null });
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [src]);

  const current = loaded?.src === src ? loaded : null;
  if (current?.url) {
    // eslint-disable-next-line @next/next/no-img-element -- a blob: URL, which next/image cannot optimise
    return <img src={current.url} alt={alt} className="my-4 h-auto max-w-full rounded-lg border" />;
  }
  if (current) return <span className="text-sm italic text-muted-foreground">{alt}</span>;
  return (
    <span className="bg-muted/40 inline-block h-24 w-full animate-pulse rounded-lg" aria-hidden />
  );
}
