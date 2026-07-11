import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ReactNode } from "react";
import { api, fmtUsd, type StartupDetail } from "../api";
import { Loading, RecommendationBadge, Section } from "../components/ui";

const ROWS: [string, (d: StartupDetail) => ReactNode][] = [
  ["Verdict", (d) => <RecommendationBadge value={d.score?.recommendation ?? null} />],
  ["Asking price", (d) => fmtUsd(d.startup.asking_price_usd)],
  ["MRR", (d) => fmtUsd(d.snapshots.at(-1)?.mrr_usd ?? null)],
  [
    "Revenue multiple",
    (d) => {
      const m = d.calculated_metrics["price_to_annual_revenue"];
      return m?.available && m.value != null ? `${m.value}×` : "—";
    },
  ],
  ["Overall score", (d) => d.score?.overall_score?.toFixed(0) ?? "—"],
  ["Confidence", (d) => d.score?.confidence_score?.toFixed(0) ?? "—"],
  ["MENA", (d) => d.score?.mena_score?.toFixed(0) ?? "—"],
  ["Operator fit", (d) => d.score?.operator_fit_score?.toFixed(0) ?? "—"],
  [
    "Critical flags",
    (d) => String(d.red_flags.filter((f) => f.severity === "critical").length),
  ],
  ["High flags", (d) => String(d.red_flags.filter((f) => f.severity === "high").length)],
  [
    "Deal structure",
    (d) => (d.memo?.deal_structure?.["available"] ? "recommended" : "run `trustmrr memo`"),
  ],
];

const SERIES = [
  "var(--series-1)",
  "var(--series-2)",
  "var(--series-3)",
  "var(--series-4)",
  "var(--series-5)",
];

const DIMENSIONS = [
  "revenue_quality", "revenue_scale", "growth_quality", "profitability",
  "valuation_attractiveness", "customer_diversification", "business_maturity",
  "operational_simplicity", "technical_provider_risk", "mena_suitability",
  "operator_fit",
];

export default function Compare() {
  const [selected, setSelected] = useState<string[]>([]);
  const { data: all } = useQuery({ queryKey: ["startups", ""], queryFn: () => api.startups() });
  const { data, error, isLoading } = useQuery({
    queryKey: ["compare", selected.join(",")],
    queryFn: () => api.compare(selected),
    enabled: selected.length >= 2 && selected.length <= 5,
  });

  const toggle = (slug: string) =>
    setSelected((cur) =>
      cur.includes(slug) ? cur.filter((s) => s !== slug) : cur.length < 5 ? [...cur, slug] : cur,
    );

  const dimData =
    data &&
    DIMENSIONS.map((dim) => {
      const row: Record<string, unknown> = { dimension: dim.replaceAll("_", " ") };
      for (const d of data) {
        row[d.startup.name] = d.score?.dimension_scores[dim]?.raw_score ?? null;
      }
      return row;
    });

  return (
    <div className="space-y-6">
      <Section title="Pick 2–5 companies">
        <div className="flex flex-wrap gap-2">
          {(all ?? []).map((s) => (
            <button
              key={s.slug}
              onClick={() => toggle(s.slug)}
              className="rounded-full border px-3 py-1 text-sm"
              style={{
                borderColor: selected.includes(s.slug) ? "var(--series-1)" : "var(--gridline)",
                background: selected.includes(s.slug) ? "var(--series-1)" : "transparent",
                color: selected.includes(s.slug) ? "#fff" : "var(--text-primary)",
              }}
            >
              {s.name}
            </button>
          ))}
        </div>
      </Section>

      {selected.length < 2 && (
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          Select at least two companies to compare.
        </p>
      )}
      {isLoading && selected.length >= 2 && <Loading error={error as Error | null} />}

      {data && (
        <>
          <Section title="Financial & score comparison">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left" style={{ borderColor: "var(--gridline)" }}>
                    <th className="py-2 pr-3" />
                    {data.map((d) => (
                      <th key={d.startup.slug} className="py-2 pr-3 font-semibold">
                        {d.startup.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {ROWS.map(([label, fn]) => (
                    <tr key={label} className="border-b" style={{ borderColor: "var(--gridline)" }}>
                      <td className="py-2 pr-3 font-medium" style={{ color: "var(--text-secondary)" }}>
                        {label}
                      </td>
                      {data.map((d) => (
                        <td key={d.startup.slug} className="tabular py-2 pr-3">
                          {fn(d)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <Section title="Dimension scores side by side">
            <ResponsiveContainer width="100%" height={420}>
              <BarChart data={dimData ?? []} layout="vertical" margin={{ left: 120, right: 16 }}>
                <CartesianGrid stroke="var(--gridline)" horizontal={false} />
                <XAxis type="number" domain={[0, 100]} tick={{ fill: "var(--text-muted)", fontSize: 11 }} />
                <YAxis
                  type="category"
                  dataKey="dimension"
                  width={130}
                  tick={{ fill: "var(--text-secondary)", fontSize: 11 }}
                />
                <Tooltip />
                <Legend />
                {data.map((d, i) => (
                  <Bar
                    key={d.startup.slug}
                    dataKey={d.startup.name}
                    fill={SERIES[i]}
                    radius={[0, 4, 4, 0]}
                    maxBarSize={12}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </Section>
        </>
      )}
    </div>
  );
}
