"""Multi-tenant Conversational AI Assistant API routes (Milestone 4.6)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings, get_settings
from app.core.tenant import TenantContext, get_tenant_context
from app.schemas.assistant import (
    AssistantAction,
    AssistantConversationCreate,
    AssistantConversationDetailResponse,
    AssistantConversationListResponse,
    AssistantConversationResponse,
    AssistantConversationUpdate,
    AssistantMessageRequest,
    AssistantMessageResponse,
    AssistantProposalResolveRequest,
    AssistantProposalResolveResponse,
    AssistantProposalResponse,
    AssistantSuggestedPromptsResponse,
    AssistantTurnResponse,
)
from app.services.ai.base import AIProvider
from app.services.assistant.executor import (
    FINALIZED_STATUSES,
    apply_actions_to_snapshot,
    build_draft_snapshot,
    compute_snapshot_grand_total,
)
from app.services.assistant.orchestrator import (
    extract_action_types,
    run_assistant_turn,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/assistant", tags=["conversational-assistant"])

EDITOR_ROLES = {"owner", "admin", "estimator"}


def _map_conversation(row: dict[str, Any]) -> AssistantConversationResponse:
    return AssistantConversationResponse(
        id=UUID(str(row["id"])),
        company_id=UUID(str(row["company_id"])),
        title=str(row.get("title") or "New Conversation"),
        preferred_language=row.get("preferred_language") or "auto",
        active_quotation_id=UUID(str(row["active_quotation_id"])) if row.get("active_quotation_id") else None,
        context_state=row.get("context_state") if isinstance(row.get("context_state"), dict) else {},
        context_summary=row.get("context_summary"),
        message_count=int(row.get("message_count") or 0),
        is_archived=bool(row.get("is_archived")),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _map_message(row: dict[str, Any]) -> AssistantMessageResponse:
    return AssistantMessageResponse(
        id=UUID(str(row["id"])),
        conversation_id=UUID(str(row["conversation_id"])),
        role=row.get("role") or "assistant",
        content=str(row.get("content") or ""),
        detected_language=row.get("detected_language"),
        structured_payload=row.get("structured_payload") if isinstance(row.get("structured_payload"), dict) else {},
        orchestration_mode=row.get("orchestration_mode") or "deterministic",
        created_at=row.get("created_at"),
    )


def _map_proposal(row: dict[str, Any]) -> AssistantProposalResponse:
    return AssistantProposalResponse(
        id=UUID(str(row["id"])),
        conversation_id=UUID(str(row["conversation_id"])),
        target_quotation_id=UUID(str(row["target_quotation_id"])) if row.get("target_quotation_id") else None,
        expected_quotation_version=row.get("expected_quotation_version"),
        action_batch=row.get("action_batch") if isinstance(row.get("action_batch"), list) else [],
        preview_summary=row.get("preview_summary") if isinstance(row.get("preview_summary"), dict) else {},
        status=row.get("status") or "pending",
        applied_quotation_id=UUID(str(row["applied_quotation_id"])) if row.get("applied_quotation_id") else None,
        applied_quotation_version=row.get("applied_quotation_version"),
        created_at=row.get("created_at"),
        resolved_at=row.get("resolved_at"),
    )


@router.get("/suggested-prompts", response_model=AssistantSuggestedPromptsResponse)
async def get_suggested_prompts(
    has_quotation: bool = Query(default=False),
    tenant: TenantContext = Depends(get_tenant_context),
) -> AssistantSuggestedPromptsResponse:
    prompts = (
        [
            "Add 10 fan points",
            "Is quotation mein 5 percent discount lagao",
            "What is the total material cost quoted?",
            "How much GST is included?",
            "What will happen if I apply a 5% discount?",
            "Last quotation madhe ha rate kiti hota?",
        ]
        if has_quotation and tenant.role in EDITOR_ROLES
        else [
            "What is the total labour charges?",
            "How much GST is included?",
            "Which items contribute most to this quotation?",
            "Are there any duplicate or incompatible items?",
            "Last quotation madhe ha rate kiti hota?",
            "Explain why this rate was suggested",
        ]
    )
    return AssistantSuggestedPromptsResponse(
        prompts=prompts,
        role=tenant.role,
        has_active_quotation=has_quotation,
    )


@router.get("/conversations", response_model=AssistantConversationListResponse)
async def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AssistantConversationListResponse:
    rows, total = await supabase.list_assistant_conversations(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
    )
    return AssistantConversationListResponse(
        items=[_map_conversation(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/conversations",
    response_model=AssistantConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    payload: AssistantConversationCreate,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AssistantConversationResponse:
    row = await supabase.create_assistant_conversation(
        company_id=tenant.company_id,
        title=payload.title,
        preferred_language=payload.preferred_language,
        active_quotation_id=payload.active_quotation_id,
        access_token=tenant.user.access_token,
    )
    if not isinstance(row, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create assistant conversation.",
        )
    return _map_conversation(row)


@router.get(
    "/conversations/{conversation_id}",
    response_model=AssistantConversationDetailResponse,
)
async def get_conversation(
    conversation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AssistantConversationDetailResponse:
    conv = await supabase.get_assistant_conversation(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
    )
    if not isinstance(conv, dict):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    msgs = await supabase.list_assistant_messages(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
    )
    pending = await supabase.get_pending_assistant_proposal(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
    )
    return AssistantConversationDetailResponse(
        conversation=_map_conversation(conv),
        messages=[_map_message(m) for m in msgs],
        pending_proposal=_map_proposal(pending) if isinstance(pending, dict) else None,
    )


@router.patch(
    "/conversations/{conversation_id}",
    response_model=AssistantConversationResponse,
)
async def update_conversation(
    conversation_id: UUID,
    payload: AssistantConversationUpdate,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AssistantConversationResponse:
    row = await supabase.update_assistant_conversation(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        title=payload.title,
        preferred_language=payload.preferred_language,
        active_quotation_id=payload.active_quotation_id,
        clear_active_quotation=payload.clear_active_quotation,
        is_archived=payload.is_archived,
        access_token=tenant.user.access_token,
    )
    if not isinstance(row, dict):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    return _map_conversation(row)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_conversation(
    conversation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> None:
    deleted = await supabase.delete_assistant_conversation(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
    )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=AssistantTurnResponse,
)
async def send_message(
    conversation_id: UUID,
    payload: AssistantMessageRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
    provider: AIProvider | None = Depends(get_ai_provider),
) -> AssistantTurnResponse:
    conv = await supabase.get_assistant_conversation(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
    )
    if not isinstance(conv, dict):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    qid_raw = payload.active_quotation_id or (UUID(str(conv["active_quotation_id"])) if conv.get("active_quotation_id") else None)
    quotation: dict[str, Any] | None = None
    if qid_raw is not None:
        q_row = await supabase.get_quotation_detail(
            company_id=tenant.company_id,
            quotation_id=qid_raw,
            access_token=tenant.user.access_token,
            include_internal_notes=False,
        )
        if isinstance(q_row, dict):
            quotation = q_row

    recent_msgs = await supabase.list_assistant_messages(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        access_token=tenant.user.access_token,
        limit=12,
    )

    result, references, mode, ai_requests, tokens_used, latency_ms = await run_assistant_turn(
        message=payload.message,
        preferred_language=payload.preferred_language or conv.get("preferred_language") or "auto",
        tenant=tenant,
        settings=settings,
        provider=provider,
        supabase=supabase,
        quotation=quotation,
        context_state=conv.get("context_state") if isinstance(conv.get("context_state"), dict) else {},
        recent_messages=recent_msgs,
        use_ai_fallback=payload.use_ai_fallback,
    )

    assistant_payload: dict[str, Any] = {
        "intent": result.intent,
        "references": [r.model_dump(mode="json") for r in references],
        "financial_summary": result.financial_summary,
        "clarification": result.clarification.model_dump(mode="json") if result.clarification else None,
        "warnings": result.warnings,
    }

    proposal_json: dict[str, Any] | None = None
    if result.actions and any(a.requires_confirmation for a in result.actions):
        proposal_json = {
            "target_quotation_id": str(qid_raw) if qid_raw else None,
            "expected_quotation_version": quotation.get("version") if isinstance(quotation, dict) else None,
            "action_batch": [a.model_dump(mode="json") for a in result.actions],
            "preview_summary": result.preview.model_dump(mode="json") if result.preview else {},
        }

    saved = await supabase.append_assistant_turn(
        company_id=tenant.company_id,
        conversation_id=conversation_id,
        user_content=payload.message,
        user_language=result.detected_language,
        client_message_id=payload.client_message_id,
        assistant_content=result.reply_text,
        assistant_payload=assistant_payload,
        orchestration_mode=mode,
        context_state=result.next_context_state,
        proposal_json=proposal_json,
        access_token=tenant.user.access_token,
    )
    if not isinstance(saved, dict) or not isinstance(saved.get("user_message"), dict):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to persist conversation turn.")

    prop_obj = saved.get("proposal")
    return AssistantTurnResponse(
        replayed=bool(saved.get("replayed")),
        user_message=_map_message(saved["user_message"]),
        assistant_message=_map_message(saved["assistant_message"]),
        proposal=_map_proposal(prop_obj) if isinstance(prop_obj, dict) else None,
        detected_language=result.detected_language,
        intent=result.intent,
        orchestration_mode=mode,
        clarification=result.clarification,
        references=references,
        financial_summary=result.financial_summary,
        warnings=result.warnings,
        ai_requests_made=ai_requests,
        tokens_used=tokens_used,
        latency_ms=latency_ms,
    )


@router.post(
    "/proposals/{proposal_id}/resolve",
    response_model=AssistantProposalResolveResponse,
)
async def resolve_proposal(
    proposal_id: UUID,
    payload: AssistantProposalResolveRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AssistantProposalResolveResponse:
    if payload.action in ("accept", "undo", "redo") and tenant.role not in EDITOR_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to modify quotations.",
        )

    prop = await supabase.get_assistant_proposal(
        company_id=tenant.company_id,
        proposal_id=proposal_id,
        access_token=tenant.user.access_token,
    )
    if not isinstance(prop, dict):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found.")

    actions_raw = (
        [a.model_dump(mode="json") for a in payload.edited_actions]
        if payload.edited_actions is not None
        else (prop.get("action_batch") if isinstance(prop.get("action_batch"), list) else [])
    )
    action_types = extract_action_types(actions_raw)
    target_qid = UUID(str(prop["target_quotation_id"])) if prop.get("target_quotation_id") else None
    new_header: dict[str, Any] | None = None
    new_sections: list[dict[str, Any]] | None = None
    new_items: list[dict[str, Any]] | None = None
    currency_code = "INR"
    expected_ver = payload.expected_quotation_version or prop.get("expected_quotation_version")

    # Prepare validated mutation payload for single-transaction PostgreSQL execution.
    # Undo/Redo snapshots are derived strictly inside PostgreSQL (NEVER client-supplied).
    if payload.action == "accept" and target_qid is not None:
        quotation = await supabase.get_quotation_detail(
            company_id=tenant.company_id,
            quotation_id=target_qid,
            access_token=tenant.user.access_token,
            include_internal_notes=False,
        )
        if not isinstance(quotation, dict):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target quotation not found.")
        currency_code = str(quotation.get("currency_code") or "INR")
        if str(quotation.get("status") or "").lower() in FINALIZED_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Finalized quotations are immutable. Create a new revision before applying changes.",
            )
        current_ver = int(quotation.get("version") or 1)
        is_same_replay_key = str(prop.get("client_action_id") or "") == str(payload.client_action_id)
        if not is_same_replay_key and expected_ver is not None and current_ver != int(expected_ver):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This quotation was modified since the proposal was created. Please refresh and review again.",
            )
        # Keep original expected_ver on replay so request_sha256 matches the committed execution
        if not is_same_replay_key:
            expected_ver = current_ver
        validated_actions = [AssistantAction.model_validate(a) for a in actions_raw]
        base_snapshot = build_draft_snapshot(quotation)
        target_snapshot, _ = apply_actions_to_snapshot(
            base_snapshot,
            validated_actions,
            client_action_id=str(payload.client_action_id),
            preserve_manual_rates=payload.preserve_manual_rates,
        )
        new_header = target_snapshot["header"]
        new_sections = target_snapshot["sections"]
        new_items = target_snapshot["items"]

    # Single PostgreSQL transaction: quotation mutation + DB-derived snapshots + audit log
    res = await supabase.execute_assistant_proposal_atomic(
        company_id=tenant.company_id,
        proposal_id=proposal_id,
        client_action_id=payload.client_action_id,
        operation=payload.action,
        expected_quotation_version=expected_ver,
        new_header=new_header,
        new_sections=new_sections,
        new_items=new_items,
        action_types=action_types,
        access_token=tenant.user.access_token,
    )
    if not isinstance(res, dict):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to execute proposal atomically.")

    saved_to_database = bool(res.get("saved_to_database"))
    applied_version = res.get("applied_quotation_version")
    replayed = bool(res.get("replayed"))
    updated_grand_total = res.get("updated_grand_total")
    applied_qid = UUID(str(res["applied_quotation_id"])) if res.get("applied_quotation_id") else target_qid

    # save_quotation_draft (0009) returns {id, quotation_number, version} without grand_total;
    # hydrate authoritative persisted total from public.quotations without modifying applied migrations.
    if saved_to_database and updated_grand_total is None and applied_qid is not None:
        fresh_q = await supabase.get_quotation_detail(
            company_id=tenant.company_id,
            quotation_id=applied_qid,
            access_token=tenant.user.access_token,
            include_internal_notes=False,
        )
        if isinstance(fresh_q, dict) and fresh_q.get("grand_total") is not None:
            updated_grand_total = str(fresh_q["grand_total"])

    return AssistantProposalResolveResponse(
        replayed=replayed,
        proposal_id=proposal_id,
        proposal_status=res.get("proposal_status") or ("saved" if saved_to_database else payload.action),
        applied_quotation_id=applied_qid,
        applied_quotation_version=applied_version,
        saved_to_database=saved_to_database,
        updated_grand_total=updated_grand_total,
        currency_code=currency_code,
        message=(
            "Action already processed (idempotent replay)."
            if replayed
            else (
                f"Changes applied and saved atomically to quotation (v{applied_version})."
                if saved_to_database and payload.action in ("accept", "redo")
                else (
                    f"Changes undone and prior quotation state restored atomically (v{applied_version})."
                    if saved_to_database and payload.action == "undo"
                    else f"Proposal {payload.action}ed successfully."
                )
            )
        ),
        warnings=[],
    )
