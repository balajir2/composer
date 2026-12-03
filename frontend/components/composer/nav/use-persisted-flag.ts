"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * A boolean kept in localStorage ("1" / "0"). The stored value is read after
 * mount so server and first client render agree; storage failures are ignored.
 */
export function usePersistedFlag(key: string, fallback: boolean): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState(fallback);

  useEffect(() => {
    try {
      const stored = localStorage.getItem(key);
      // eslint-disable-next-line react-hooks/set-state-in-effect -- must read after mount to avoid a hydration mismatch
      if (stored === "1") setValue(true);
      else if (stored === "0") setValue(false);
    } catch {
      // storage unavailable: keep the fallback
    }
  }, [key]);

  const set = useCallback(
    (v: boolean) => {
      setValue(v);
      try {
        localStorage.setItem(key, v ? "1" : "0");
      } catch {
        // storage unavailable: the choice lasts for this page view only
      }
    },
    [key]
  );

  return [value, set];
}
