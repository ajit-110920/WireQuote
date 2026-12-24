"""Intelligent Rate Suggestions service exports (Milestone 4.5)."""

from app.services.rate_suggestions.engine import generate_rate_suggestions

__all__ = ["generate_rate_suggestions"]
