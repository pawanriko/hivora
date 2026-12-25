"""Accounting policies for optional per-run limits, independent of provider prices."""

from decimal import ROUND_CEILING, Decimal

MILLION = Decimal(1_000_000)


class BudgetExceeded(Exception):
    """Safe stop after committing the provider's latest usage receipts."""


def estimate(usage, rate):
    if usage.prompt_tokens is None or usage.completion_tokens is None:
        return None
    return (usage.prompt_tokens + usage.completion_tokens) * Decimal(rate) / MILLION


def estimated_cost_text(usage, rate):
    amount = estimate(usage, rate)
    # Six decimal places on the per-million rate imply twelve on a single token.
    return None if amount is None else f"{amount:.12f}"


def budget_problem(run):
    if not run.capped:
        return None
    if run.cost_limit_usd is not None and run.usd_per_million <= 0:
        return "Run stopped. A positive rate is required to enforce the cost limit."
    if not run.usage_calls:
        return None
    cost = estimate(run, run.usd_per_million)
    if cost is None:
        return "Run stopped. The provider did not report enough usage to enforce the run limit."
    total = run.prompt_tokens + run.completion_tokens
    if run.token_limit is not None and total >= run.token_limit:
        return f"Run stopped. Token limit reached ({total:,} tokens used, limit {run.token_limit:,})."
    if run.cost_limit_usd is not None and cost >= run.cost_limit_usd:
        return f"Run stopped. Estimated cost reached the ${run.cost_limit_usd:.6f} limit."
    return None


def remaining_tokens(run):
    """First whole token that trips either cap, including resumed runs."""
    if not run.capped:
        return None
    if reason := budget_problem(run):
        raise BudgetExceeded(reason)
    limits = []
    if run.token_limit is not None:
        limits.append(run.token_limit)
    if run.cost_limit_usd is not None:
        threshold = run.cost_limit_usd * MILLION / run.usd_per_million
        limits.append(int(threshold.to_integral_value(rounding=ROUND_CEILING)))
    return min(limits) - (run.prompt_tokens or 0) - (run.completion_tokens or 0)
