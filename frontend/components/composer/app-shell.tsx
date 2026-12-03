"use client";

import Link from "next/link";
import { useSession } from "next-auth/react";
import { PanelLeftClose, PanelLeftOpen } from "lucide-react";

import { cn } from "@/lib/utils";
import { AccountMenu } from "./account-menu";
import { ComposerLogo } from "./composer-logo";
import { usePersistedFlag } from "./nav/use-persisted-flag";
import { RoleNav } from "./role-nav";

const ROLE_LABELS = { designer: "Designer", runs: "Runs", admin: "Admin", docs: "Documents" };

export function AppShell({
  role,
  children,
}: {
  role: keyof typeof ROLE_LABELS;
  children: React.ReactNode;
}) {
  const { data: session } = useSession();
  const userRole = (session as unknown as { role?: "admin" | "member" })?.role ?? "member";
  const [collapsed, setCollapsed] = usePersistedFlag("composer.nav.collapsed", false);

  return (
    <div className="flex h-screen overflow-hidden print:block print:h-auto print:overflow-visible">
      {/* Branded sidebar: pinned, vertical deep-purple gradient, white
          text, pink active indicator. Collapses to an icon rail. */}
      <aside
        className={cn(
          "bg-brand-gradient flex shrink-0 flex-col transition-[width] motion-reduce:transition-none print:hidden",
          collapsed ? "w-14" : "w-64"
        )}
      >
        <Link
          href="/"
          aria-label="Composer home"
          className={cn(
            "flex items-center gap-3 border-b border-white/10 pt-6 pb-5 text-white",
            collapsed ? "justify-center px-0" : "px-5"
          )}
        >
          {/* Two glyphs: 28px each overflow the 56px rail, so shrink them there. */}
          <ComposerLogo size={collapsed ? 18 : 28} />
          {!collapsed && (
            <span className="text-[0.8rem] font-extrabold tracking-[1.5px]">COMPOSER</span>
          )}
        </Link>

        <div className="flex-1 overflow-y-auto py-4">
          <RoleNav userRole={userRole} collapsed={collapsed} />
        </div>

        <div className="border-t border-white/10 p-2">
          <AccountMenu email={session?.user?.email} collapsed={collapsed} />
          <button
            type="button"
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-pressed={collapsed}
            className="mt-1 flex w-full items-center gap-2 rounded px-2 py-1.5 text-xs text-white/60 hover:bg-white/8 hover:text-white"
          >
            {collapsed ? (
              <PanelLeftOpen className="mx-auto size-4" aria-hidden="true" />
            ) : (
              <>
                <PanelLeftClose className="size-4" aria-hidden="true" /> Collapse
              </>
            )}
          </button>
        </div>
      </aside>

      <div
        id="app-content"
        className="flex min-w-0 flex-1 flex-col overflow-y-auto print:overflow-visible"
      >
        <header className="sticky top-0 z-20 flex items-center border-b bg-background/95 px-6 py-3 backdrop-blur print:hidden">
          <h1 className="text-sm font-semibold">{ROLE_LABELS[role]}</h1>
        </header>
        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
