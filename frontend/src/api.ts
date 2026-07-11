/** API client + response types (mirrors backend/app/api/routes.py). */

export interface StartupRow {
  slug: string;
  name: string;
  category: string | null;
  country: string | null;
  website: string | null;
  sale_status: string;
  asking_price_usd: number | null;
  payment_provider: string | null;
  mrr_usd: number | null;
  revenue_30d_usd: number | null;
  profit_margin: number | null;
  active_subscriptions: number | null;
  growth_mrr_30d: number | null;
  revenue_multiple: number | null;
  business_age_months: number | null;
  critical_flags: number;
  high_flags: number;
  overall_score: number | null;
  confidence_score: number | null;
  confidence_level: string | null;
  mena_score: number | null;
  operator_fit_score: number | null;
  recommendation: string | null;
  budget_tier: string | null;
  tier_rank: number | null;
  overall_rank: number | null;
}

export interface Overview {
  startups_synced: number;
  startups_for_sale: number;
  scored: number;
  total_asking_usd: number;
  median_revenue_multiple: number | null;
  score_histogram: number[];
  tier_distribution: Record<string, number>;
  recommendation_distribution: Record<string, number>;
  last_sync: { at: string; mode: string; status: string; startups_seen: number } | null;
  last_screen: { at: string; model_version: string; startups_scored: number } | null;
  research: Record<string, number>;
}

export interface DimensionScore {
  weight: number;
  raw_score: number | null;
  weighted_score: number | null;
  formula: string;
  inputs: Record<string, unknown>;
  notes: string[];
  available: boolean;
}

export interface MemoSection {
  title: string;
  content: string;
  generated_by: string;
}

export interface StartupDetail {
  startup: Record<string, unknown> & {
    slug: string;
    name: string;
    description: string | null;
    website: string | null;
    listing_url: string | null;
    founder_message: string | null;
    asking_price_usd: number | null;
    category: string | null;
    country: string | null;
    payment_provider: string | null;
    tech_stack: { slug: string; category?: string }[];
    marketing_channels: { slug: string; category?: string }[];
  };
  snapshots: {
    id: number;
    captured_at: string;
    mrr_usd: number | null;
    revenue_last_30d_usd: number | null;
    asking_price_usd: number | null;
    active_subscriptions: number | null;
    validation_warnings: { code: string; message: string }[];
  }[];
  calculated_metrics: Record<
    string,
    { value: number | null; formula: string; available: boolean; note: string | null }
  >;
  score:
    | (StartupRow & {
        dimension_scores: Record<string, DimensionScore>;
        penalties: Record<string, unknown>;
        confidence_components: Record<
          string,
          { score: number; weight: number; detail: string }
        >;
        recommendation_reasons: string[];
        change_conditions: string[];
      })
    | null;
  red_flags: {
    rule_id: string;
    category: string;
    severity: string;
    message: string;
  }[];
  sources: {
    id: number;
    url: string;
    domain: string;
    page_title: string | null;
    reliability: string;
    is_first_party: boolean;
    status: string;
  }[];
  timeline: { field: string; label: string; old: unknown; new: unknown; at: string }[];
  memo: {
    version: number;
    generated_at: string;
    final_verdict: string;
    sections: MemoSection[];
    recommended_valuation: Record<string, unknown>;
    deal_structure: Record<string, unknown>;
  } | null;
}

export interface ResearchQueue {
  tasks: {
    id: number;
    slug: string | null;
    name: string | null;
    status: string;
    created_at: string;
    completed_at: string | null;
    sources_fetched: number;
    missing_evidence: string[];
    manual_followups: string[];
    error: string | null;
  }[];
  llm_total_cost_usd: number;
  llm_total_tokens: number;
  note: string;
}

export interface AppSettings {
  scoring: {
    model_version: string;
    weights: Record<string, number>;
    budget_tiers: { key: string; label: string; min: number; max: number | null }[];
    recommendation: Record<string, number>;
    research: Record<string, number>;
  };
  overrides: Record<string, unknown>;
  llm: {
    model: string;
    max_companies_per_run: number;
    max_tokens_per_company: number;
    max_total_cost_usd: number;
    openai_key_configured: boolean;
    anthropic_key_configured: boolean;
  };
  search: { tavily_key_configured: boolean; serpapi_key_configured: boolean };
  trustmrr_key_configured: boolean;
}

export type RankingEntry = {
  slug: string;
  name: string;
  overall_score: number;
  confidence_score: number;
  mena_score: number | null;
  operator_fit_score: number | null;
  recommendation: string;
  budget_tier: string | null;
  sort_value: number;
};

async function get<T>(path: string): Promise<T> {
  const resp = await fetch(path);
  if (!resp.ok) throw new Error(`${resp.status} ${resp.statusText}: ${path}`);
  return resp.json() as Promise<T>;
}

export const api = {
  overview: () => get<Overview>("/api/overview"),
  startups: (params?: URLSearchParams) =>
    get<StartupRow[]>(`/api/startups${params ? `?${params}` : ""}`),
  detail: (slug: string) => get<StartupDetail>(`/api/startups/${slug}`),
  rankings: () => get<Record<string, RankingEntry[]>>("/api/rankings"),
  compare: (slugs: string[]) =>
    get<StartupDetail[]>(`/api/compare?slugs=${slugs.join(",")}`),
  researchQueue: () => get<ResearchQueue>("/api/research/queue"),
  settings: () => get<AppSettings>("/api/settings"),
  saveSettings: async (body: unknown) => {
    const resp = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!resp.ok) {
      const detail = await resp.json().catch(() => ({}));
      throw new Error(detail.detail ?? resp.statusText);
    }
    return resp.json();
  },
  clearOverrides: async () => {
    const resp = await fetch("/api/settings/overrides", { method: "DELETE" });
    if (!resp.ok) throw new Error(resp.statusText);
    return resp.json();
  },
};

export const fmtUsd = (v: number | null | undefined) =>
  v == null ? "—" : `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
export const fmtNum = (v: number | null | undefined, digits = 0) =>
  v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits });
export const fmtPct = (v: number | null | undefined) =>
  v == null ? "—" : `${(v * 100).toFixed(1)}%`;
