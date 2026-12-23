"""Natural Language Quotation Builder service (Milestone 4.4)."""

from app.services.nl_quotation.builder import generate_nl_quotation_proposal
from app.services.nl_quotation.parser import (
    ParsedNLProposalDraft,
    ParsedNLRequirementItem,
    chunk_large_boq_text,
    detect_languages,
    parse_nl_requirement_deterministically,
    sanitize_untrusted_prompt_for_ai,
)

__all__ = [
    "ParsedNLProposalDraft",
    "ParsedNLRequirementItem",
    "chunk_large_boq_text",
    "detect_languages",
    "generate_nl_quotation_proposal",
    "parse_nl_requirement_deterministically",
    "sanitize_untrusted_prompt_for_ai",
]
