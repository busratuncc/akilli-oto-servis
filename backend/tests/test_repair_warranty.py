import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
from uuid import UUID

import pytest

from app import main, models, scheduling
from test_financial_pdf import pdf_pages
from test_repeat_faults import distribution_widths, set_times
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


def test_warranty_filter_matches_quality_summary_and_both_export_formats(clients):
    owner, outsider = clients
    previous, _, current, _, now = setup_return(owner)
    path = "/api/quality/repeat-repairs"
    codes = {}
    reasons = {
        "covered": "Parça değişimi onaylandı.\nMontaj işçiliği de kapsamda.",
        "partial": '=HYPERLINK("örnek")',
        "not_covered": "Yeni sorun önceki onarımdan bağımsız.",
        "under_review": "Parça tedarikçisinin yanıtı bekleniyor.",
        "unrecorded": "",
    }
    labels = {
        "covered": "Garanti kapsamında",
        "partial": "Kısmen garanti kapsamında",
        "not_covered": "Garanti dışında",
        "under_review": "İnceleme gerekiyor",
        "unrecorded": "Karar kaydedilmemiş",
    }
    filename_suffixes = {
        "covered": "garanti-kapsaminda",
        "partial": "kismen-garanti-kapsaminda",
        "not_covered": "garanti-disinda",
        "under_review": "garanti-inceleme-gerekiyor",
        "unrecorded": "garanti-karari-kaydedilmemis",
    }
    for status, reason in reasons.items():
        visit = create_order(owner, current["vehicle_id"], "P0300")
        set_times(visit, now)
        review = checked(owner.put(f"/api/work-orders/{visit['id']}/repeat-fault", json={
            "previous_order_id": previous["id"], "decision": "confirmed", "repeat_reason": "Garanti filtre testi", "version": None,
        }))
        if reason:
            checked(owner.put(f"{path}/{visit['id']}/warranty", json={
                "previous_order_id": previous["id"], "repeat_review_version": review["reviewed_at"],
                "terms_revision": 0, "revision": 0, "status": status, "reason": reason,
            }))
        codes[status] = visit["id"]

    filters = {"vehicle_id": current["vehicle_id"], "reason": "FİLTRE TESTİ", "reason_status": "recorded"}
    all_statuses = checked(owner.get(path, params={**filters, "limit": 1}))
    assert len(all_statuses["rows"]) == 1 and all_statuses["has_more"]
    assert all_statuses["summary"]["warranty_counts"] == dict.fromkeys(labels, 1)
    overall_csv = owner.get(f"{path}/export.csv", params=filters)
    overall_rows = list(csv.reader(StringIO(overall_csv.content.decode("utf-8-sig"))))
    overall_summary = {row[0]: row[1] for row in overall_rows[overall_rows.index([]) + 1:]}
    assert {label: overall_summary[label] for label in labels.values()} == dict.fromkeys(labels.values(), "1")
    assert [overall_summary[f"{label} (%)"] for label in labels.values()] == ["20.0"] * len(labels)
    overall_document = owner.get(f"{path}/export.pdf", params=filters)
    overall_filename = "kalite-takibi-arac-WARRANTY-01-neden-kaydedildi-arama-FILTRE-TESTI"
    overall_text = " ".join(" ".join(pdf_pages(overall_document, overall_filename)).split())
    assert f"Garanti durumuna göre iş sayısı {' '.join(labels.values())} {' '.join(['1 · %20'] * len(labels))}" in overall_text
    assert distribution_widths(overall_document, track_y=0) == pytest.approx([1 / len(labels)] * len(labels))
    for status, label in labels.items():
        params = {**filters, "warranty_status": status}
        filename = f"kalite-takibi-arac-WARRANTY-01-neden-kaydedildi-{filename_suffixes[status]}-arama-FILTRE-TESTI"
        listing = checked(owner.get(path, params=params))
        assert [record["work_order_id"] for record in listing["rows"]] == [codes[status]]
        assert listing["summary"]["reason_recorded_count"] == 1
        assert listing["summary"]["vehicle_count"] == 1
        counts = {key: int(key == status) for key in labels}
        assert listing["summary"]["warranty_counts"] == dict.fromkeys(labels, 1)

        response = owner.get(f"{path}/export.csv", params=params)
        assert response.status_code == 200
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}.csv"'
        records = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        assert records[0][-2:] == ["Garanti durumu", "Garanti kararı gerekçesi"]
        code = f"SE-{codes[status][:6].upper()}"
        assert records[1][2] == code
        assert records[1][-2:] == [label, "'" + reasons[status] if status == "partial" else reasons[status]]
        assert records[2] == []
        summary = {row[0]: row[1] for row in records[3:]}
        assert summary["Toplam iş sayısı"] == "1"
        assert summary["Garanti durumu filtresi"] == label
        assert {name: summary[name] for name in labels.values()} == {labels[key]: str(count) for key, count in counts.items()}
        assert [summary[f"{name} (%)"] for name in labels.values()] == [
            "100.0" if count else "0.0" for count in counts.values()
        ]

        document = owner.get(f"{path}/export.pdf", params=params)
        text = " ".join(" ".join(pdf_pages(document, filename)).split())
        assert f"Garanti durumu filtresi · {label}" in text
        count_row = " ".join(f"{count} · %{100 if count else 0}" for count in counts.values())
        assert f"Garanti durumuna göre iş sayısı {' '.join(labels.values())} {count_row}" in text
        assert distribution_widths(document, track_y=0) == [1]
        assert "Garanti kararı gerekçesi" in text
        assert code in text
        assert all(f"SE-{other[:6].upper()}" not in text for other in codes.values() if other != codes[status])
        # PDF extraction may insert whitespace when a long token wraps in a cell.
        assert "".join(reasons[status].split()) in "".join(text.split())

    return_day = now.astimezone(scheduling.WORKSHOP_TIMEZONE).date().isoformat()
    recorded_day = datetime.now(scheduling.WORKSHOP_TIMEZONE).date().isoformat()
    return_dates = {"start_date": return_day, "end_date": return_day}
    recorded_dates = {"recorded_start_date": return_day, "recorded_end_date": recorded_day}
    return_suffix = f"donus-{return_day}_{return_day}"
    recorded_suffix = f"kayit-{return_day}_{recorded_day}"
    for extension in ("pdf", "csv"):
        for dates, suffix in (
            ({"start_date": return_day}, f"donus-baslangic-{return_day}"),
            ({"end_date": return_day}, f"donus-bitis-{return_day}"),
            ({"recorded_start_date": return_day}, f"kayit-baslangic-{return_day}"),
            ({"recorded_end_date": recorded_day}, f"kayit-bitis-{recorded_day}"),
            (return_dates, return_suffix),
            (recorded_dates, recorded_suffix),
            ({**return_dates, **recorded_dates}, f"{return_suffix}-{recorded_suffix}"),
        ):
            report = owner.get(f"{path}/export.{extension}", params={
                **filters, "warranty_status": "not_covered", "language": "en", **dates,
            })
            assert report.status_code == 200
            filename = f"kalite-takibi-arac-WARRANTY-01-neden-kaydedildi-{suffix}-garanti-disinda-arama-FILTRE-TESTI"
            assert report.headers["content-disposition"] == f'attachment; filename="{filename}.{extension}"'

    for endpoint in (path, f"{path}/export.csv", f"{path}/export.pdf"):
        assert owner.get(endpoint, params={"warranty_status": "invalid"}).status_code == 422
    assert checked(outsider.get(path, params={"warranty_status": "covered"}))["rows"] == []
    empty = checked(owner.get(path, params={**filters, "warranty_status": "unrecorded", "end_date": "2000-01-01"}))
    assert empty["rows"] == [] and empty["summary"]["reason_recorded_count"] == 0
    assert empty["summary"]["warranty_counts"] == dict.fromkeys(labels, 0)


