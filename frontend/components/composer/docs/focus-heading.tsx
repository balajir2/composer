"use client";

import { useEffect, useRef } from "react";

/** An H1 that takes focus when it appears, so screen readers announce a new view. */
export function FocusHeading({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="outline-hidden">
      {children}
    </h1>
  );
}
