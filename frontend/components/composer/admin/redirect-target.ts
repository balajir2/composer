/** Build the URL an old admin page redirects to, keeping its query string. */
export function adminRedirect(
  target: string,
  tab: string,
  searchParams: Record<string, string | string[] | undefined>
): string {
  const params = new URLSearchParams({ tab });
  for (const [key, value] of Object.entries(searchParams)) {
    if (key === "tab" || value === undefined) continue;
    for (const v of Array.isArray(value) ? value : [value]) {
      params.append(key, v);
    }
  }
  return `${target}?${params.toString()}`;
}
