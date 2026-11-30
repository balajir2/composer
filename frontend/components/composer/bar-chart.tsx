export type BarSeries = { key: string; label: string; className: string };
export type Bar = { label: string; values: Record<string, number> };

/** Stacked bars in plain SVG. Each bar is an accessible image whose name lists its values. */
export function BarChart({
  bars,
  series,
  height = 160,
}: {
  bars: Bar[];
  series: BarSeries[];
  height?: number;
}) {
  const totals = bars.map((b) => series.reduce((sum, s) => sum + (b.values[s.key] ?? 0), 0));
  const max = Math.max(0, ...totals);
  if (max === 0) {
    return <p className="text-sm text-muted-foreground">No data in this period</p>;
  }
  const width = 100 / bars.length;
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" className="h-40 w-full">
        {bars.map((bar, i) => {
          let y = height;
          const name = `${bar.label}: ${series.map((s) => `${s.label} ${bar.values[s.key] ?? 0}`).join(", ")}`;
          return (
            <g key={bar.label} role="img" aria-label={name}>
              <title>{name}</title>
              {series.map((s) => {
                const h = ((bar.values[s.key] ?? 0) / max) * (height - 4);
                y -= h;
                return h > 0 ? (
                  <rect
                    key={s.key}
                    x={i * width + width * 0.15}
                    y={y}
                    width={width * 0.7}
                    height={h}
                    className={s.className}
                  />
                ) : null;
              })}
            </g>
          );
        })}
      </svg>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{bars[0]?.label}</span>
        <span>{bars[bars.length - 1]?.label}</span>
      </div>
      <ul className="flex flex-wrap gap-3 text-xs">
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-1">
            <svg viewBox="0 0 10 10" className="h-3 w-3" aria-hidden="true">
              <rect width="10" height="10" className={s.className} />
            </svg>
            {s.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
