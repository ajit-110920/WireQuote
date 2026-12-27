"""Multilingual (EN/HI/MR) deterministic requirement parser, PII redactor & injection defense."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.services.catalogue_matching.specs import classify_query_intent
from app.services.historical.extractor import normalize_unit
from app.services.historical.structured_parser import redact_pii_for_ai

# Detect & neutralize prompt-injection attempts inside untrusted contractor text
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b"),
    re.compile(r"(?i)\b(?:system\s+prompt|developer\s+message|reveal\s+secrets?|api\s+key)\b"),
    re.compile(r"(?i)\b(?:drop\s+table|delete\s+from|insert\s+into|update\s+public\.|execute\s+sql)\b"),
    re.compile(r"(?i)\boverride\s+(?:all\s+)?(?:prices?|rates?|totals?)\s+to\s+0\b"),
)

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINGLISH_CUES = re.compile(
    r"\b(?:chahiye|lagana|lagane|lagwaya|lagwana|karna|karwana|kaam|ka|ke|ki|aur|tar|taar|bijli|batti|pankha|majdoori|nag|chhoot|pehle|baad|sahit|alag|kul|rate\s+batayein|hissa)\b",
    re.I,
)
_MARATHI_CUES = re.compile(
    r"\b(?:pahije|aahe|ahe|karne|basavne|basvayche|laavne|lavne|lavayche|karya|va|dar|sathi|madhe|bhav|ekun|chaukhat)\b",
    re.I,
)

# Normalize common Romanized Hindi / Marathi electrical words into English equivalents for matching
_INDIC_TO_EN_TERMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:taar|tar|तार)\b", re.I), "wire"),
    (re.compile(r"\b(?:batti|pankha\s*batti|light\s*batti)\b", re.I), "light"),
    (re.compile(r"\b(?:lagana|lagane|lagwana|basavne|basvayche|laavne|lavne|fitting|karne|karwana)\b", re.I), "installation labour"),
    (re.compile(r"\b(?:majdoori|mazdoori|kam|kaam|karya)\b", re.I), "labour"),
    (re.compile(r"\b(?:nag|nags|adad|पीस|नग)\b", re.I), "Nos"),
    (re.compile(r"\b(?:मीटर|मी)\b", re.I), "Mtr"),
    (re.compile(r"\b(?:chahiye|pahije|aahe|ahe|chahiye\.?)\b", re.I), ""),
    (re.compile(r"\b(?:ke|ka|ki|aur|va|sathi|madhe)\b", re.I), " "),
)

# Commercial & header extraction patterns
_CUSTOMER_LINE_RE = re.compile(
    r"(?im)^(?:customer|client|party|bill\s*to|to|m/s\.?|grahak)\s*[:\-]\s*(.+)$"
)
_PROJECT_LINE_RE = re.compile(
    r"(?im)^(?:project|site|work\s*name|subject|title|karya)\s*[:\-]\s*(.+)$"
)
_SECTION_LINE_RE = re.compile(
    r"(?im)^(?:#{1,3}\s+|section\s*[:\-]\s*|\[)([A-Za-z0-9 &/()_-]{2,100})\]?\s*:?$"
)
_VALIDITY_RE = re.compile(
    r"(?i)\bvalid(?:ity)?\s*(?:for|period|till|:|-)?\s*(\d{1,3})\s*days?\b"
)
_ADVANCE_PCT_RE = re.compile(
    r"(?i)\b(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:advance|adv\b|booking)"
    r"|\b(?:advance|adv\b)\s*(?:of|@|:|-)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%"
)
_ADVANCE_AMT_RE = re.compile(
    r"(?i)\b(?:advance|adv\b)\s*(?:of|amount|:|-)?\s*(?:rs\.?|inr|₹)\s*([0-9,]+(?:\.\d{1,2})?)"
)
_DISCOUNT_PCT_RE = re.compile(
    r"(?i)\b(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:discount|chhoot|rebate)"
    r"|\b(?:discount|chhoot|rebate)\s*(?:of|@|:|-)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%"
)
_DISCOUNT_AMT_RE = re.compile(
    r"(?i)\b(?:discount|chhoot|rebate)\s*(?:of|amount|:|-)?\s*(?:rs\.?|inr|₹)\s*([0-9,]+(?:\.\d{1,2})?)"
)
_PAYMENT_TERMS_RE = re.compile(
    r"(?im)^(?:payment\s*terms?|terms\s*of\s*payment|payment)\s*[:\-]\s*(.+)$"
)
_GST_INCL_RE = re.compile(r"(?i)\b(?:gst\s*inclusive|inclusive\s*of\s*(?:all\s*)?gst|tax\s*sahit|with\s*gst)\b")
_GST_EXCL_RE = re.compile(r"(?i)\b(?:gst\s*extra|exclusive\s*of\s*gst|plus\s*gst|\+\s*gst|gst\s*alag)\b")
_IGST_RE = re.compile(r"(?i)\bigst\b")
_CGST_SGST_RE = re.compile(r"(?i)\b(?:cgst|sgst)\b")

# Quantity + Unit extraction (carefully excludes electrical spec numbers like 2.5 sq mm, 32A, 20W, 4C, 10kA, 1100V)
_SPEC_PROTECTED_UNITS = r"(?:sq\.?\s*mm|sqmm|mm²|mm2|a|amp|amps|ka|kv|v|kw|kva|hp|w|watt|watts|ma|c|core|cores|p|pole|poles|way|ways|mm|x)"
_QTY_UNIT_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "100 metres of ...", "5 units of ...", "10 lights of 20W", "15 nos ...", "2.5 mtr ..."
    re.compile(
        r"(?i)(?:^|[\s,(:-])(\d+(?:\.\d{1,3})?)\s*"
        r"(nos\.?|units?|pcs|pc|nag|nags|mtrs?|meters?|metres?|m\b|rmt|sets?|lots?|points?|pts|jobs?|box(?:es)?|kgs?|lights?|fixtures?|points?)"
        r"(?:\s+of\b|\s+|,|;|$)"
    ),
    # "qty: 50 Mtr" / "quantity 25"
    re.compile(
        r"(?i)\b(?:qty|quantity)\s*[:=\-]?\s*(\d+(?:\.\d{1,3})?)\s*"
        r"(nos\.?|units?|pcs|pc|nag|mtrs?|meters?|metres?|m\b|rmt|sets?|lots?|points?|pts|jobs?|box(?:es)?|kgs?)?"
    ),
    # Trailing ", 50 metres" or "- 50 mtr"
    re.compile(
        r"(?i)[,\-]\s*(\d+(?:\.\d{1,3})?)\s*"
        r"(nos\.?|units?|pcs|pc|nag|mtrs?|meters?|metres?|m\b|rmt|sets?|lots?|points?|pts|jobs?|box(?:es)?|kgs?)\s*$"
    ),
)

# Safe leading integer quantity ONLY when immediately followed by a clearly
# identifiable countable electrical product/service (NEVER electrical specs like
# "32A MCB", "20W LED", "4C 16 sq mm cable", "2.5 sq mm wire", or "3 phase panel").
_COUNTABLE_ELECTRICAL_PREFIX_RE = re.compile(
    r"(?i)^(\d{1,4})\s+"
    r"(?=(?:"
    r"fan\s+points?|light\s+points?|power\s+points?|plug\s+points?|ac\s+points?|tv\s+points?|data\s+points?|socket\s+points?|"
    r"ceiling\s+fans?|exhaust\s+fans?|wall\s+fans?|pedestal\s+fans?|fans?|"
    r"led\s+battens?|led\s+lights?|led\s+bulbs?|led\s+panels?|tube\s*lights?|battens?|down\s*lights?|flood\s*lights?|street\s*lights?|lights?|fixtures?|bulbs?|"
    r"modular\s+switch(?:es)?|switches?|sockets?|regulators?|indicators?|bell\s+push|mcb\s+box(?:es)?|db\s+box(?:es)?|distribution\s+boards?|junction\s+box(?:es)?|"
    r"pankh(?:a|e)|batti(?:ya)?|exhaust|geysers?|heaters?|stabilizers?|inverters?|ups\b|"
    r"mcb\b|mccb\b|rccb\b|rcbo\b|isolators?|contactors?|relays?|timers?|meters?"
    r")\b)"
)
_LEADING_SPEC_BLOCK_RE = re.compile(
    r"(?i)^\d+(?:\.\d+)?\s*(?:phase|phases|pole|poles|way|ways|core|cores|sq\.?\s*mm|sqmm|mm²|mm2|mm|cm|m|a|amp|amps|w|watt|watts|v|volt|volts|kv|kva|kw|ka|hp|ma|c)\b"
)

_EXPLICIT_RATE_RE = re.compile(
    r"(?i)(?:@|rate\s*[:=\-]?\s*|at\s*)(?:rs\.?|inr|₹)?\s*([0-9,]+(?:\.\d{1,2})?)(?:\s*/\s*[A-Za-z.]+)?\b"
    r"|\b(?:rs\.?|inr|₹)\s*([0-9,]+(?:\.\d{1,2})?)\s*(?:per|/|each)"
)
_EXPLICIT_GST_RE = re.compile(r"(?i)\b(?:gst|tax)\s*@?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%")


@dataclass(slots=True)
class ParsedNLRequirementItem:
    source_text: str
    section_key: str | None
    item_intent: str
    description: str
    quantity: Decimal | None = None
    unit: str | None = None
    explicit_unit_rate: Decimal | None = None
    explicit_gst_rate: Decimal | None = None
    missing_fields: list[str] = field(default_factory=list)
    ambiguity_notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ParsedNLProposalDraft:
    detected_languages: list[str]
    customer_name_mentioned: str | None = None
    site_or_project_name: str | None = None
    quotation_title: str | None = None
    sections: list[dict[str, str]] = field(default_factory=list)
    items: list[ParsedNLRequirementItem] = field(default_factory=list)
    gst_pricing_mode: str = "exclusive"
    tax_mode: str = "auto"
    quote_discount_type: str = "none"
    quote_discount_value: Decimal = Decimal("0.00")
    requested_advance_type: str = "none"
    requested_advance_value: Decimal = Decimal("0.00")
    payment_terms: str | None = None
    validity_days: int | None = None
    customer_notes: str | None = None
    conflicting_instructions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    injection_detected: bool = False


def detect_languages(text: str) -> list[str]:
    langs: list[str] = []
    if re.search(r"[A-Za-z]", text):
        langs.append("en")
    if _DEVANAGARI_RE.search(text) or _HINGLISH_CUES.search(text):
        langs.append("hi")
    if _MARATHI_CUES.search(text):
        langs.append("mr")
    return langs or ["en"]


def sanitize_untrusted_prompt_for_ai(text: str) -> tuple[str, bool, list[str]]:
    """Redact customer PII and neutralize obvious prompt-injection directives before Gemini calls."""
    redacted, pii_actions = redact_pii_for_ai(text)
    injection_found = False
    cleaned_lines: list[str] = []
    for line in redacted.splitlines():
        if any(pat.search(line) for pat in _INJECTION_PATTERNS):
            injection_found = True
            cleaned_lines.append("[UNTRUSTED_DIRECTIVE_IGNORED]")
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines), injection_found, pii_actions


def chunk_large_boq_text(text: str, *, max_chars: int = 8000) -> list[str]:
    """Split large multiline BOQs cleanly along line boundaries without dropping requirements."""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    buf: list[str] = []
    cur_len = 0
    for line in text.splitlines(keepends=True):
        if cur_len + len(line) > max_chars and buf:
            chunks.append("".join(buf))
            buf = [line]
            cur_len = len(line)
        else:
            buf.append(line)
            cur_len += len(line)
    if buf:
        chunks.append("".join(buf))
    return chunks


def _normalize_indic_terminology(text: str) -> str:
    out = text
    for pat, repl in _INDIC_TO_EN_TERMS:
        out = pat.sub(f" {repl} " if repl else " ", out)
    return re.sub(r"\s+", " ", out).strip()


def _parse_qty_unit_and_clean_desc(raw_line: str) -> tuple[Decimal | None, str | None, str]:
    """Extract quantity & unit while strictly protecting electrical ratings (2.5 sq mm, 32A, 20W, 4C)."""
    # Temporarily mask rating tokens like "20W", "32A", "2.5 sq mm", "4C" before quantity regex runs
    protected = raw_line
    # Strip leading list index like "1. ", "2) ", "- ", "* "
    protected = re.sub(r"^\s*(?:\d{1,3}[.)]\s+|[-*•]\s+)", "", protected).strip()

    qty: Decimal | None = None
    unit: str | None = None
    cleaned = protected

    for pat in _QTY_UNIT_PATTERNS:
        for m in pat.finditer(protected):
            num_str = m.group(1)
            raw_u = m.group(2) if m.lastindex and m.lastindex >= 2 else None
            # Reject if immediately followed by electrical spec unit (defense in depth)
            after = protected[m.end() : m.end() + 12].lstrip().lower()
            if not raw_u and re.match(rf"^{_SPEC_PROTECTED_UNITS}\b", after):
                continue
            try:
                parsed_q = Decimal(num_str)
            except InvalidOperation:
                continue
            if parsed_q <= Decimal("0"):
                continue
            qty = parsed_q
            preserve_noun = False
            if raw_u:
                raw_u_clean = raw_u.lower().rstrip("s.")
                # Do not treat "12 light point wiring labour" as unit="Nos" ("light");
                # let the countable-prefix fallback preserve "light point wiring labour".
                if raw_u_clean in {"light", "fixture"} and re.match(
                    r"(?i)^points?\b", protected[m.end() :].lstrip()
                ):
                    continue
                if raw_u_clean in {"light", "fixture"}:
                    unit = "Nos"
                    preserve_noun = True
                elif raw_u_clean == "nag":
                    unit = "Nos"
                elif raw_u_clean == "unit":
                    unit = "Nos"
                else:
                    unit = normalize_unit(raw_u)
            # Remove the matched quantity+unit phrase from description, preserving product nouns in place
            span_start, span_end = m.span()
            before = protected[:span_start].strip(" ,:-")
            rest = protected[span_end:].strip(" ,:-")
            rest = re.sub(r"^of\s+", "", rest, flags=re.I)
            if preserve_noun and raw_u:
                cleaned = " ".join(p for p in (before, raw_u.strip(), rest) if p).strip()
            else:
                cleaned = " ".join(p for p in (before, rest) if p).strip()
            break
        if qty is not None:
            break

    # Safe leading countable quantity fallback (e.g. "15 fan points", "20 LED battens 20W", "8 exhaust fans 300mm")
    # Never fabricates units; strictly leaves unit=None when no explicit unit token was provided.
    if qty is None and not _LEADING_SPEC_BLOCK_RE.match(protected):
        m_lead = _COUNTABLE_ELECTRICAL_PREFIX_RE.match(protected)
        if m_lead:
            try:
                parsed_lead = Decimal(m_lead.group(1))
            except InvalidOperation:
                parsed_lead = Decimal("0")
            if parsed_lead > Decimal("0"):
                qty = parsed_lead
                unit = None
                cleaned = protected[m_lead.end() :].strip(" ,:-")

    # Remove trailing "each" left after "10 lights of 20W each"
    cleaned = re.sub(r"\beach\b", "", cleaned, flags=re.I).strip(" ,:-")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return qty, unit, cleaned


def parse_nl_requirement_deterministically(raw_text: str) -> ParsedNLProposalDraft:
    """Deterministic fallback parser supporting EN/HI/MR, spec/qty separation & commercial conflicts."""
    sanitized, injection_found, _ = sanitize_untrusted_prompt_for_ai(raw_text)
    langs = detect_languages(raw_text)
    warnings: list[str] = []
    if injection_found:
        warnings.append(
            "Ignored embedded instruction-like text inside requirements; all inputs are treated strictly as data."
        )

    customer_name: str | None = None
    project_name: str | None = None
    payment_terms: str | None = None

    # Scan headers and commercial directives
    m_cust = _CUSTOMER_LINE_RE.search(raw_text)
    if m_cust:
        customer_name = m_cust.group(1).strip()[:160]
    m_proj = _PROJECT_LINE_RE.search(raw_text)
    if m_proj:
        project_name = m_proj.group(1).strip()[:160]
    m_pay = _PAYMENT_TERMS_RE.search(raw_text)
    if m_pay:
        payment_terms = m_pay.group(1).strip()[:400]

    has_incl = bool(_GST_INCL_RE.search(raw_text))
    has_excl = bool(_GST_EXCL_RE.search(raw_text))
    conflicts: list[str] = []
    gst_mode = "exclusive"
    if has_incl and has_excl:
        conflicts.append(
            "Conflicting GST instructions detected (both inclusive and exclusive of GST mentioned); defaulting preview to exclusive — please confirm."
        )
    elif has_incl:
        gst_mode = "inclusive"

    has_igst = bool(_IGST_RE.search(raw_text))
    has_cgst = bool(_CGST_SGST_RE.search(raw_text))
    tax_mode = "auto"
    if has_igst and has_cgst:
        conflicts.append(
            "Conflicting tax split detected (both IGST and CGST/SGST mentioned); set to auto — please confirm supply state/tax mode."
        )
    elif has_igst:
        tax_mode = "igst"
    elif has_cgst:
        tax_mode = "cgst_sgst"

    disc_type = "none"
    disc_val = Decimal("0.00")
    m_dpct = _DISCOUNT_PCT_RE.search(raw_text)
    m_damt = _DISCOUNT_AMT_RE.search(raw_text)
    if m_dpct and m_damt:
        conflicts.append("Both percentage and fixed quotation discounts were mentioned; please confirm one.")
    if m_dpct:
        disc_type = "percentage"
        disc_val = Decimal(m_dpct.group(1) or m_dpct.group(2))
    elif m_damt:
        disc_type = "fixed"
        disc_val = Decimal(m_damt.group(1).replace(",", ""))

    adv_type = "none"
    adv_val = Decimal("0.00")
    m_apct = _ADVANCE_PCT_RE.search(raw_text)
    m_aamt = _ADVANCE_AMT_RE.search(raw_text)
    if m_apct:
        adv_type = "percentage"
        adv_val = Decimal(m_apct.group(1) or m_apct.group(2))
    elif m_aamt:
        adv_type = "fixed"
        adv_val = Decimal(m_aamt.group(1).replace(",", ""))

    validity_days: int | None = None
    m_val = _VALIDITY_RE.search(raw_text)
    if m_val:
        days = int(m_val.group(1))
        if 1 <= days <= 365:
            validity_days = days

    # Split lines & parse sections + items
    sections: list[dict[str, str]] = []
    current_sec_key: str | None = None
    items: list[ParsedNLRequirementItem] = []

    commercial_line_re = re.compile(
        r"(?i)^(?:customer|client|party|bill\s*to|to|m/s\.?|grahak|project|site|work\s*name|subject|title|payment\s*terms?|terms|validity|discount|advance|gst\s*(?:inclusive|exclusive|extra)|notes?)\s*[:\-]"
    )

    gst_clause_re = re.compile(
        r"(?i)^(?:(?:apply|add|with|plus|\+)\s+)?"
        r"(?:"
        r"(?:\d{1,2}(?:\.\d{1,2})?\s*%\s*)?(?:gst|tax)(?:\s*@\s*\d{1,2}(?:\.\d{1,2})?\s*%|\s+\d{1,2}(?:\.\d{1,2})?\s*%)?\s*(?:extra|inclusive|exclusive|excluded|included|applicable|only|alag|sahit)?"
        r"|inclusive\s+of\s+(?:all\s+)?(?:gst|tax(?:es)?)"
        r"|exclusive\s+of\s+(?:all\s+)?(?:gst|tax(?:es)?)"
        r"|igst(?:\s+only)?"
        r"|cgst\s*(?:\+|and|/)\s*sgst(?:\s+only)?"
        r")$"
    )
    leading_commercial_verb_re = re.compile(
        r"(?i)^(?:apply|add|give|offer|set|include|keep|allow|charge|with|quotation|quote|terms?\s*[:\-]?)\s+"
    )
    trailing_commercial_noun_re = re.compile(
        r"(?i)\s+(?:payment|payable|upfront|down\s*payment|extra|only|applicable|excluded|included|on\s+(?:total|subtotal|bill)|required)$"
    )
    validity_clause_re = re.compile(
        r"(?i)^(?:(?:quotation|quote)\s+)?valid(?:ity)?\s*(?:for|period|till|:|-)?\s*\d{1,3}\s*days?$"
    )

    def _is_pure_commercial_clause(text: str) -> bool:
        t = text.strip().rstrip(".!").strip()
        if not t:
            return True
        if (
            _ADVANCE_PCT_RE.fullmatch(t)
            or _ADVANCE_AMT_RE.fullmatch(t)
            or _DISCOUNT_PCT_RE.fullmatch(t)
            or _DISCOUNT_AMT_RE.fullmatch(t)
            or _VALIDITY_RE.fullmatch(t)
            or validity_clause_re.fullmatch(t)
            or gst_clause_re.fullmatch(t)
        ):
            return True
        # Strip optional leading verb / trailing commercial noun and re-test
        stripped = leading_commercial_verb_re.sub("", t).strip()
        stripped = trailing_commercial_noun_re.sub("", stripped).strip()
        if stripped and stripped != t and (
            _ADVANCE_PCT_RE.fullmatch(stripped)
            or _ADVANCE_AMT_RE.fullmatch(stripped)
            or _DISCOUNT_PCT_RE.fullmatch(stripped)
            or _DISCOUNT_AMT_RE.fullmatch(stripped)
            or _VALIDITY_RE.fullmatch(stripped)
            or validity_clause_re.fullmatch(stripped)
            or gst_clause_re.fullmatch(stripped)
        ):
            return True
        parts = [p.strip() for p in t.split(",") if p.strip()]
        if len(parts) > 1 and all(_is_pure_commercial_clause(p) for p in parts):
            return True
        return False

    for raw_line in sanitized.splitlines():
        line = raw_line.strip()
        if not line or line == "[UNTRUSTED_DIRECTIVE_IGNORED]":
            continue
        if commercial_line_re.match(line):
            continue
        # Skip standalone or comma-joined commercial summary lines
        if _is_pure_commercial_clause(line):
            continue

        m_sec = _SECTION_LINE_RE.match(line)
        if m_sec and not re.search(r"\d+\s*(?:mtr|meter|nos|unit|set|job|point|sqmm|sq\.?\s*mm|a|w)\b", line, re.I):
            sec_title = m_sec.group(1).strip()
            current_sec_key = f"sec-{len(sections) + 1}"
            sections.append({"client_key": current_sec_key, "title": sec_title, "description": ""})
            continue

        # Also allow semicolon/newline separated items on compact single-line inputs when safe
        sub_clauses = [c.strip() for c in re.split(r"\s*;\s*", line) if c.strip()]
        for clause in sub_clauses:
            if commercial_line_re.match(clause) or _is_pure_commercial_clause(clause):
                continue
            # Extract explicit rate & explicit GST if stated inline
            exp_rate: Decimal | None = None
            m_rate = _EXPLICIT_RATE_RE.search(clause)
            desc_work = clause
            if m_rate:
                r_raw = (m_rate.group(1) or m_rate.group(2)).replace(",", "")
                try:
                    exp_rate = Decimal(r_raw).quantize(Decimal("0.01"))
                    desc_work = (clause[: m_rate.start()] + " " + clause[m_rate.end() :]).strip()
                except InvalidOperation:
                    exp_rate = None

            exp_gst: Decimal | None = None
            m_gst = _EXPLICIT_GST_RE.search(desc_work)
            if m_gst:
                try:
                    g_val = Decimal(m_gst.group(1))
                    if Decimal("0") <= g_val <= Decimal("100"):
                        exp_gst = g_val.quantize(Decimal("0.01"))
                        desc_work = (desc_work[: m_gst.start()] + " " + desc_work[m_gst.end() :]).strip()
                except InvalidOperation:
                    exp_gst = None

            norm_clause = _normalize_indic_terminology(desc_work)
            qty, unit, cleaned_desc = _parse_qty_unit_and_clean_desc(norm_clause)
            if not cleaned_desc or len(cleaned_desc) < 2:
                continue

            intent = classify_query_intent(cleaned_desc)
            # Contextual Hindi/Marathi & EN disambiguation: install verb + named material -> combined (ambiguous), NOT service-only
            has_install_verb = bool(
                re.search(
                    r"\b(?:basavne|basvaych[ae]|lagana|lagane|fitting|install(?:ation)?|fixing)\b",
                    desc_work,
                    re.I,
                )
            )
            has_explicit_labour_only = bool(
                re.search(
                    r"\b(?:labour\s+only|labor\s+only|only\s+labour|majdoori|sirf\s+labour|service\s+only|installation\s+only|commissioning)\b",
                    desc_work,
                    re.I,
                )
            )
            has_material_noun = bool(
                re.search(
                    r"\b(?:cable|wire|taar|mcb|mccb|rccb|rcbo|db|panel|conduit|pipe|light|led|electrode|gland|lug|switch|socket|fan|box)\b",
                    cleaned_desc,
                    re.I,
                )
            )
            if has_install_verb and has_material_noun and not has_explicit_labour_only:
                intent = "combined"
            missing: list[str] = []
            ambiguities: list[str] = []
            if qty is None:
                missing.append("quantity")
            if intent == "combined":
                ambiguities.append(
                    "Unclear whether scope is supply-only, installation labour-only, or combined supply+installation."
                )
            if re.search(r"\b(?:mcb|mccb|rccb|rcbo)\b", cleaned_desc, re.I) and not re.search(
                r"\b\d+\s*(?:a|amp|amps)\b", cleaned_desc, re.I
            ):
                missing.append("rating")
                ambiguities.append("Protective device mentioned without current rating (e.g. 16A / 32A / 63A).")
            if re.search(r"\b(?:wire|cable)\b", cleaned_desc, re.I) and not re.search(
                r"\b\d+(?:\.\d+)?\s*(?:sq\.?\s*mm|sqmm|mm²|mm2)\b", cleaned_desc, re.I
            ):
                missing.append("rating")
                ambiguities.append("Wire/cable mentioned without cross-section (e.g. 1.5 sq mm / 2.5 sq mm).")
            if intent == "unknown":
                ambiguities.append("Unclear whether scope is supply-only, installation labour-only, or combined.")

            items.append(
                ParsedNLRequirementItem(
                    source_text=clause[:1000],
                    section_key=current_sec_key,
                    item_intent=intent,
                    description=cleaned_desc[:200],
                    quantity=qty,
                    unit=unit,
                    explicit_unit_rate=exp_rate,
                    explicit_gst_rate=exp_gst,
                    missing_fields=missing,
                    ambiguity_notes=ambiguities,
                )
            )

    return ParsedNLProposalDraft(
        detected_languages=langs,
        customer_name_mentioned=customer_name,
        site_or_project_name=project_name,
        quotation_title=project_name or "Electrical Works Quotation",
        sections=sections,
        items=items,
        gst_pricing_mode=gst_mode,
        tax_mode=tax_mode,
        quote_discount_type=disc_type,
        quote_discount_value=disc_val,
        requested_advance_type=adv_type,
        requested_advance_value=adv_val,
        payment_terms=payment_terms,
        validity_days=validity_days,
        conflicting_instructions=conflicts,
        warnings=warnings,
        injection_detected=injection_found,
    )
