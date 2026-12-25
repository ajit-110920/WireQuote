"""Live Supabase integration test for Milestone 4.6 Conversational AI Assistant (migration 0025)."""

from concurrent.futures import ThreadPoolExecutor
import time
from uuid import uuid4

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


@pytest.mark.live_supabase
def test_live_assistant_atomic_execution_isolation_and_concurrency() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    base_url = settings.normalized_supabase_url or ""

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-")
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        headers_b = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        # Verify migration 0025 deployed remotely
        t0 = time.perf_counter()
        list_res = api_client.get("/api/v1/assistant/conversations", headers=headers_a)
        list_ms = round((time.perf_counter() - t0) * 1000, 1)
        assert list_res.status_code == 200, f"GET /assistant/conversations failed: {list_res.text}"

        # Ensure an isolated E2E customer exists
        cust_res = api_client.get("/api/v1/customers", headers=headers_a, params={"page_size": 1})
        assert cust_res.status_code == 200
        customers = cust_res.json().get("items") or []
        if customers:
            customer_id = customers[0]["id"]
        else:
            c_create = api_client.post(
                "/api/v1/customers",
                headers=headers_a,
                json={"customer_type": "business", "name": "WireQuote E2E M46 Customer"},
            )
            assert c_create.status_code == 201
            customer_id = c_create.json()["id"]

        # Create draft quotation with confidential internal note
        secret_note = f"M46 confidential internal note {uuid4().hex[:8]}"
        q_create = api_client.post(
            "/api/v1/quotations",
            headers=headers_a,
            json={
                "customer_id": customer_id,
                "title": "M46 Live Assistant Test Quotation",
                "quotation_date": "2026-12-25",
                "gst_pricing_mode": "exclusive",
                "tax_mode": "cgst_sgst",
                "discount_type": "none",
                "discount_value": "0",
                "internal_notes": secret_note,
                "items": [
                    {
                        "item_type": "custom",
                        "name": "2.5 sq mm Copper Wire",
                        "unit_name": "Meter",
                        "unit_symbol": "mtr",
                        "quantity": "100",
                        "unit_price": "50.00",
                        "discount_type": "none",
                        "discount_value": "0",
                        "tax_treatment": "taxable",
                        "gst_rate": "18",
                    }
                ],
            },
        )
        assert q_create.status_code == 201, f"Draft create failed: {q_create.text}"
        q_data = q_create.json()
        qid = q_data["id"]
        initial_total = q_data["grand_total"]
        assert int(q_data["version"]) == 1

        conv_id: str | None = None
        added_member_b = False
        try:
            # 1. Create, rename & list conversation
            t1 = time.perf_counter()
            c_res = api_client.post(
                "/api/v1/assistant/conversations",
                headers=headers_a,
                json={
                    "title": "M46 Live Test Conv",
                    "preferred_language": "auto",
                    "active_quotation_id": qid,
                },
            )
            create_ms = round((time.perf_counter() - t1) * 1000, 1)
            assert c_res.status_code == 201, c_res.text
            conv_id = c_res.json()["id"]

            rn_res = api_client.patch(
                f"/api/v1/assistant/conversations/{conv_id}",
                headers=headers_a,
                json={"title": "M46 Live Renamed"},
            )
            assert rn_res.status_code == 200
            assert rn_res.json()["title"] == "M46 Live Renamed"

            # 2. Cross-company user B MUST NOT read or mutate User A's conversation
            assert api_client.get(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_b).status_code == 403

            # 3. Send multilingual Hinglish command -> proposal bound to quotation v1
            msg_key = str(uuid4())
            t2 = time.perf_counter()
            turn_res = api_client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=headers_a,
                json={
                    "message": "Is quotation mein 5 percent discount lagao",
                    "active_quotation_id": qid,
                    "client_message_id": msg_key,
                },
            )
            turn_ms = round((time.perf_counter() - t2) * 1000, 1)
            assert turn_res.status_code == 200, turn_res.text
            turn = turn_res.json()
            assert turn["detected_language"] == "hinglish"
            assert turn["intent"] == "apply_discount"
            assert turn["ai_requests_made"] == 0
            prop = turn["proposal"]
            assert prop is not None
            prop_id = prop["id"]

            # 4. Duplicate client_message_id replays idempotently
            dup_turn = api_client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=headers_a,
                json={
                    "message": "Is quotation mein 5 percent discount lagao",
                    "active_quotation_id": qid,
                    "client_message_id": msg_key,
                },
            )
            assert dup_turn.status_code == 200
            assert dup_turn.json()["replayed"] is True

            # 5. Simultaneous acceptance race (2 concurrent requests, distinct keys) -> exactly 1 succeeds, 1 conflicts
            k1 = str(uuid4())
            k2 = str(uuid4())

            def _accept(key: str) -> int:
                return api_client.post(
                    f"/api/v1/assistant/proposals/{prop_id}/resolve",
                    headers=headers_a,
                    json={"action": "accept", "client_action_id": key, "expected_quotation_version": 1},
                ).status_code

            t3 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = sorted(list(pool.map(_accept, [k1, k2])))
            accept_ms = round((time.perf_counter() - t3) * 1000, 1)
            assert statuses == [200, 409], f"Expected [200, 409] on concurrent accept, got {statuses}"
            winning_key = (
                k1
                if api_client.post(
                    f"/api/v1/assistant/proposals/{prop_id}/resolve",
                    headers=headers_a,
                    json={"action": "accept", "client_action_id": k1, "expected_quotation_version": 1},
                ).status_code
                == 200
                else k2
            )

            # 6. Verify quotation persisted v2, grand_total decreased, & secret internal note PRESERVED
            q_after = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert int(q_after["version"]) == 2
            assert float(q_after["grand_total"]) < float(initial_total)
            assert q_after["internal_notes"] == secret_note

            # 7. Verify secret internal note NOT leaked in undo_snapshot / redo_snapshot via PostgREST
            p_rows = http.get(
                f"{base_url}/rest/v1/assistant_action_proposals",
                headers=_rest_headers(settings, token_a),
                params={"id": f"eq.{prop_id}", "select": "undo_snapshot,redo_snapshot"},
            )
            assert p_rows.status_code == 200
            raw_snap = p_rows.text
            assert secret_note not in raw_snap

            # 8. Reusing winning_key with DIFFERENT operation (undo) -> 409 IDEMPOTENCY_CONFLICT
            assert (
                api_client.post(
                    f"/api/v1/assistant/proposals/{prop_id}/resolve",
                    headers=headers_a,
                    json={"action": "undo", "client_action_id": winning_key},
                ).status_code
                == 409
            )

            # 9. Atomic Undo -> v3 restored to initial_total & internal note preserved
            u_res = api_client.post(
                f"/api/v1/assistant/proposals/{prop_id}/resolve",
                headers=headers_a,
                json={"action": "undo", "client_action_id": str(uuid4())},
            )
            assert u_res.status_code == 200, u_res.text
            assert u_res.json()["proposal_status"] == "undone"
            q_undone = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert int(q_undone["version"]) == 3
            assert q_undone["grand_total"] == initial_total
            assert q_undone["internal_notes"] == secret_note

            # 10. Atomic Redo -> v4 re-applies 5% discount & internal note preserved
            r_res = api_client.post(
                f"/api/v1/assistant/proposals/{prop_id}/resolve",
                headers=headers_a,
                json={"action": "redo", "client_action_id": str(uuid4())},
            )
            assert r_res.status_code == 200, r_res.text
            assert r_res.json()["proposal_status"] == "saved"
            q_redone = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert int(q_redone["version"]) == 4
            assert q_redone["internal_notes"] == secret_note

            # 11. Same-company viewer (User B) cannot read User A's private conversation or mutate
            m_add = http.post(
                f"{base_url}/rest/v1/company_members",
                headers={**_rest_headers(settings, token_a), "Prefer": "return=minimal"},
                json={"company_id": comp_a_id, "user_id": user_b_id, "role": "viewer", "is_active": True},
            )
            added_member_b = m_add.status_code in (200, 201)
            if added_member_b:
                assert api_client.get(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_b).status_code == 404
                assert (
                    api_client.post(
                        f"/api/v1/assistant/proposals/{prop_id}/resolve",
                        headers=headers_b,
                        json={"action": "undo", "client_action_id": str(uuid4())},
                    ).status_code
                    == 403
                )

            print(
                f"\n[M4.6 LIVE PERF] list_ms={list_ms} create_ms={create_ms} "
                f"turn_ms={turn_ms} concurrent_accept_ms={accept_ms} ai_calls=0"
            )
        finally:
            if added_member_b:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    headers=_rest_headers(settings, token_a),
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                )
            if conv_id:
                del_res = api_client.delete(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_a)
                assert del_res.status_code == 204
            api_client.post(f"/api/v1/quotations/{qid}/archive", headers=headers_a)
