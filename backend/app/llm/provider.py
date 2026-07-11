"""LLM provider abstraction (spec §13).

The LLM is used only for judgment/summarization work — never for numeric
calculations or rankings. ``OpenAIProvider`` is the primary live adapter and
``AnthropicProvider`` remains as a fallback; ``MockLLMProvider`` keeps tests and
key-less installations fully functional. Costs are computed from documented
per-MTok pricing and enforced by :class:`BudgetGuard` before each call.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.config import Settings, get_settings
from app.logging_setup import get_logger

log = get_logger(__name__)

# USD per 1M tokens (input, output). OpenAI rates: developers.openai.com/api/docs/pricing;
# Anthropic rates: platform.claude.com. Cached 2026-07. Output rates are rounded up when a
# source is ambiguous so the budget guard never under-counts.
MODEL_PRICING: dict[str, tuple[float, float]] = {
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-5.6-sol": (5.00, 30.00),
    "gpt-5.6-luna": (1.00, 6.00),
    # Anthropic
    "claude-fable-5": (10.00, 50.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}
_FALLBACK_PRICING = (10.00, 50.00)  # unknown model: assume the most expensive tier


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    input_rate, output_rate = MODEL_PRICING.get(model, _FALLBACK_PRICING)
    return round(
        input_tokens / 1_000_000 * input_rate + output_tokens / 1_000_000 * output_rate, 6
    )


@dataclass(frozen=True)
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model: str
    refused: bool = False


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, prompt: str, max_tokens: int) -> LLMResult: ...


class BudgetExceeded(RuntimeError):
    """Raised before a call that would exceed the configured LLM budget."""


class BudgetGuard:
    """Enforces LLM_MAX_COMPANIES_PER_RUN / _MAX_TOKENS_PER_COMPANY / _MAX_TOTAL_COST_USD."""

    def __init__(self, settings: Settings | None = None) -> None:
        s = settings or get_settings()
        self.max_companies = s.llm_max_companies_per_run
        self.max_tokens_per_company = s.llm_max_tokens_per_company
        self.max_total_cost_usd = s.llm_max_total_cost_usd
        self.companies_processed = 0
        self.total_cost_usd = 0.0
        self.tokens_by_company: dict[str, int] = {}

    def check_company(self, company_key: str) -> None:
        if (
            company_key not in self.tokens_by_company
            and self.companies_processed >= self.max_companies
        ):
            raise BudgetExceeded(
                f"LLM_MAX_COMPANIES_PER_RUN ({self.max_companies}) reached — stopping "
                "before analyzing another company. Raise the limit to continue."
            )
        if self.total_cost_usd >= self.max_total_cost_usd:
            raise BudgetExceeded(
                f"LLM_MAX_TOTAL_COST_USD (${self.max_total_cost_usd:.2f}) reached "
                f"(spent ${self.total_cost_usd:.2f}). Raise the limit to continue."
            )
        if self.tokens_by_company.get(company_key, 0) >= self.max_tokens_per_company:
            raise BudgetExceeded(
                f"LLM_MAX_TOKENS_PER_COMPANY ({self.max_tokens_per_company}) reached "
                f"for {company_key}."
            )

    def record(self, company_key: str, result: LLMResult) -> None:
        if company_key not in self.tokens_by_company:
            self.companies_processed += 1
            self.tokens_by_company[company_key] = 0
        self.tokens_by_company[company_key] += result.input_tokens + result.output_tokens
        self.total_cost_usd = round(self.total_cost_usd + result.cost_usd, 6)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str, timeout: float = 300.0) -> None:
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        self.model = model

    def complete(self, system: str, prompt: str, max_tokens: int) -> LLMResult:
        response = self._client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        if response.stop_reason == "refusal":
            return LLMResult(
                text="",
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                cost_usd=estimate_cost_usd(
                    self.model, response.usage.input_tokens, response.usage.output_tokens
                ),
                model=self.model,
                refused=True,
            )
        text = "".join(
            block.text for block in response.content if block.type == "text"
        )
        return LLMResult(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_usd=estimate_cost_usd(
                self.model, response.usage.input_tokens, response.usage.output_tokens
            ),
            model=self.model,
        )


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, model: str, timeout: float = 300.0) -> None:
        import openai

        self._client = openai.OpenAI(api_key=api_key, timeout=timeout)
        self.model = model

    def complete(self, system: str, prompt: str, max_tokens: int) -> LLMResult:
        response = self._client.chat.completions.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        )
        choice = response.choices[0]
        message = choice.message
        # Modern SDKs surface safety refusals as ``message.refusal``; older/content
        # filters surface as a ``content_filter`` finish reason.
        refused = bool(getattr(message, "refusal", None)) or (
            choice.finish_reason == "content_filter"
        )
        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0
        return LLMResult(
            text="" if refused else (message.content or ""),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=estimate_cost_usd(self.model, input_tokens, output_tokens),
            model=self.model,
            refused=refused,
        )


class MockLLMProvider:
    """Deterministic stand-in used in tests and key-less installs.

    Records every prompt so tests can assert on prompt structure (e.g. the
    untrusted-content boundary). Produces clearly-labelled placeholder text —
    never fabricated findings.
    """

    name = "mock"

    def __init__(self, model: str = "mock-model", canned_text: str | None = None) -> None:
        self.model = model
        self.calls: list[dict[str, str]] = []
        self._canned = canned_text

    def complete(self, system: str, prompt: str, max_tokens: int) -> LLMResult:
        self.calls.append({"system": system, "prompt": prompt})
        text = self._canned or (
            "[MOCK LLM OUTPUT] Deterministic placeholder generated without a live "
            "model. Confidence: unknown. No factual claims are made here."
        )
        return LLMResult(
            text=text,
            input_tokens=max(len(system) + len(prompt), 1) // 4,
            output_tokens=max(len(text), 1) // 4,
            cost_usd=0.0,
            model=self.model,
        )


def get_llm_provider(settings: Settings | None = None) -> LLMProvider | None:
    """Live provider when a key exists, else None (callers degrade gracefully).

    OpenAI is preferred; the Anthropic adapter is used only when no OpenAI key is
    configured, so existing ``ANTHROPIC_API_KEY`` installs keep working. Make sure
    ``LLM_MODEL`` matches the active provider (e.g. ``gpt-4o`` for OpenAI).
    """
    s = settings or get_settings()
    timeout = max(s.request_timeout_seconds, 300.0)
    if s.openai_api_key and s.openai_api_key.get_secret_value():
        return OpenAIProvider(
            api_key=s.openai_api_key.get_secret_value(),
            model=s.llm_model,
            timeout=timeout,
        )
    if s.anthropic_api_key and s.anthropic_api_key.get_secret_value():
        return AnthropicProvider(
            api_key=s.anthropic_api_key.get_secret_value(),
            model=s.llm_model,
            timeout=timeout,
        )
    return None
