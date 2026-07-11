import { useQuery } from "@tanstack/react-query";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type SortingState,
} from "@tanstack/react-table";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtNum, fmtUsd, type StartupRow } from "../api";
import { Loading, RecommendationBadge, ScoreCell } from "../components/ui";
import { downloadCsv, toCsv } from "../lib/csv";

const col = createColumnHelper<StartupRow>();

// Stable, documented CSV column order (see docs/DATA_MODEL.md).
const CSV_COLUMNS: (keyof StartupRow & string)[] = [
  "overall_rank", "slug", "name", "category", "country", "sale_status",
  "asking_price_usd", "mrr_usd", "revenue_30d_usd", "profit_margin",
  "active_subscriptions", "growth_mrr_30d", "revenue_multiple",
  "business_age_months", "overall_score", "mena_score", "operator_fit_score",
  "confidence_score", "confidence_level", "recommendation", "budget_tier",
  "tier_rank", "critical_flags", "high_flags",
];

interface SavedView {
  name: string;
  filters: Record<string, string>;
}

const VIEWS_KEY = "trustmrr.savedViews";

function loadViews(): SavedView[] {
  try {
    return JSON.parse(localStorage.getItem(VIEWS_KEY) ?? "[]") as SavedView[];
  } catch {
    return [];
  }
}

