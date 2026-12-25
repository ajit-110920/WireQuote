"""Strict Pydantic v2 schemas for the WireQuote Conversational AI Assistant (Milestone 4.6)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

PreferredLanguage = Literal["auto", "en", "hi", "mr", "hinglish", "marathi_roman"]
OrchestrationMode = Literal["deterministic", "ai_structured", "hybrid", "fallback_deterministic"]
ProposalStatus = Literal[
    "pending",
    "accepted",
    "applied",
    "saved",
    "rejected",
    "expired",
    "superseded",
    "conflict",
    "failed",
    "undone",
]
ProposalResolution = Literal["accept", "reject", "undo", "redo"]

# Explicitly allowlisted action types. NEVER includes arbitrary code, SQL, URLs,
# or auto-send / auto-finalize / auto-approve / auto-archive / auto-payment actions.
AssistantActionType = Literal[
    "create_quotation_proposal",
    "open_quotation",
    "search_customers",
    "search_materials",
    "search_services",
    "search_historical_quotations",
    "suggest_rates",
    "add_items",
    "remove_items",
    "update_quantity",
    "update_rate",
    "change_unit",
    "modify_description",
    "create_section",
    "rename_section",
    "reorder_items",
    "reorder_sections",
    "apply_discount",
    "remove_discount",
    "configure_gst",
    "update_advance",
    "update_validity",
    "update_payment_terms",
    "explain_calculation",
    "summarize_quotation",
    "compare_revisions",
    "translate_descriptions",
    "preview_document",
    "undo_change",
    "redo_change",
    "keep_labour_only",
    "use_cheaper_alternative",
    "explain_rate_suggestion",
    "propose_revision_for_finalized",
    "answer_business_question",
    "request_clarification",
]

MUTATING_ACTION_TYPES = frozenset(
    {
        "add_items",
        "remove_items",
        "update_quantity",
        "update_rate",
        "change_unit",
        "modify_description",
        "create_section",
        "rename_section",
        "reorder_items",
        "reorder_sections",
        "apply_discount",
        "remove_discount",
        "configure_gst",
        "update_advance",
        "update_validity",
        "update_payment_terms",
        "translate_descriptions",
        "keep_labour_only",
        "use_cheaper_alternative",
        "undo_change",
        "redo_change",
    }
)


class AssistantActionItemPatch(BaseModel):
    """Validated item payload for add/update assistant actions."""

    model_config = ConfigDict(extra="forbid")

    item_id: str | None = Field(default=None, max_length=120)
    item_index: int | None = Field(default=None, ge=1, le=500)
    item_type: Literal["material", "service", "custom"] | None = None
    material_id: UUID | None = None
    service_id: UUID | None = None
    name: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=1000)
    quantity: Decimal | None = Field(default=None, gt=0, le=Decimal("1000000"))
    unit_symbol: str | None = Field(default=None, max_length=32)
    unit_price: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    gst_rate: Decimal | None = Field(default=None, ge=0, le=Decimal("28"))
    section_title: str | None = Field(default=None, max_length=160)
    manually_set_rate: bool = False


class AssistantAction(BaseModel):
    """Single validated action inside an assistant proposal batch."""

    model_config = ConfigDict(extra="forbid")

    action_type: AssistantActionType
    summary: str = Field(min_length=1, max_length=400)
    requires_confirmation: bool = False
    target_item_ids: list[str] = Field(default_factory=list, max_length=200)
    items: list[AssistantActionItemPatch] = Field(default_factory=list, max_length=200)
    current_value: str | None = Field(default=None, max_length=500)
    proposed_value: str | None = Field(default=None, max_length=500)
    discount_type: Literal["none", "percentage", "fixed"] | None = None
    discount_value: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    gst_pricing_mode: Literal["exclusive", "inclusive"] | None = None
    tax_mode: Literal["auto", "cgst_sgst", "igst"] | None = None
    advance_type: Literal["none", "percentage", "fixed"] | None = None
    advance_value: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    validity_days: int | None = Field(default=None, ge=1, le=365)
    payment_terms: str | None = Field(default=None, max_length=1000)
    section_title: str | None = Field(default=None, max_length=160)
    new_section_title: str | None = Field(default=None, max_length=160)
    ordered_ids: list[str] = Field(default_factory=list, max_length=500)
    target_language: PreferredLanguage | None = None
    search_query: str | None = Field(default=None, max_length=240)
    clarification_options: list[str] = Field(default_factory=list, max_length=10)
    warnings: list[str] = Field(default_factory=list, max_length=20)


class AssistantAffectedItemPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str | None = None
    name: str
    field: str
    current_value: str | None = None
    proposed_value: str | None = None


class AssistantProposalPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previous_total: str | None = None
    updated_total: str | None = None
    financial_difference: str | None = None
    currency_code: str = "INR"
    affected_items: list[AssistantAffectedItemPreview] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    preserves_manual_rates: bool = True


class AssistantReferenceCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["catalogue_material", "catalogue_service", "historical_quotation", "approved_historical_doc"]
    reference: str
    date: str | None = None
    item_name: str
    unit: str | None = None
    rate: str | None = None
    currency_code: str = "INR"
    eligibility: Literal["eligible", "excluded", "catalogue_current"] = "eligible"
    confidence: Literal["high", "medium", "low", "insufficient_evidence"] | None = None
    explanation: str


class AssistantClarificationPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    reason: str
    options: list[str] = Field(default_factory=list)


class AssistantProposalResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    target_quotation_id: UUID | None = None
    expected_quotation_version: int | None = None
    action_batch: list[dict[str, Any]] = Field(default_factory=list)
    preview_summary: dict[str, Any] = Field(default_factory=dict)
    status: ProposalStatus
    applied_quotation_id: UUID | None = None
    applied_quotation_version: int | None = None
    created_at: datetime | None = None
    resolved_at: datetime | None = None


class AssistantConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="New Conversation", min_length=1, max_length=160)
    preferred_language: PreferredLanguage = "auto"
    active_quotation_id: UUID | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Conversation title cannot be empty.")
        return cleaned


class AssistantConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=160)
    preferred_language: PreferredLanguage | None = None
    active_quotation_id: UUID | None = None
    clear_active_quotation: bool = False
    is_archived: bool | None = None

    @field_validator("title")
    @classmethod
    def strip_opt_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Conversation title cannot be empty.")
        return cleaned


class AssistantConversationResponse(BaseModel):
    id: UUID
    company_id: UUID
    title: str
    preferred_language: PreferredLanguage
    active_quotation_id: UUID | None = None
    context_state: dict[str, Any] = Field(default_factory=dict)
    context_summary: str | None = None
    message_count: int = 0
    is_archived: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssistantConversationListResponse(BaseModel):
    items: list[AssistantConversationResponse]
    total: int
    page: int
    page_size: int


class AssistantMessageResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant", "system"]
    content: str
    detected_language: str | None = None
    structured_payload: dict[str, Any] = Field(default_factory=dict)
    orchestration_mode: OrchestrationMode = "deterministic"
    created_at: datetime | None = None


class AssistantConversationDetailResponse(BaseModel):
    conversation: AssistantConversationResponse
    messages: list[AssistantMessageResponse]
    pending_proposal: AssistantProposalResponse | None = None


class AssistantMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    preferred_language: PreferredLanguage | None = None
    active_quotation_id: UUID | None = None
    client_message_id: UUID | None = None
    use_ai_fallback: bool = False

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned


class AssistantTurnResponse(BaseModel):
    replayed: bool = False
    user_message: AssistantMessageResponse
    assistant_message: AssistantMessageResponse
    proposal: AssistantProposalResponse | None = None
    detected_language: str
    intent: str
    orchestration_mode: OrchestrationMode
    clarification: AssistantClarificationPrompt | None = None
    references: list[AssistantReferenceCard] = Field(default_factory=list)
    financial_summary: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    ai_requests_made: int = 0
    tokens_used: int = 0
    latency_ms: float = 0.0


class AssistantProposalResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ProposalResolution
    client_action_id: UUID
    expected_quotation_version: int | None = Field(default=None, ge=1)
    edited_actions: list[AssistantAction] | None = Field(default=None, max_length=50)
    preserve_manual_rates: bool = True


class AssistantProposalResolveResponse(BaseModel):
    replayed: bool = False
    proposal_id: UUID
    proposal_status: ProposalStatus
    applied_quotation_id: UUID | None = None
    applied_quotation_version: int | None = None
    saved_to_database: bool = False
    updated_grand_total: str | None = None
    currency_code: str = "INR"
    message: str
    warnings: list[str] = Field(default_factory=list)


class AssistantSuggestedPromptsResponse(BaseModel):
    prompts: list[str]
    role: str
    has_active_quotation: bool
