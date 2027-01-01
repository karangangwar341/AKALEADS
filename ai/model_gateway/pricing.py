from __future__ import annotations

# Approximate INR per 1,000 tokens (USD/INR ~ 84.0) for budget tracking & reporting.
# Update these rates as provider pricing changes.
MODEL_RATES_INR_PER_1K: dict[str, tuple[float, float]] = {
    "deterministic-v1": (0.0, 0.0),
    "gpt-4o-mini": (0.0126, 0.0504),
    "gpt-4o": (0.21, 0.84),
    "gemini-2.0-flash": (0.0084, 0.0336),
    "llama-3.3-70b-versatile": (0.0496, 0.0664),
    "openrouter/auto": (0.05, 0.15),
}


def estimate_cost_inr(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_RATES_INR_PER_1K.get(model, (0.05, 0.15))
    total = (max(0, prompt_tokens) / 1000.0) * in_rate + (max(0, completion_tokens) / 1000.0) * out_rate
    return round(total, 6)
