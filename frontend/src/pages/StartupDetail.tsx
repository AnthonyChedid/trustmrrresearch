import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, fmtUsd } from "../api";
import {
  Loading,
  RecommendationBadge,
  Section,
  SeverityBadge,
  StatTile,
} from "../components/ui";

const AXIS = { fill: "var(--text-muted)", fontSize: 11 };

export default function StartupDetailPage() {
  const { slug = "" } = useParams();
  const { data, error, isLoading } = useQuery({
    queryKey: ["detail", slug],
    queryFn: () => api.detail(slug),
  });
  if (isLoading || !data) return <Loading error={error as Error | null} />;

  const s = data.startup;
  const score = data.score;
  const history = data.snapshots.map((snap) => ({
    at: new Date(snap.captured_at).toLocaleDateString(),
    mrr: snap.mrr_usd,
    price: snap.asking_price_usd,
  }));
  const metrics = Object.entries(data.calculated_metrics);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-4">
        <h1 className="text-2xl font-bold">{s.name}</h1>
        {score && <RecommendationBadge value={score.recommendation} />}
        <span className="text-sm" style={{ color: "var(--text-secondary)" }}>
          {s.category ?? "category unknown"} · {s.country ?? "country unknown"} ·{" "}
          {String(s.payment_provider ?? "provider unknown")}
        </span>
        {s.website && (
          <a
            className="text-sm hover:underline"
            style={{ color: "var(--series-1)" }}
            href={s.website}
            target="_blank"
            rel="noreferrer"
          >
            website ↗
          </a>
        )}
        {s.listing_url && (
          <a
            className="text-sm hover:underline"
            style={{ color: "var(--series-1)" }}
            href={s.listing_url}
            target="_blank"
            rel="noreferrer"
          >
            TrustMRR listing ↗
          </a>
        )}
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <StatTile label="Asking price" value={fmtUsd(s.asking_price_usd)} />
        <StatTile
          label="Overall score"
          value={score ? score.overall_score?.toFixed(0) : "—"}
          hint={score ? `rank #${score.overall_rank}` : undefined}
        />
        <StatTile
          label="Confidence"
          value={score ? `${score.confidence_score?.toFixed(0)}` : "—"}
          hint={score?.confidence_level ?? undefined}
        />
        <StatTile label="MENA" value={score?.mena_score?.toFixed(0) ?? "—"} />
        <StatTile label="Operator fit" value={score?.operator_fit_score?.toFixed(0) ?? "—"} />
      </div>

      {s.description && (
        <Section title="Listing description (seller claim — untrusted)">
          <p className="text-sm">{s.description}</p>
          {s.founder_message && (
            <p className="mt-2 text-sm italic" style={{ color: "var(--text-secondary)" }}>
              Founder: “{s.founder_message}”
            </p>
          )}
        </Section>
      )}

      {history.length > 1 && (
        <Section title="History (MRR & asking price)">
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={history} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="var(--gridline)" vertical={false} />
              <XAxis dataKey="at" tick={AXIS} stroke="var(--baseline)" />
              <YAxis tick={AXIS} stroke="var(--baseline)" />
              <Tooltip />
              <Line type="monotone" dataKey="mrr" name="MRR $" stroke="var(--series-1)" strokeWidth={2} dot={{ r: 3 }} />
              <Line type="monotone" dataKey="price" name="Asking $" stroke="var(--series-3)" strokeWidth={2} dot={{ r: 3 }} />
            </LineChart>
          </ResponsiveContainer>
          <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
            <span style={{ color: "var(--series-1)" }}>●</span> MRR{"  "}
            <span style={{ color: "var(--series-3)" }}>●</span> Asking price
          </p>
        </Section>
      )}

      {score && (
        <Section title="Why this score (full audit trail)">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left" style={{ borderColor: "var(--gridline)" }}>
                <th className="py-1 pr-2 font-medium">Dimension</th>
                <th className="py-1 pr-2 font-medium">Weight</th>
                <th className="py-1 pr-2 font-medium">Raw</th>
                <th className="py-1 pr-2 font-medium">Formula & notes</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(score.dimension_scores).map(([key, dim]) => (
                <tr key={key} className="border-b align-top" style={{ borderColor: "var(--gridline)" }}>
                  <td className="py-2 pr-2 font-medium">{key.replaceAll("_", " ")}</td>
                  <td className="tabular py-2 pr-2">{dim.weight}%</td>
                  <td className="tabular py-2 pr-2">
                    {dim.raw_score != null ? dim.raw_score.toFixed(0) : "missing"}
                  </td>
                  <td className="py-2 pr-2 text-xs" style={{ color: "var(--text-secondary)" }}>
                    <div>{dim.formula}</div>
                    {dim.notes.length > 0 && (
                      <ul className="mt-1 list-inside list-disc">
                        {dim.notes.map((n, i) => (
                          <li key={i}>{n}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 space-y-1 text-sm">
            <p>
              <strong>Verdict reasons:</strong> {score.recommendation_reasons.join("; ")}
            </p>
            <p>
              <strong>What would change it:</strong> {score.change_conditions.join(" ")}
            </p>
          </div>
        </Section>
      )}

      {data.red_flags.length > 0 && (
        <Section title="Red flags">
          <ul className="space-y-2 text-sm">
            {data.red_flags.map((f) => (
              <li key={f.rule_id} className="flex items-start gap-2">
                <SeverityBadge value={f.severity} />
                <span>
                  <code className="text-xs" style={{ color: "var(--text-muted)" }}>
                    {f.rule_id}
                  </code>{" "}
                  {f.message}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Calculated metrics (with formulas)">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <tbody>
              {metrics.map(([key, m]) => (
                <tr key={key} className="border-b" style={{ borderColor: "var(--gridline)" }}>
                  <td className="py-1.5 pr-3 font-medium">{key.replaceAll("_", " ")}</td>
                  <td className="tabular py-1.5 pr-3">
                    {m.available && m.value != null ? m.value : "unavailable"}
                  </td>
                  <td className="py-1.5 text-xs" style={{ color: "var(--text-secondary)" }}>
                    {m.formula}
                    {m.note ? ` — ${m.note}` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {data.sources.length > 0 && (
        <Section title="Research sources">
          <ul className="space-y-1 text-sm">
            {data.sources.map((src) => (
              <li key={src.id}>
                <a
                  href={src.url}
                  target="_blank"
                  rel="noreferrer"
                  className="hover:underline"
                  style={{ color: "var(--series-1)" }}
                >
                  {src.page_title ?? src.url}
                </a>{" "}
                <span className="text-xs" style={{ color: "var(--text-muted)" }}>
                  {src.domain} · {src.is_first_party ? "first-party" : "independent"} ·
                  reliability {src.reliability} · {src.status}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {data.timeline.length > 0 && (
        <Section title="Change timeline">
          <ul className="space-y-1 text-sm">
            {data.timeline.map((e, i) => (
              <li key={i}>
                <span style={{ color: "var(--text-muted)" }}>
                  {new Date(e.at).toLocaleDateString()}
                </span>{" "}
                {e.label}: {String(e.old ?? "—")} → <strong>{String(e.new ?? "—")}</strong>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {data.memo && (
        <Section
          title={`Investment memo v${data.memo.version} — ${data.memo.final_verdict.toUpperCase()}`}
        >
          <div className="space-y-4">
            {data.memo.sections.map((section) => (
              <details key={section.title} className="rounded border p-2" style={{ borderColor: "var(--gridline)" }} open={section.title === "Executive recommendation"}>
                <summary className="cursor-pointer text-sm font-semibold">
                  {section.title}{" "}
                  <span className="text-xs font-normal" style={{ color: "var(--text-muted)" }}>
                    ({section.generated_by})
                  </span>
                </summary>
                <pre className="mt-2 whitespace-pre-wrap font-sans text-sm">
                  {section.content}
                </pre>
              </details>
            ))}
          </div>
        </Section>
      )}
      {!data.memo && (
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          No memo yet — run <code>trustmrr memo {slug}</code>.
        </p>
      )}
    </div>
  );
}
