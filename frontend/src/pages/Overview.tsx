import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, fmtNum, fmtUsd } from "../api";
import { Loading, Section, StatTile } from "../components/ui";

const AXIS = { fill: "var(--text-muted)", fontSize: 11 };

export default function Overview() {
  const { data, error, isLoading } = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  if (isLoading || !data) return <Loading error={error as Error | null} />;

  const histogram = data.score_histogram.map((count, i) => ({
    bucket: `${i * 10}–${i * 10 + 9}`,
    count,
  }));
  const tiers = Object.entries(data.tier_distribution).map(([tier, count]) => ({
    tier,
    count,
  }));
  const recos = Object.entries(data.recommendation_distribution);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatTile label="Startups synced" value={fmtNum(data.startups_synced)} />
        <StatTile label="Currently for sale" value={fmtNum(data.startups_for_sale)} />
        <StatTile
          label="Asking-price universe"
          value={fmtUsd(data.total_asking_usd)}
          hint="sum of listed asking prices"
        />
        <StatTile
          label="Median revenue multiple"
          value={data.median_revenue_multiple != null ? `${data.median_revenue_multiple}×` : "—"}
          hint="asking ÷ annualized revenue"
        />
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Section title="Overall score distribution">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={histogram} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid stroke="var(--gridline)" vertical={false} />
              <XAxis dataKey="bucket" tick={AXIS} stroke="var(--baseline)" />
              <YAxis allowDecimals={false} tick={AXIS} stroke="var(--baseline)" />
              <Tooltip cursor={{ fill: "var(--gridline)", opacity: 0.4 }} />
              <Bar dataKey="count" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={40} />
            </BarChart>
          </ResponsiveContainer>
        </Section>

        <Section title="Budget-tier distribution">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={tiers} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid stroke="var(--gridline)" vertical={false} />
              <XAxis dataKey="tier" tick={AXIS} stroke="var(--baseline)" />
              <YAxis allowDecimals={false} tick={AXIS} stroke="var(--baseline)" />
              <Tooltip cursor={{ fill: "var(--gridline)", opacity: 0.4 }} />
              <Bar dataKey="count" fill="var(--series-2)" radius={[4, 4, 0, 0]} maxBarSize={40} />
            </BarChart>
          </ResponsiveContainer>
        </Section>
      </div>

      <div className="grid gap-6 md:grid-cols-3">
        <Section title="Recommendations">
          <ul className="space-y-1 text-sm">
            {recos.map(([reco, count]) => (
              <li key={reco} className="flex justify-between">
                <span className="capitalize">{reco}</span>
                <span className="tabular font-medium">{count}</span>
              </li>
            ))}
          </ul>
        </Section>
        <Section title="Synchronization">
          {data.last_sync ? (
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between">
                <dt style={{ color: "var(--text-secondary)" }}>Last sync</dt>
                <dd>{new Date(data.last_sync.at).toLocaleString()}</dd>
              </div>
              <div className="flex justify-between">
                <dt style={{ color: "var(--text-secondary)" }}>Mode / status</dt>
                <dd>
                  {data.last_sync.mode} / {data.last_sync.status}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt style={{ color: "var(--text-secondary)" }}>Startups seen</dt>
                <dd className="tabular">{data.last_sync.startups_seen}</dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm" style={{ color: "var(--text-muted)" }}>
              No sync yet — run <code>trustmrr sync</code>.
            </p>
          )}
        </Section>
        <Section title="Research status">
          {Object.keys(data.research).length ? (
            <ul className="space-y-1 text-sm">
              {Object.entries(data.research).map(([status, count]) => (
                <li key={status} className="flex justify-between">
                  <span className="capitalize">{status}</span>
                  <span className="tabular font-medium">{count}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm" style={{ color: "var(--text-muted)" }}>
              No research tasks — run <code>trustmrr research</code>.
            </p>
          )}
        </Section>
      </div>
    </div>
  );
}
