"use client";

export function CredentialRequestCard({ kind, detail }: { kind: string; detail: string }) {
  return (
    <div className="rounded-md border border-warning/30 bg-warning-muted p-3 text-sm">
      <p className="font-medium">Needs a credential: {kind}</p>
      <p className="text-muted-foreground">{detail}</p>
    </div>
  );
}
