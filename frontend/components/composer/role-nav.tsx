"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ChevronRight } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import { activeHref, isActive, navFor, type NavGroup, type NavLink } from "./nav/nav-config";
import { usePersistedFlag } from "./nav/use-persisted-flag";

const ACTIVE_STYLE = "border-(--brand-pink) bg-(--brand-pink-alpha) font-semibold text-white";
const IDLE_STYLE = "border-transparent text-white/70 hover:bg-white/8 hover:text-white";

function EntryLink({
  link,
  active,
  collapsed,
  indent,
}: {
  link: NavLink;
  active: boolean;
  collapsed: boolean;
  indent?: boolean;
}) {
  const Icon = link.icon;
  const className = cn(
    "flex items-center gap-2.5 border-r-2 py-1.5 text-[0.82rem] transition-colors motion-reduce:transition-none",
    collapsed ? "justify-center px-0" : indent ? "pr-4 pl-8" : "px-4",
    active ? ACTIVE_STYLE : IDLE_STYLE
  );
  const body = (
    <>
      <Icon className="size-4 shrink-0" aria-hidden="true" />
      <span className={collapsed ? "sr-only" : undefined}>{link.label}</span>
    </>
  );
  if (!collapsed) {
    return (
      <Link href={link.href} className={className} aria-current={active ? "page" : undefined}>
        {body}
      </Link>
    );
  }
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Link href={link.href} className={className} aria-current={active ? "page" : undefined} />
        }
      >
        {body}
      </TooltipTrigger>
      <TooltipContent side="right">{link.label}</TooltipContent>
    </Tooltip>
  );
}

function GroupSection({
  group,
  pathname,
  active,
  collapsed,
}: {
  group: NavGroup;
  pathname: string;
  active: string | null;
  collapsed: boolean;
}) {
  const [stored, setStored] = usePersistedFlag(`composer.nav.${group.id}`, false);
  const inside = group.items.some((it) => it.href === active);
  const groupActive = isActive(pathname, group.href) || inside;
  // An explicit click wins for this page; otherwise an inside route opens the group.
  const [clicked, setClicked] = useState<{ path: string; open: boolean } | null>(null);
  const open = clicked?.path === pathname ? clicked.open : inside || stored;
  const toggle = () => {
    setClicked({ path: pathname, open: !open });
    setStored(!open);
  };
  const Icon = group.icon;

  if (collapsed) {
    return (
      <div data-active={String(groupActive)}>
        <DropdownMenu>
          <DropdownMenuTrigger
            aria-label={group.label}
            className={cn(
              "flex w-full items-center justify-center border-r-2 py-1.5 transition-colors motion-reduce:transition-none",
              groupActive ? ACTIVE_STYLE : IDLE_STYLE
            )}
          >
            <Icon className="size-4 shrink-0" aria-hidden="true" />
          </DropdownMenuTrigger>
          <DropdownMenuContent side="right" align="start" className="w-auto min-w-48">
            {group.items.map((it) => {
              const ItemIcon = it.icon;
              return (
                <DropdownMenuItem
                  key={it.href}
                  render={
                    <Link href={it.href} aria-current={it.href === active ? "page" : undefined} />
                  }
                  className={it.href === active ? "font-semibold" : undefined}
                >
                  <ItemIcon aria-hidden="true" />
                  {it.label}
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    );
  }

  return (
    <div className="flex flex-col">
      <div
        data-active={String(groupActive)}
        className={cn(
          "flex items-center border-r-2 pr-2 transition-colors motion-reduce:transition-none",
          inside && !open ? ACTIVE_STYLE : "border-transparent"
        )}
      >
        <Link
          href={group.href}
          className={cn(
            "flex flex-1 items-center gap-2.5 py-1.5 pl-4 text-[0.82rem]",
            groupActive ? "font-semibold text-white" : "text-white/70 hover:text-white"
          )}
        >
          <Icon className="size-4 shrink-0" aria-hidden="true" />
          <span>{group.label}</span>
        </Link>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? `nav-group-${group.id}` : undefined}
          aria-label={`${open ? "Collapse" : "Expand"} ${group.label}`}
          onClick={toggle}
          className="rounded p-1 text-white/70 hover:bg-white/8 hover:text-white"
        >
          <ChevronRight
            className={cn(
              "size-4 transition-transform motion-reduce:transition-none",
              open && "rotate-90"
            )}
            aria-hidden="true"
          />
        </button>
      </div>
      {open && (
        <div
          id={`nav-group-${group.id}`}
          className="flex animate-in flex-col fade-in slide-in-from-top-1 motion-reduce:animate-none"
        >
          {group.items.map((it) => (
            <EntryLink
              key={it.href}
              link={it}
              active={it.href === active}
              collapsed={false}
              indent
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function RoleNav({
  userRole,
  collapsed = false,
}: {
  /** Members see the task entries and Documents; admins additionally see Admin. */
  userRole: "admin" | "member";
  /** Icon rail: labels hidden, groups become flyout menus. */
  collapsed?: boolean;
}) {
  const pathname = usePathname();
  const { entries, groups } = navFor(userRole);
  // One list, so exactly one link is current.
  const active = activeHref(pathname, [...entries, ...groups.flatMap((g) => g.items)]);

  return (
    <TooltipProvider>
      <nav className="flex flex-col gap-1">
        {entries.map((e) => (
          <EntryLink key={e.href} link={e} active={e.href === active} collapsed={collapsed} />
        ))}
        {groups.map((g) => (
          <GroupSection
            key={g.id}
            group={g}
            pathname={pathname}
            active={active}
            collapsed={collapsed}
          />
        ))}
      </nav>
    </TooltipProvider>
  );
}
