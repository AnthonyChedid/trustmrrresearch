import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Loading, Section, StatTile } from "../components/ui";

const STATUS_COLOR: Record<string, string> = {
  completed: "var(--status-good)",
  running: "var(--series-1)",
  pending: "var(--text-muted)",
  failed: "var(--status-critical)",
  skipped: "var(--text-muted)",
};

export default function ResearchQueue() {
  const { data, error, isLoading } = useQuery({
    queryKey: ["research"],
    queryFn: api.researchQueue,
  });
  if (isLoading || !data) return <Loading error={error as Error | null} />;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
        <StatTile label="Research tasks" value={data.tasks.length} />
        <StatTile label="LLM cost (total)" value={`$${data.llm_total_cost_usd.toFixed(2)}`} />
        <StatTile label="LLM tokens (total)" value={data.llm_total_tokens.toLocaleString()} />
      </div>
      <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
        {data.note}
      </p>
      <Section title="Queue">
        {data.tasks.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            Empty. Run <code>trustmrr research</code> after screening.
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left" style={{ borderColor: "var(--gridline)" }}>
                {["Company", "Status", "Sources", "Missing evidence", "Manual follow-ups"].map(
                  (h) => (
                    <th key={h} className="py-2 pr-3 font-medium" style={{ color: "var(--text-secondary)" }}>
                      {h}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {data.tasks.map((t) => (
                <tr key={t.id} className="border-b align-top" style={{ borderColor: "var(--gridline)" }}>
                  <td className="py-2 pr-3">
                    {t.slug ? (
                      <Link to={`/startups/${t.slug}`} className="hover:underline" style={{ color: "var(--series-1)" }}>
                        {t.name}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="py-2 pr-3 font-medium" style={{ color: STATUS_COLOR[t.status] }}>
                    {t.status}
                    {t.error && (
                      <div className="text-xs font-normal" style={{ color: "var(--status-critical)" }}>
                        {t.error}
                      </div>
                    )}
                  </td>
                  <td className="tabular py-2 pr-3">{t.sources_fetched}</td>
                  <td className="py-2 pr-3 text-xs" style={{ color: "var(--text-secondary)" }}>
                    {t.missing_evidence.join("; ") || "—"}
                  </td>
                  <td className="py-2 pr-3 text-xs" style={{ color: "var(--text-secondary)" }}>
                    {t.manual_followups.join("; ") || "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
