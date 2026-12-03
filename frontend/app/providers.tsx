"use client";

import { SessionProvider } from "next-auth/react";
import { ThemeProvider } from "next-themes";
import { QueryProvider } from "@/lib/query-client";
import { Toaster } from "@/components/ui/sonner";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <SessionProvider>
        <QueryProvider>
          {children}
          <Toaster
            richColors
            position="top-right"
            closeButton
            duration={4000}
            toastOptions={{ duration: 4000 }}
          />
        </QueryProvider>
      </SessionProvider>
    </ThemeProvider>
  );
}