export default function Startups() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sorting, setSorting] = useState<SortingState>([
    { id: "overall_score", desc: true },
  ]);
  const [views, setViews] = useState<SavedView[]>(loadViews);

  const params = useMemo(() => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(filters)) if (v !== "") p.set(k, v);
    return p;
  }, [filters]);

  const { data, error, isLoading } = useQuery({
    queryKey: ["startups", params.toString()],
    queryFn: () => api.startups(params),
  });

  const columns = useMemo(
    () => [
      col.accessor("overall_rank", { header: "#", cell: (c) => c.getValue() ?? "—" }),
      col.accessor("name", {
        header: "Company",
        cell: (c) => (
          <Link
            to={`/startups/${c.row.original.slug}`}
            className="font-medium hover:underline"
            style={{ color: "var(--series-1)" }}
          >
            {c.getValue()}
          </Link>
        ),
      }),
      col.accessor("asking_price_usd", { header: "Asking", cell: (c) => fmtUsd(c.getValue()) }),
      col.accessor("mrr_usd", { header: "MRR", cell: (c) => fmtUsd(c.getValue()) }),
      col.accessor("revenue_30d_usd", { header: "Rev 30d", cell: (c) => fmtUsd(c.getValue()) }),
      col.accessor("profit_margin", {
        header: "Margin",
        cell: (c) => (c.getValue() != null ? `${c.getValue()}%` : "—"),
      }),
      col.accessor("active_subscriptions", { header: "Subs", cell: (c) => fmtNum(c.getValue()) }),
      col.accessor("growth_mrr_30d", {
        header: "MRR Δ30d",
        cell: (c) => (c.getValue() != null ? `${(c.getValue()! * 100).toFixed(1)}%` : "—"),
      }),
      col.accessor("revenue_multiple", {
        header: "Multiple",
        cell: (c) => (c.getValue() != null ? `${c.getValue()}×` : "—"),
      }),
      col.accessor("overall_score", { header: "Score", cell: (c) => <ScoreCell value={c.getValue()} /> }),
      col.accessor("mena_score", { header: "MENA", cell: (c) => <ScoreCell value={c.getValue()} /> }),
      col.accessor("operator_fit_score", { header: "Fit", cell: (c) => <ScoreCell value={c.getValue()} /> }),
      col.accessor("confidence_score", { header: "Conf", cell: (c) => <ScoreCell value={c.getValue()} /> }),
      col.accessor("recommendation", {
        header: "Verdict",
        cell: (c) => <RecommendationBadge value={c.getValue()} />,
      }),
      col.accessor("critical_flags", {
        header: "⚑",
        cell: (c) =>
          c.getValue() > 0 ? (
            <span className="font-semibold" style={{ color: "var(--status-critical)" }}>
              {c.getValue()}C
            </span>
          ) : c.row.original.high_flags > 0 ? (
            <span style={{ color: "var(--status-serious)" }}>{c.row.original.high_flags}H</span>
          ) : (
            "—"
          ),
      }),
    ],
    [],
  );

  const table = useReactTable({
    data: data ?? [],
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setFilters((f) => ({ ...f, [key]: e.target.value }));

  const saveView = () => {
    const name = prompt("Name this view:");
    if (!name) return;
    const next = [...views.filter((v) => v.name !== name), { name, filters }];
    setViews(next);
    localStorage.setItem(VIEWS_KEY, JSON.stringify(next));
  };

  if (isLoading && !data) return <Loading error={error as Error | null} />;

  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-end gap-3 p-3 text-sm">
        <label className="flex flex-col gap-1">
          <span style={{ color: "var(--text-muted)" }}>Verdict</span>
          <select className="rounded border px-2 py-1" value={filters.recommendation ?? ""} onChange={set("recommendation")}>
            <option value="">any</option>
            <option value="buy">buy</option>
            <option value="investigate">investigate</option>
            <option value="watch">watch</option>
            <option value="reject">reject</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span style={{ color: "var(--text-muted)" }}>Tier</span>
          <select className="rounded border px-2 py-1" value={filters.tier ?? ""} onChange={set("tier")}>
            <option value="">any</option>
            <option value="under_20k">under $20k</option>
            <option value="20k_50k">$20k–50k</option>
            <option value="50k_100k">$50k–100k</option>
            <option value="over_100k">over $100k</option>
          </select>
        </label>
        {[
          ["min_score", "Min score"],
          ["min_mena", "Min MENA"],
          ["min_fit", "Min fit"],
          ["min_confidence", "Min conf"],
          ["min_mrr_usd", "Min MRR $"],
          ["max_price_usd", "Max price $"],
          ["max_multiple", "Max multiple"],
          ["min_margin", "Min margin %"],
          ["min_subscriptions", "Min subs"],
        ].map(([key, label]) => (
          <label key={key} className="flex flex-col gap-1">
            <span style={{ color: "var(--text-muted)" }}>{label}</span>
            <input
              className="w-24 rounded border px-2 py-1"
              type="number"
              value={filters[key] ?? ""}
              onChange={set(key)}
            />
          </label>
        ))}
        <label className="flex items-center gap-1 pb-1">
          <input
            type="checkbox"
            checked={filters.exclude_critical === "true"}
            onChange={(e) =>
              setFilters((f) => ({ ...f, exclude_critical: e.target.checked ? "true" : "" }))
            }
          />
          <span>hide critical flags</span>
        </label>
        <div className="ml-auto flex gap-2">
          <select
            className="rounded border px-2 py-1"
            value=""
            onChange={(e) => {
              const v = views.find((x) => x.name === e.target.value);
              if (v) setFilters(v.filters);
            }}
          >
            <option value="">saved views…</option>
            {views.map((v) => (
              <option key={v.name}>{v.name}</option>
            ))}
          </select>
          <button className="rounded border px-3 py-1 hover:bg-gray-50" onClick={saveView}>
            Save view
          </button>
          <button
            className="rounded border px-3 py-1 hover:bg-gray-50"
            onClick={() => data && downloadCsv("ranked_startups.csv", toCsv(data, CSV_COLUMNS))}
          >
            Export CSV
          </button>
        </div>
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id} className="border-b" style={{ borderColor: "var(--gridline)" }}>
                {hg.headers.map((h) => (
                  <th
                    key={h.id}
                    className="cursor-pointer select-none px-3 py-2 text-left font-medium"
                    style={{ color: "var(--text-secondary)" }}
                    onClick={h.column.getToggleSortingHandler()}
                  >
                    {flexRender(h.column.columnDef.header, h.getContext())}
                    {{ asc: " ↑", desc: " ↓" }[h.column.getIsSorted() as string] ?? ""}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => (
              <tr
                key={row.id}
                className="border-b hover:bg-gray-50"
                style={{ borderColor: "var(--gridline)" }}
              >
                {row.getVisibleCells().map((cell) => (
                  <td key={cell.id} className="px-3 py-2">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.length === 0 && (
          <p className="p-4 text-sm" style={{ color: "var(--text-muted)" }}>
            No startups match the filters. Run <code>trustmrr sync</code> +{" "}
            <code>trustmrr screen</code> first.
          </p>
        )}
      </div>
    </div>
  );
}
