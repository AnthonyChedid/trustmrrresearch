import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api";
import { Loading, Section } from "../components/ui";

export default function Settings() {
  const qc = useQueryClient();
  const { data, error, isLoading } = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [message, setMessage] = useState<string>("");

  useEffect(() => {
    if (data) setWeights(data.scoring.weights);
  }, [data]);

  const save = useMutation({
    mutationFn: () => api.saveSettings({ weights }),
    onSuccess: () => {
      setMessage("Saved. Re-run `trustmrr screen` to apply the new weights.");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (e: Error) => setMessage(`Rejected: ${e.message}`),
  });
  const reset = useMutation({
    mutationFn: api.clearOverrides,
    onSuccess: () => {
      setMessage("Overrides cleared — back to config/scoring.yaml defaults.");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  if (isLoading || !data) return <Loading error={error as Error | null} />;
  const total = Object.values(weights).reduce((a, b) => a + (Number(b) || 0), 0);

  return (
    <div className="space-y-6">
      <Section title="Scoring weights (must sum to 100)">
        <div className="grid gap-3 md:grid-cols-3">
          {Object.entries(weights).map(([key, value]) => (
            <label key={key} className="flex items-center justify-between gap-2 text-sm">
              <span>{key.replaceAll("_", " ")}</span>
              <input
                type="number"
                step="0.5"
                className="w-20 rounded border px-2 py-1 text-right"
                value={value}
                onChange={(e) =>
                  setWeights((w) => ({ ...w, [key]: Number(e.target.value) }))
                }
              />
            </label>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-3 text-sm">
          <span
            className="tabular font-semibold"
            style={{ color: Math.abs(total - 100) < 0.01 ? "var(--delta-good)" : "var(--status-critical)" }}
          >
            Total: {total.toFixed(1)}
          </span>
          <button
            className="rounded border px-3 py-1 hover:bg-gray-50"
            onClick={() => save.mutate()}
            disabled={Math.abs(total - 100) > 0.01}
          >
            Save overrides
          </button>
          <button className="rounded border px-3 py-1 hover:bg-gray-50" onClick={() => reset.mutate()}>
            Reset to file defaults
          </button>
          {message && <span style={{ color: "var(--text-secondary)" }}>{message}</span>}
        </div>
      </Section>

      <Section title="Budget tiers">
        <ul className="space-y-1 text-sm">
          {data.scoring.budget_tiers.map((t) => (
            <li key={t.key} className="flex justify-between">
              <span>{t.label}</span>
              <span className="tabular" style={{ color: "var(--text-secondary)" }}>
                ${t.min.toLocaleString()} – {t.max != null ? `$${t.max.toLocaleString()}` : "∞"}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs" style={{ color: "var(--text-muted)" }}>
          Edit tiers in config/scoring.yaml (or via the API overrides endpoint).
        </p>
      </Section>

      <Section title="Recommendation thresholds">
        <ul className="space-y-1 text-sm">
          {Object.entries(data.scoring.recommendation).map(([k, v]) => (
            <li key={k} className="flex justify-between">
              <span>{k.replaceAll("_", " ")}</span>
              <span className="tabular">{v}</span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="LLM & research configuration (secrets never displayed)">
        <ul className="space-y-1 text-sm">
          <li className="flex justify-between">
            <span>LLM model</span>
            <span>{data.llm.model}</span>
          </li>
          <li className="flex justify-between">
            <span>Max companies / run</span>
            <span className="tabular">{data.llm.max_companies_per_run}</span>
          </li>
          <li className="flex justify-between">
            <span>Max tokens / company</span>
            <span className="tabular">{data.llm.max_tokens_per_company.toLocaleString()}</span>
          </li>
          <li className="flex justify-between">
            <span>Max total cost / run</span>
            <span className="tabular">${data.llm.max_total_cost_usd}</span>
          </li>
          {(
            [
              ["TrustMRR API key", data.trustmrr_key_configured],
              ["OpenAI API key", data.llm.openai_key_configured],
              ["Anthropic API key", data.llm.anthropic_key_configured],
              ["Tavily API key", data.search.tavily_key_configured],
              ["SerpAPI key", data.search.serpapi_key_configured],
            ] as [string, boolean][]
          ).map(([label, configured]) => (
            <li key={label} className="flex justify-between">
              <span>{label}</span>
              <span style={{ color: configured ? "var(--delta-good)" : "var(--text-muted)" }}>
                {configured ? "configured ✓" : "not set (edit .env)"}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs" style={{ color: "var(--text-muted)" }}>
          Keys are read from environment variables only and are never shown or stored here.
        </p>
      </Section>
    </div>
  );
}
