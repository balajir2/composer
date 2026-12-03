"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  getInsights,
  INSIGHTS_RANGES,
  type InsightsRange,
  type InsightsResponse,
} from "@/lib/api/insights";
import { BarChart } from "@/components/composer/bar-chart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const STATUS_SERIES = [
  { key: "completed", label: "Completed", className: "fill-success" },
  { key: "failed", label: "Failed", className: "fill-destructive" },
  { key: "waiting", label: "Waiting for approval", className: "fill-warning" },
  { key: "canceled", label: "Canceled", className: "fill-muted-foreground" },
  { key: "inProgress", label: "Running or queued", className: "fill-(--chart-3)" },
];
// Backed by the --chart-* tokens, so both themes read.
const MODEL_COLOURS = [
  "fill-(--chart-1)",
  "fill-(--chart-3)",
  "fill-(--chart-5)",
  "fill-(--chart-4)",
  "fill-(--chart-2)",
  "fill-muted-foreground",
];

// Approval wait is measured from execution_attempts, which records from this date
// (Alembic revision 0005_execution_attempts).
const ATTEMPT_HISTORY_START = "27 Nov 2026";

const fmtInt = (n: number) => n.toLocaleString();
const fmtSeconds = (s: number | null | undefined) =>
  s == null
    ? "—"
    : s < 120
      ? `${Math.round(s)} s`
      : s < 7200
        ? `${Math.round(s / 60)} min`
        : `${(s / 3600).toFixed(1)} h`;
const fmtPct = (r: number | null | undefined) => (r == null ? "—" : `${Math.round(r * 100)}%`);
const fmtDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

