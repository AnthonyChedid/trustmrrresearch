"""Investment-memo generation (spec §21 structure, §13 LLM rules).

Numeric/factual sections are rendered deterministically from the database. The
LLM (when configured) drafts only the judgment sections from a citated evidence
pack whose external text sits behind the untrusted-content boundary. With no
LLM key, judgment sections fall back to clearly-labelled rule-based summaries —
the memo is still produced and nothing is fabricated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.deal_structure import recommend_deal_structure, render_structure_text
from app.analysis.diligence import build_checklist
from app.analysis.valuation import build_scenarios
from app.config import Settings, get_settings
from app.db.models import (
    FinancialSnapshot,
    InvestmentMemo,
    LlmRun,
    RedFlag,
    ResearchSource,
    Score,
    Startup,
)
from app.enums import FieldStatus, Recommendation, SourceStatus
from app.llm.prompts import (
    ANALYST_SYSTEM_PROMPT,
    PROMPT_VERSION,
    memo_judgment_prompt,
    wrap_untrusted,
)
from app.llm.provider import BudgetGuard, LLMProvider
from app.logging_setup import get_logger
from app.scoring_config import ScoringConfig

log = get_logger(__name__)

LLM_SECTIONS = [
    "Business overview",
    "Revenue quality",
    "Customer quality",
    "Growth quality",
    "Product and technology",
    "Distribution",
    "Competition",
    "MENA expansion thesis",
]


@dataclass
class MemoInputs:
    startup: Startup
    snapshot: FinancialSnapshot
    score: Score
    flags: list[RedFlag]
    sources: list[ResearchSource]


def _fmt_usd(cents: int | None) -> str:
    return f"${cents / 100:,.0f}" if cents is not None else "unknown"


class MemoService:
    def __init__(
        self,
        session: Session,
        config: ScoringConfig,
        provider: LLMProvider | None = None,
        budget: BudgetGuard | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._session = session
        self._config = config
        self._provider = provider
        self._budget = budget or BudgetGuard(settings or get_settings())
        self._settings = settings or get_settings()

    # ------------------------------------------------------------------ inputs

    def _load_inputs(self, slug: str) -> MemoInputs:
        startup = self._session.scalar(select(Startup).where(Startup.slug == slug))
        if startup is None:
            raise ValueError(f"No startup with slug {slug!r}. Run `trustmrr sync` first.")
        score = self._session.scalar(
            select(Score)
            .where(Score.startup_id == startup.id)
            .order_by(Score.scoring_run_id.desc())
            .limit(1)
        )
        if score is None:
            raise ValueError(f"{slug} has no score. Run `trustmrr screen` first.")
        snapshot = self._session.get(FinancialSnapshot, score.snapshot_id)
        if snapshot is None:
            snapshot = sorted(startup.snapshots, key=lambda s: s.captured_at)[-1]
        flags = list(
            self._session.scalars(
                select(RedFlag).where(
                    RedFlag.startup_id == startup.id,
                    RedFlag.scoring_run_id == score.scoring_run_id,
                )
            )
        )
        sources = list(
            self._session.scalars(
                select(ResearchSource)
                .where(
                    ResearchSource.startup_id == startup.id,
                    ResearchSource.status == SourceStatus.FETCHED,
                )
                .order_by(ResearchSource.id)
            )
        )
        return MemoInputs(startup, snapshot, score, flags, sources)

    # ------------------------------------------------------------ evidence pack

    def _evidence_pack(self, mi: MemoInputs) -> str:
        s, snap = mi.startup, mi.snapshot
        lines: list[str] = []
        lines.append(
            "[TrustMRR] Platform-verified revenue metrics "
            "(revenue verified via payment provider; other fields seller-entered): "
            f"name={s.name!r}, category={s.category}, country={s.country}, "
            f"MRR={_fmt_usd(snap.mrr_cents)}, revenue_30d={_fmt_usd(snap.revenue_last_30d_cents)}, "
            f"revenue_total={_fmt_usd(snap.revenue_total_cents)}, "
            f"asking_price={_fmt_usd(snap.asking_price_cents)}, "
            f"active_subscriptions={snap.active_subscriptions}, customers={snap.customers}, "
            f"profit_margin_seller_reported={snap.profit_margin_last_30d}, "
            f"growth_30d={snap.growth_30d}, payment_provider={s.payment_provider}, "
            f"founded={s.founded_date}, visitors_30d={snap.visitors_last_30d}"
        )
        metrics = (snap.calculated_metrics or {}).get("metrics", {})
        calc_bits = [
            f"{k}={v['value']}"
            for k, v in metrics.items()
            if isinstance(v, dict) and v.get("available") and v.get("value") is not None
        ]
        lines.append(f"[calc] Calculated metrics (deterministic): {'; '.join(calc_bits)}")
        for flag in mi.flags:
            lines.append(f"[flag:{flag.rule_id}] ({flag.severity}) {flag.message}")
        if s.description:
            lines.append(wrap_untrusted("listing description (seller claim)", s.description))
        if s.founder_message:
            lines.append(wrap_untrusted("founder message (seller claim)", s.founder_message))
        for i, source in enumerate(mi.sources, start=1):
            party = "first-party (seller-controlled)" if source.is_first_party else "independent"
            header = (
                f"[S{i}] {party} source, reliability={source.reliability}: "
                f"{source.page_title or source.url} ({source.domain})"
            )
            lines.append(header)
            if source.excerpt:
                lines.append(wrap_untrusted(f"S{i} excerpt", source.excerpt[:1500]))
        if not mi.sources:
            lines.append(
                "[note] No external research sources collected — external evidence "
                "is UNAVAILABLE; treat anything beyond TrustMRR data as unknown."
            )
        return "\n\n".join(lines)

    # ------------------------------------------------------- deterministic parts

    def _facts_section(self, mi: MemoInputs) -> str:
        snap = mi.snapshot
        status = snap.field_status or {}

        def line(label: str, value: str, fld: str) -> str:
            st = status.get(fld, FieldStatus.MISSING)
            suffix = {
                FieldStatus.VALUE: "platform-verified",
                FieldStatus.UNVERIFIED: "seller-reported, unverified",
                FieldStatus.MISSING: "missing",
                FieldStatus.INVALID: "reported but implausible — treated as missing",
                FieldStatus.NOT_APPLICABLE: "not provided by the data source",
            }[FieldStatus(st)]
            # Only revenue counts are platform-verified; the asking price is a
            # real listing fact but the amount is seller-chosen (spec §34).
            if fld == "asking_price_cents" and st == FieldStatus.VALUE:
                suffix = "listed price, seller-set"
            return f"- {label}: {value} ({suffix})"

        return "\n".join(
            [
                line("MRR", _fmt_usd(snap.mrr_cents), "mrr_cents"),
                line("Revenue (last 30d)", _fmt_usd(snap.revenue_last_30d_cents),
                     "revenue_last_30d_cents"),
                line("Total lifetime revenue", _fmt_usd(snap.revenue_total_cents),
                     "revenue_total_cents"),
                line("Asking price", _fmt_usd(snap.asking_price_cents), "asking_price_cents"),
                line(
                    "Profit margin (30d)",
                    f"{snap.profit_margin_last_30d:.0f}%"
                    if snap.profit_margin_last_30d is not None
                    else "unknown",
                    "profit_margin_last_30d",
                ),
                line("Active subscriptions", str(snap.active_subscriptions or "unknown"),
                     "active_subscriptions"),
                line("Customers", str(snap.customers or "unknown"), "customers"),
                f"- Sale status: {mi.startup.sale_status}",
                f"- Payment provider: {mi.startup.payment_provider or 'unknown'}",
            ]
        )

    def _metrics_section(self, mi: MemoInputs) -> str:
        metrics = (mi.snapshot.calculated_metrics or {}).get("metrics", {})
        rows = ["| Metric | Value | Formula |", "|---|---|---|"]
        for key, m in metrics.items():
            if not isinstance(m, dict):
                continue
            value = m.get("value") if m.get("available") else "unavailable"
            note = f" — {m['note']}" if m.get("note") else ""
            rows.append(f"| {key} | {value} | {m.get('formula', '')}{note} |")
        return "\n".join(rows)

    def _rule_based_section(self, title: str, mi: MemoInputs) -> str:
        """Deterministic fallback text when no LLM is configured — labelled as such."""
        score_dims = mi.score.dimension_scores
        related = {
            "Business overview": None,
            "Revenue quality": "revenue_quality",
            "Customer quality": "customer_diversification",
            "Growth quality": "growth_quality",
            "Product and technology": "technical_provider_risk",
            "Distribution": "operational_simplicity",
            "Competition": None,
            "MENA expansion thesis": "mena_suitability",
        }.get(title)
        body = ""
        if related and related in score_dims:
            dim = score_dims[related]
            notes = "; ".join(dim.get("notes", [])) or "no rule notes"
            body = (
                f"Deterministic screen scored `{related}` at "
                f"{dim.get('raw_score')}/100. Rule notes: {notes}."
            )
        elif title == "Business overview":
            body = (
                f"{mi.startup.name} ({mi.startup.category or 'category unknown'}, "
                f"{mi.startup.country or 'country unknown'}). Description and founder "
                "message are seller claims preserved in the evidence pack."
            )
        else:
            body = "No structured evidence available for this section."
        return (
            f"{body}\n\n*Generated rule-based without an LLM "
            "(set ANTHROPIC_API_KEY for narrative analysis). Confidence: unknown.*"
        )

    # ------------------------------------------------------------------- LLM part

    def _llm_sections(self, mi: MemoInputs, evidence: str) -> tuple[dict[str, str], LlmRun | None]:
        if self._provider is None:
            return {}, None
        self._budget.check_company(mi.startup.slug)
        prompt = memo_judgment_prompt(evidence, LLM_SECTIONS)
        max_tokens = min(self._settings.llm_max_tokens_per_company, 8000)
        result = self._provider.complete(ANALYST_SYSTEM_PROMPT, prompt, max_tokens)
        self._budget.record(mi.startup.slug, result)
        run = LlmRun(
            startup_id=mi.startup.id,
            purpose="memo_judgment_sections",
            model=result.model,
            prompt_version=PROMPT_VERSION,
            input_source_ids=[src.id for src in mi.sources],
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_usd=result.cost_usd,
            output_text=result.text,
        )
        self._session.add(run)
        self._session.flush()
        if result.refused or not result.text.strip():
            return {}, run

        sections: dict[str, str] = {}
        pattern = re.compile(r"^#{1,4}\s*(.+?)\s*$", re.MULTILINE)
        matches = list(pattern.finditer(result.text))
        for i, match in enumerate(matches):
            title = match.group(1).strip()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(result.text)
            body = result.text[match.end():end].strip()
            for wanted in LLM_SECTIONS:
                if wanted.lower() in title.lower():
                    sections[wanted] = body
        if not sections:
            sections["Business overview"] = result.text.strip()
        return sections, run

    # ---------------------------------------------------------------- generation

    def generate(self, slug: str) -> InvestmentMemo:
        mi = self._load_inputs(slug)
        snap, score = mi.snapshot, mi.score
        evidence = self._evidence_pack(mi)
        llm_sections, llm_run = self._llm_sections(mi, evidence)

        mrr_usd = (snap.mrr_cents or 0) / 100
        price_usd = snap.asking_price_cents / 100 if snap.asking_price_cents else None
        valuation = (
            build_scenarios(
                mrr_usd, price_usd, self._config.valuation, snap.profit_margin_last_30d
            )
            if price_usd and mrr_usd > 0
            else {"available": False, "reason": "needs both an asking price and MRR"}
        )
        flag_ids = [f.rule_id for f in mi.flags]
        structure = recommend_deal_structure(
            price_usd, mrr_usd or None, flag_ids, mi.startup.payment_provider
        )
        missing = [
            fld
            for fld, st in (snap.field_status or {}).items()
            if st in (FieldStatus.MISSING, FieldStatus.INVALID)
        ]
        checklist = build_checklist(flag_ids, missing)

        def sec(title: str, content: str, generated_by: str) -> dict[str, str]:
            return {"title": title, "content": content, "generated_by": generated_by}

        def judgment(title: str) -> dict[str, str]:
            if title in llm_sections:
                return sec(title, llm_sections[title], "llm")
            return sec(title, self._rule_based_section(title, mi), "rule_based")

        risk_lines = [
            f"- **{f.severity.upper()}** [{f.rule_id}] {f.message}" for f in mi.flags
        ] or ["- No rule-based red flags fired. Absence of flags is not absence of risk."]

        mena_dim = score.dimension_scores.get("mena_suitability", {})
        fit_dim = score.dimension_scores.get("operator_fit", {})

        exec_summary = (
            f"**Recommendation: {score.recommendation.upper()}** — overall score "
            f"{score.overall_score:.0f}/100, research confidence {score.confidence_score:.0f}/100 "
            f"({score.confidence_level}).\n\nReasons: "
            + "; ".join(score.recommendation_reasons)
        )

        conditions = "\n".join(f"- {c}" for c in score.change_conditions) or "- none recorded"
        fair_valuation = (
            f"- Asking price: {_fmt_usd(snap.asking_price_cents)}\n"
            f"- Max rational price at the configured payback target: "
            f"${valuation.get('max_rational_price_usd', 0):,.0f} (base-case assumptions)\n"
            f"- Break-even monthly churn: {valuation.get('break_even_monthly_churn')}\n"
            f"- Break-even gross margin: {valuation.get('break_even_gross_margin')}\n\n"
            f"*{valuation.get('disclaimer', '')}*"
            if valuation.get("scenarios")
            else f"Valuation model unavailable: {valuation.get('reason')}"
        )
        scenario_map = cast(dict[str, Any], valuation.get("scenarios") or {})
        scenario_text = (
            "\n".join(
                f"- **{name}**: 36-month cumulative cash "
                f"${sc['cumulative_cash_36m']:,.0f}, payback month "
                f"{sc['payback_month'] or '>36'}, IRR {sc['irr_annual_pct'] or 'n/a'}%, "
                f"ending MRR ${sc['ending_mrr_usd']:,.0f} "
                f"(churn {sc['assumptions']['monthly_churn']:.1%}, margin "
                f"{sc['assumptions']['gross_margin']:.0%})"
                for name, sc in scenario_map.items()
            )
            + f"\n\n*{valuation.get('disclaimer', '')}*"
            if valuation.get("scenarios")
            else "Scenario modelling unavailable (needs asking price and MRR)."
        )

        sources_text = "\n".join(
            f"- [S{i}] {'first-party' if s.is_first_party else 'independent'} "
            f"({s.reliability}): {s.url}"
            for i, s in enumerate(mi.sources, start=1)
        ) or "- No external sources collected. Research queue: run `trustmrr research`."
        confidence_text = "\n".join(
            f"- {k}: {c['score']:.0f}/100 (weight {c['weight']:.0f}) — {c['detail']}"
            for k, c in score.confidence_components.items()
        )

        sections = [
            sec("Executive recommendation", exec_summary, "deterministic"),
            judgment("Business overview"),
            sec("Confirmed financial facts", self._facts_section(mi), "deterministic"),
            sec("Calculated financial metrics", self._metrics_section(mi), "deterministic"),
            judgment("Revenue quality"),
            judgment("Customer quality"),
            judgment("Growth quality"),
            sec(
                "Unit economics",
                self._rule_based_section("Revenue quality", mi)
                if "avg_revenue_per_subscription_usd" not in str(snap.calculated_metrics)
                else "\n".join(
                    f"- {k}: {v.get('value')}"
                    for k, v in (snap.calculated_metrics or {}).get("metrics", {}).items()
                    if k in (
                        "avg_revenue_per_subscription_usd",
                        "avg_revenue_per_customer_usd",
                        "revenue_per_visitor_usd",
                        "customer_concentration_proxy_pct",
                    ) and isinstance(v, dict) and v.get("available")
                ),
                "deterministic",
            ),
            judgment("Product and technology"),
            judgment("Distribution"),
            judgment("Competition"),
            sec(
                "Legal and transferability",
                "\n".join(
                    [
                        f"- Payment provider: {mi.startup.payment_provider or 'unknown'} — "
                        "transfer feasibility must be confirmed in writing",
                        f"- Country: {mi.startup.country or 'unknown'}",
                        *(
                            f"- {f.message}"
                            for f in mi.flags
                            if f.category == "legal_operational"
                        ),
                    ]
                ),
                "deterministic",
            ),
            sec(
                "Lebanon operational feasibility",
                "\n".join(f"- {n}" for n in mena_dim.get("notes", []))
                or "- no rule notes",
                "deterministic",
            ),
            judgment("MENA expansion thesis"),
            sec(
                "Buyer/operator fit",
                f"Fit score {score.operator_fit_score:.0f}/100.\n"
                + "\n".join(f"- {n}" for n in fit_dim.get("notes", [])),
                "deterministic",
            ),
            sec("Key risks", "\n".join(risk_lines), "deterministic"),
            sec("Bear, base, and bull cases", scenario_text, "deterministic"),
            sec("Fair valuation", fair_valuation, "deterministic"),
            sec("Recommended deal structure", render_structure_text(structure), "deterministic"),
            sec(
                "Required diligence",
                f"{checklist['total_items']} checklist items "
                f"({len(checklist['company_specific_items'])} company-specific). "
                "Company-specific items:\n"
                + "\n".join(f"- {i}" for i in checklist["company_specific_items"])
                or "-",
                "deterministic",
            ),
            sec("Conditions required before closing", conditions, "deterministic"),
            sec(
                "Final investment-committee verdict",
                f"**{score.recommendation.upper()}** — see executive recommendation. "
                "This verdict is produced by the deterministic engine; the LLM cannot "
                "change it.",
                "deterministic",
            ),
            sec(
                "Sources and confidence",
                f"{sources_text}\n\nConfidence components:\n{confidence_text}",
                "deterministic",
            ),
        ]

        version = (
            self._session.scalar(
                select(InvestmentMemo.version)
                .where(InvestmentMemo.startup_id == mi.startup.id)
                .order_by(InvestmentMemo.version.desc())
                .limit(1)
            )
            or 0
        ) + 1
        memo = InvestmentMemo(
            startup_id=mi.startup.id,
            version=version,
            input_snapshot_ids=[snap.id],
            llm_run_id=llm_run.id if llm_run else None,
            sections=sections,
            final_verdict=Recommendation(score.recommendation),
            recommended_valuation=valuation,
            deal_structure=structure,
            diligence_questions=[
                {"area": area, "question": q}
                for area, items in checklist["areas"].items()
                for q in items[:6]
            ],
        )
        self._session.add(memo)
        self._session.flush()
        log.info("memo_generated", slug=slug, version=version, llm="yes" if llm_run else "no")
        return memo
