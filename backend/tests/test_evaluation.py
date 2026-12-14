import csv
from io import StringIO
import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import evaluation, main, models, services
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def case_match(work_order_id: uuid.UUID, score: float = 0.8):
    vehicle = SimpleNamespace(brand="Renault", model="Clio")
    order = SimpleNamespace(
        id=work_order_id,
        vehicle=vehicle,
        diagnosis="Turbo hortumu kaçağı",
        actions="Hortum değiştirildi",
        result="Çekiş normale döndü",
    )
    return services.CaseMatch(order, "test", score, "hybrid")


def test_retrieval_metrics_calculate_hit_rate_and_mrr(monkeypatch):
    expected_first = uuid.uuid4()
    expected_second = uuid.uuid4()
    queries = [
        SimpleNamespace(
            id=uuid.uuid4(),
            name="Birinci",
            query_text="çekiş düşüklüğü",
            query_kind="colloquial",
            dtc_code=None,
            expected_work_order_id=expected_first,
        ),
        SimpleNamespace(
            id=uuid.uuid4(),
            name="İkinci",
            query_text="turbo basıncı",
            query_kind="general",
            dtc_code="P0299",
            expected_work_order_id=expected_second,
        ),
    ]
    unrelated = uuid.uuid4()

    def fake_search(_db, payload, _user_id):
        if payload.query == "çekiş düşüklüğü":
            return [case_match(expected_first), case_match(unrelated)]
        return [case_match(unrelated), case_match(expected_second)]

    monkeypatch.setattr(evaluation.services, "search_cases", fake_search)
    metrics, details, best_mode = evaluation.run_retrieval_evaluation(
        object(), queries, ["hybrid"], 5, uuid.uuid4()
    )

    assert metrics[0]["hit_rate"] == 1.0
    assert metrics[0]["mrr"] == 0.75
    assert [item["rank"] for item in details] == [1, 2]
    assert [(item["query_kind"], item["dtc_code"]) for item in details] == [("colloquial", None), ("general", "P0299")]
    assert best_mode == "hybrid"


def test_evidence_summary_reports_source_and_limitations():
    result = evaluation.build_evidence_summary([case_match(uuid.uuid4(), 0.9)])

    assert result["confidence"] in {"medium", "high"}
    assert "Turbo hortumu kaçağı" in result["summary"]
    assert "Hortum değiştirildi" in result["suggested_checks"]
    assert any("Nihai arıza" in item for item in result["limitations"])


def test_evidence_summary_handles_no_approved_cases():
    result = evaluation.build_evidence_summary([])

    assert result["confidence"] == "insufficient"
    assert result["confidence_score"] == 0
    assert result["suggested_checks"] == []


def test_saved_run_csv_preserves_query_snapshot_and_respects_workshop_roles(clients, monkeypatch):
    owner, employee = clients
    vehicle = create_vehicle(owner, "EVAL-CSV")
    order = create_order(owner, vehicle, "P0299", approved_by_mechanic=True)
    other = create_order(owner, vehicle, "P0299", approved_by_mechanic=True)
    query = checked(owner.post("/api/evaluation/queries", json={
        "name": "=Sorgu adı", "query_text": "@turboo arıza", "query_kind": "typo",
        "dtc_code": "p0299", "expected_work_order_id": order["id"],
    }), 201)
    assert owner.post("/api/evaluation/queries", json={
        "name": "Geçersiz", "query_text": "bir arıza", "query_kind": "invalid", "expected_work_order_id": order["id"],
    }).status_code == 422

    def fake_search(_db, payload, _owner_id):
        if payload.search_mode == "keyword":
            return [case_match(uuid.UUID(other["id"]))]
        if payload.search_mode == "hybrid":
            return [case_match(uuid.UUID(other["id"])), case_match(uuid.UUID(order["id"]))]
        return []

    monkeypatch.setattr(evaluation.services, "search_cases", fake_search)
    run = checked(owner.post("/api/evaluation/runs", json={"modes": ["keyword", "semantic", "hybrid"], "top_k": 5}), 201)
    assert all(row["query_text"] == query["query_text"] and row["query_kind"] == "typo" for row in run["details"])
    assert owner.delete(f"/api/evaluation/queries/{query['id']}").status_code == 204
    path = f"/api/evaluation/runs/{run['id']}/export.csv"
    assert TestClient(main.app).get(path).status_code == 401
    assert employee.get(path).status_code == 404
    response = owner.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == f'attachment; filename="ai-deney-{run["id"]}.csv"'
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))
    assert [row["outcome"] for row in rows] == ["miss", "no_results", "hit"]
    assert all(row["query_text"] == "'@turboo arıza" and row["query_name"] == "'=Sorgu adı" for row in rows)
    assert all(row["query_kind"] == "typo" and row["dtc_code"] == "P0299" for row in rows)
    assert rows[-1]["result_work_order_ids_in_rank_order"] == f"{other['id']}, {order['id']}"
    assert rows[-1]["rank"] == "2" and rows[-1]["mode_mrr"] == "0.5"

    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invite))
    assert employee.get(path).status_code == 200
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert employee.get(path).status_code == 403

    with main.SessionLocal.begin() as db:
        record = db.get(models.EvaluationRun, uuid.UUID(run["id"]))
        record.details_json = [
            {key: value for key, value in detail.items() if key not in {"query_text", "query_kind", "dtc_code"}}
            for detail in record.details_json
        ]
    legacy = checked(owner.get("/api/evaluation/runs"))[0]
    assert legacy["details"][0]["query_text"] is None and legacy["details"][0]["query_kind"] is None
    rows = list(csv.DictReader(StringIO(owner.get(path).content.decode("utf-8-sig"))))
    assert rows[0]["query_text"] == rows[0]["query_kind"] == rows[0]["dtc_code"] == ""