function Stat({ title, value }: { title: string; value: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground">{title}</CardTitle>
      </CardHeader>
      <CardContent className="text-2xl font-semibold">{value}</CardContent>
    </Card>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Body({ data }: { data: InsightsResponse }) {
  const h = data.headline;
  const models = [...new Set(data.tokens.byDay.map((d) => d.model))];
  const tokenDays = [...new Set(data.tokens.byDay.map((d) => d.day))];
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat title="Runs" value={fmtInt(h.runs)} />
        <Stat title="Success rate" value={fmtPct(h.successRate)} />
        <Stat title="Median run time" value={fmtSeconds(h.medianRunSeconds)} />
        <Stat
          title="LLM tokens (in / out)"
          value={`${fmtInt(h.inputTokens)} / ${fmtInt(h.outputTokens)}`}
        />
      </div>
      {h.runs === 0 ? (
        <p className="text-sm text-muted-foreground">No runs in this period</p>
      ) : (
        <>
          <Section title="Volume">
            <BarChart
              series={STATUS_SERIES}
              bars={data.volume.map((d) => ({
                label: fmtDay(d.day),
                values: {
                  completed: d.completed,
                  failed: d.failed,
                  canceled: d.canceled,
                  waiting: d.waiting,
                  inProgress: d.inProgress,
                },
              }))}
            />
          </Section>
          <Section title="Failures">
            {data.failures.byCode.length === 0 ? (
              <p className="text-sm text-muted-foreground">No failures in this period</p>
            ) : (
              <table className="w-full text-sm" aria-label="Failures by reason">
                <thead className="text-left text-muted-foreground">
                  <tr>
                    <th scope="col">Reason</th>
                    <th scope="col">Count</th>
                    <th scope="col">Workflows</th>
                  </tr>
                </thead>
                <tbody>
                  {data.failures.byCode.map((f) => (
                    <tr key={f.failureCode ?? "none"} className="border-t align-top">
                      <td className="py-2 pr-4">
                        <code>{f.failureCode ?? "unclassified"}</code>
                        <div className="text-muted-foreground">{f.guidance}</div>
                      </td>
                      <td className="py-2 pr-4">{f.count}</td>
                      <td className="py-2">{f.workflows.map((w) => w.name).join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {data.failures.recent.length > 0 && (
              <ul className="space-y-1 text-sm" aria-label="Recent failed runs">
                {data.failures.recent.map((r, i) => (
                  <li key={r.executionId ?? `hidden-${i}`} className="flex flex-wrap gap-2">
                    {r.viewable && r.executionId ? (
                      <Link
                        className="underline"
                        href={`/runs/${r.workflow.id}/executions/${r.executionId}`}
                      >
                        {r.workflow.name}
                      </Link>
                    ) : (
                      <span>
                        {r.workflow.name} ·{" "}
                        <span className="text-muted-foreground">Run by another user</span>
                      </span>
                    )}
                    <span className="text-muted-foreground">
                      {new Date(r.failedAt).toLocaleString()}
                    </span>
                    <code>{r.failureCode ?? "unclassified"}</code>
                    {r.viewable && r.error && (
                      <span className="text-muted-foreground">{r.error}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Speed">
            {data.speed.workflows.length > 0 && (
              <table className="w-full text-sm" aria-label="Speed by workflow">
                <thead className="text-left text-muted-foreground">
                  <tr>
                    <th scope="col">Workflow</th>
                    <th scope="col">Runs</th>
                    <th scope="col">Median</th>
                    <th scope="col">Slowest</th>
                  </tr>
                </thead>
                <tbody>
                  {data.speed.workflows.map((w) => (
                    <tr key={w.workflow.id} className="border-t">
                      <td className="py-2 pr-4">{w.workflow.name}</td>
                      <td>{w.runs}</td>
                      <td>{fmtSeconds(w.medianSeconds)}</td>
                      <td>{fmtSeconds(w.maxSeconds)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {data.speed.slowestSteps.length > 0 && (
              <>
                <h4 className="pt-2 text-sm font-medium">
                  Slowest steps (latest 2,000 runs in this period)
                </h4>
                <table className="w-full text-sm" aria-label="Slowest steps">
                  <thead className="text-left text-muted-foreground">
                    <tr>
                      <th scope="col">Step</th>
                      <th scope="col">Workflow</th>
                      <th scope="col">Median</th>
                      <th scope="col">Slowest</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.speed.slowestSteps.map((s) => (
                      <tr key={`${s.workflow.id}-${s.nodeId}`} className="border-t">
                        <td className="py-2 pr-4">{s.nodeLabel}</td>
                        <td>{s.workflow.name}</td>
                        <td>{fmtSeconds(s.medianMs / 1000)}</td>
                        <td>{fmtSeconds(s.maxMs / 1000)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
            <p className="text-sm">
              Approval wait: median {fmtSeconds(data.speed.approvalWait.medianSeconds)}, longest{" "}
              {fmtSeconds(data.speed.approvalWait.maxSeconds)} ({data.speed.approvalWait.decisions}{" "}
              decisions).{" "}
              <span className="text-muted-foreground">
                Counted from {ATTEMPT_HISTORY_START}, when attempt history began.
              </span>
            </p>
          </Section>
        </>
      )}
      {(h.runs > 0 || data.tokens.byDay.length > 0) && (
        <Section title="LLM tokens">
          <BarChart
            series={models.map((m, i) => ({
              key: m,
              label: m,
              className: MODEL_COLOURS[i % MODEL_COLOURS.length] ?? "fill-muted-foreground",
            }))}
            bars={tokenDays.map((day) => ({
              label: fmtDay(day),
              values: Object.fromEntries(
                data.tokens.byDay
                  .filter((d) => d.day === day)
                  .map((d) => [d.model, d.inputTokens + d.outputTokens])
              ),
            }))}
          />
          <table className="w-full text-sm" aria-label="LLM tokens by workflow">
            <thead className="text-left text-muted-foreground">
              <tr>
                <th scope="col">Workflow</th>
                <th scope="col">Model</th>
                <th scope="col">Calls</th>
                <th scope="col">Input</th>
                <th scope="col">Output</th>
              </tr>
            </thead>
            <tbody>
              {data.tokens.byWorkflow.map((t) => (
                <tr key={`${t.workflow.id}-${t.model}`} className="border-t">
                  <td className="py-2 pr-4">{t.workflow.name}</td>
                  <td>{t.model}</td>
                  <td>{fmtInt(t.calls)}</td>
                  <td>{fmtInt(t.inputTokens)}</td>
                  <td>{fmtInt(t.outputTokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-sm text-muted-foreground">
            Token counts start when Insights shipped; earlier runs show none.
          </p>
        </Section>
      )}
    </>
  );
}

export function InsightsPage({ audience }: { audience: "admin" | "designer" }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const raw = params.get("range");
  const range: InsightsRange = INSIGHTS_RANGES.includes(raw as InsightsRange)
    ? (raw as InsightsRange)
    : "7d";
  // The backend ignores mine for non-admins; an admin on the designer page still wants only their own.
  const mine = audience === "designer" || params.get("mine") === "true";
  const q = useQuery({
    queryKey: ["insights", range, mine],
    queryFn: () => getInsights({ range, mine }),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value === null) next.delete(key);
    else next.set(key, value);
    router.replace(`${pathname}?${next.toString()}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-2xl font-semibold">Insights</h2>
        <div className="flex items-center gap-3">
          {audience === "admin" && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={mine}
                onChange={(e) => setParam("mine", e.target.checked ? "true" : null)}
              />
              Only my workflows
            </label>
          )}
          <select
            aria-label="Time range"
            className="rounded border bg-background px-2 py-1 text-sm"
            value={range}
            onChange={(e) => setParam("range", e.target.value)}
          >
            {INSIGHTS_RANGES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
      </div>
      {q.isLoading && <Skeleton className="h-40 w-full" />}
      {q.isError && (
        <Card>
          <CardContent className="flex items-center justify-between gap-4 py-4">
            <span className="text-sm">Insights could not be loaded.</span>
            <Button variant="outline" onClick={() => void q.refetch()}>
              Retry
            </Button>
          </CardContent>
        </Card>
      )}
      {q.data && <Body data={q.data} />}
    </div>
  );
}
