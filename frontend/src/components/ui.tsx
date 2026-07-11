/** Small shared UI pieces: stat tiles, badges, section cards. */

import type { ReactNode } from "react";

export function StatTile({
  label,
  value,
  hint,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
}) {
  return (
    <div className="card p-4">
      <div className="text-xs uppercase tracking-wide" style={{ color: "var(--text-muted)" }}>
        {label}
      </div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
      {hint && (
        <div className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
          {hint}
        </div>
      )}
    </div>
  );
}

const RECO_STYLE: Record<string, { color: string; icon: string; label: string }> = {
  buy: { color: "var(--status-good)", icon: "✓", label: "Buy" },
  investigate: { color: "var(--status-warning)", icon: "?", label: "Investigate" },
  watch: { color: "var(--text-muted)", icon: "◔", label: "Watch" },
  reject: { color: "var(--status-critical)", icon: "✕", label: "Reject" },
};

export function RecommendationBadge({ value }: { value: string | null }) {
  if (!value) return <span style={{ color: "var(--text-muted)" }}>—</span>;
  const s = RECO_STYLE[value] ?? RECO_STYLE.watch;
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium"
      style={{ borderColor: s.color, color: "var(--text-primary)" }}
    >
      <span aria-hidden style={{ color: s.color }}>
        {s.icon}
      </span>
      {s.label}
    </span>
  );
}

const SEVERITY_COLOR: Record<string, string> = {
  critical: "var(--status-critical)",
  high: "var(--status-serious)",
  medium: "var(--status-warning)",
  low: "var(--text-muted)",
  informational: "var(--text-muted)",
};

export function SeverityBadge({ value }: { value: string }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-semibold uppercase"
      style={{ color: SEVERITY_COLOR[value] ?? "var(--text-muted)" }}
    >
      ⚑ {value}
    </span>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card p-4">
      <h2 className="mb-3 text-sm font-semibold" style={{ color: "var(--text-secondary)" }}>
        {title}
      </h2>
      {children}
    </section>
  );
}

export function ScoreCell({ value }: { value: number | null }) {
  if (value == null) return <span style={{ color: "var(--text-muted)" }}>—</span>;
  return <span className="tabular font-medium">{value.toFixed(0)}</span>;
}

export function Loading({ error }: { error?: Error | null }) {
  if (error)
    return (
      <div className="card m-4 p-4" style={{ color: "var(--status-critical)" }}>
        Failed to load: {error.message}. Is the API running? (`make api`)
      </div>
    );
  return (
    <div className="m-4 p-4" style={{ color: "var(--text-muted)" }}>
      Loading…
    </div>
  );
}