def test_quality_filenames_keep_the_full_owned_vehicle_code_and_filters(clients):
    owner, outsider = clients
    code = 'ÇAĞRI / 01 "' + "X" * 20
    assert len(code) == 32
    vehicle_id = create_vehicle(owner, code)
    setup_return(owner)
    reviewer_id = checked(owner.get("/api/auth/me"))["user"]["id"]
    reviewer_name = "Çağrı / Usta " + "Y" * 100
    with main.SessionLocal.begin() as db:
        db.get(models.User, UUID(reviewer_id)).full_name = reviewer_name
    params = {
        "vehicle_id": vehicle_id, "reviewer_id": reviewer_id, "reason_status": "recorded", "warranty_status": "under_review",
        "start_date": "2026-10-01", "end_date": "2026-10-31",
        "recorded_start_date": "2026-11-01", "recorded_end_date": "2026-11-30",
    }
    suffix = "neden-kaydedildi-donus-2026-10-01_2026-10-31-kayit-2026-11-01_2026-11-30-garanti-inceleme-gerekiyor"
    for extension in ("pdf", "csv"):
        path = f"/api/quality/repeat-repairs/export.{extension}"
        for client, vehicle_part in ((owner, f"-arac-CAGRI-01-{'X' * 20}"), (outsider, "")):
            response = client.get(path, params=params)
            assert response.status_code == 200, response.text
            stem = f"kalite-takibi{vehicle_part}-{suffix}"
            if client is owner:
                reviewer_part = ("-usta-Cagri-Usta-" + "Y" * 100)[:196 - len(stem)]
                stem += reviewer_part
                assert len(stem) == 196
            assert response.headers["content-disposition"] == (
                f'attachment; filename="{stem}.{extension}"'
            )
        search = "Bağlantı / " + "Z" * 180
        response = owner.get(path, params={**params, "reason": search})
        assert response.status_code == 200, response.text
        stem = f"kalite-takibi-arac-CAGRI-01-{'X' * 20}-{suffix}"
        assert response.headers["content-disposition"] == (
            f'attachment; filename="{stem}-usta-Cagri-Usta-YYYYYYY-arama-Baglanti-ZZZZZZZZ.{extension}"'
        )
