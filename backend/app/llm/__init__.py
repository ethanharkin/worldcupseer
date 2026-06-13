"""LLM layer — language only, never numbers.

The Anthropic API is used to write readable explanations *around* the model's
real numbers, to synthesise qualitative tactical context, and to structure messy
free-text news into factors. It is never the source of a probability, rate, or
odd. The system prompts enforce this explicitly, and outputs are cached so we
don't pay to regenerate identical summaries.
"""
