from datetime import datetime, timedelta, timezone

from test_repeat_faults import set_times
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def setup_return(owner):
    vehicle = create_vehicle(owner, "WARRANTY-01")
    previous = create_order(owner, vehicle, "P0300", status="completed")
    alternate = create_order(owner, vehicle, "P0300", status="completed")
    now = datetime.now(timezone.utc) - timedelta(minutes=1)
    set_times(previous, now - timedelta(days=10), now - timedelta(days=9))
    set_times(alternate, now - timedelta(days=20), now - timedelta(days=19))
    current = create_order(owner, vehicle, "P0300", status="inspection")
    set_times(current, now)
    path = f"/api/work-orders/{current['id']}/repeat-fault"
    review = checked(owner.put(path, json={
        "previous_order_id": previous["id"], "decision": "confirmed", "repeat_reason": "Aynı ses yeniden oluştu", "version": None,
    }))
    return previous, alternate, current, review, now


def test_advisor_records_previous_terms_and_reasoned_warranty_decision(clients):
    owner, advisor = clients
    previous, _, current, review, now = setup_return(owner)
    terms_path = f"/api/work-orders/{previous['id']}/warranty-terms"
    decision_path = f"/api/quality/repeat-repairs/{current['id']}/warranty"
    assert advisor.get(terms_path).status_code == 404
    assert advisor.put(decision_path, json={
        "previous_order_id": previous["id"], "repeat_review_version": review["reviewed_at"],
        "terms_revision": 0, "revision": 0, "status": "covered", "reason": "Parça arızası",
    }).status_code == 404
    _, token = create_invite(owner, "shop2@example.com", "advisor")
    advisor_user = checked(advisor.post("/api/team/accept", json=token))["user"]
    assert checked(advisor.get(terms_path))["revision"] == 0
    assert advisor.put(f"/api/work-orders/{current['id']}/warranty-terms", json={"labor_terms": "Test koşulları"}).status_code == 409
    terms = checked(advisor.put(terms_path, json={
        "part_terms": " Üretim hataları kapsamında ", "part_valid_until": (now + timedelta(days=30)).date().isoformat(),
        "labor_terms": "Montaj hataları kapsamında", "labor_valid_until": (now - timedelta(days=1)).date().isoformat(),
        "revision": 0,
    }))
    assert terms["revision"] == 1 and terms["part_terms"] == "Üretim hataları kapsamında"
    payload = {
        "previous_order_id": previous["id"], "repeat_review_version": review["reviewed_at"],
        "terms_revision": 1, "revision": 0, "status": "partial", "reason": " Parça kabul edildi, işçilik süresi dolmuş. ",
    }
    assert advisor.put(decision_path, json={**payload, "reason": "   "}).status_code == 422
    assert advisor.put(decision_path, json={**payload, "status": "invalid"}).status_code == 422
    assert advisor.put(decision_path, json={**payload, "terms_revision": 0}).status_code == 409
    assert advisor.put(decision_path, json={**payload, "previous_order_id": current["id"]}).status_code == 409
    decision = checked(advisor.put(decision_path, json=payload))
    assert decision["decided_by_name"] == advisor_user["full_name"]
    assert decision["reason"] == payload["reason"].strip()
    assert decision["decided_at"] and decision["revision"] == 1
    assert advisor.put(decision_path, json={**payload, "status": "covered"}).status_code == 409

    def quality():
        return checked(advisor.get("/api/quality/repeat-repairs"))["rows"][0]

    assert quality()["warranty_terms"] == terms
    assert quality()["warranty_decision"] == decision
    revised_terms = checked(owner.put(terms_path, json={**terms, "labor_terms": "Montaj ve bağlantılar"}))
    assert revised_terms["revision"] == 2
    assert quality()["warranty_decision"]["terms_revision"] == 1
    assert advisor.put(decision_path, json={**payload, "revision": 1}).status_code == 409
    revised_decision = checked(advisor.put(decision_path, json={
        **payload, "revision": 1, "terms_revision": 2, "status": "covered", "reason": "Montaj hatası doğrulandı.",
    }))
    assert quality()["warranty_decision"] == revised_decision
    checked(owner.patch(f"/api/team/members/{advisor_user['id']}", json={"role": "mechanic"}), 204)
    assert quality()["warranty_decision"]["status"] == "covered"
    assert advisor.put(terms_path, json=revised_terms).status_code == 403
    assert advisor.put(decision_path, json=payload).status_code == 403


def test_relink_discards_decision_for_old_repair_and_keeps_audit_history(clients):
    owner, _ = clients
    previous, alternate, current, review, _ = setup_return(owner)
    decision_path = f"/api/quality/repeat-repairs/{current['id']}/warranty"
    payload = {
        "previous_order_id": previous["id"], "repeat_review_version": review["reviewed_at"], "terms_revision": 0,
        "revision": 0, "status": "under_review", "reason": "Garanti koşulları araştırılıyor",
    }
    saved = checked(owner.put(decision_path, json=payload))
    assert checked(owner.put(decision_path, json={**payload, "revision": saved["revision"]})) == saved
    relinked = checked(owner.put(f"/api/work-orders/{current['id']}/repeat-fault", json={
        "previous_order_id": alternate["id"], "decision": "confirmed", "repeat_reason": "Önceki bağlantı düzeltildi.",
        "version": review["reviewed_at"],
    }))
    row = checked(owner.get("/api/quality/repeat-repairs"))["rows"][0]
    assert row["previous_order_id"] == alternate["id"] and row["warranty_decision"] is None
    assert owner.put(decision_path, json=payload).status_code == 409
    current_decision = checked(owner.put(decision_path, json={
        **payload, "previous_order_id": alternate["id"], "repeat_review_version": relinked["reviewed_at"],
        "status": "not_covered", "reason": "Başka bir parçanın arızası.",
    }))
    assert current_decision["revision"] == 1
    events = checked(owner.get("/api/auth/activity"))
    assert len([event for event in events if event["event_type"] == "work_order.return_warranty_decided"]) == 2
    checked(owner.patch(f"/api/work-orders/{current['id']}", json={"status": "cancelled"}))
    assert owner.put(decision_path, json=payload).status_code == 409
    assert checked(owner.get("/api/quality/repeat-repairs"))["rows"] == []
