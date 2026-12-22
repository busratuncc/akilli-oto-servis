from test_team_and_photos import checked, create_invite
from test_work_order_review import clients  # noqa: F401


PATH = "/api/workshop-queue/part-reminder-batches/saved-filters"


def test_saved_reminder_filters_are_personal_and_scoped_to_the_active_workshop(clients):
    owner, advisor = clients
    assert checked(owner.get(PATH)) == []
    criteria = {
        "start_date": "2026-12-19", "end_date": "2026-12-20",
        "outcome": "sent", "read_state": "read_late", "read_duration": "shortest",
        "min_read_seconds": 3600, "min_read_unit": "hours",
        "max_read_seconds": 7200, "max_read_unit": "minutes",
        "sort": "read_desc", "search": "  ARAÇ-01  ",
    }
    saved = checked(owner.post(PATH, json={"name": "  Geç okunanlar  ", "filters": criteria}), 201)
    assert saved["name"] == "Geç okunanlar"
    assert saved["filters"] == {**criteria, "search": "ARAÇ-01"}
    assert checked(owner.get(PATH)) == [saved]
    assert owner.post(PATH, json={"name": saved["name"], "filters": {"search": "ARAC-02"}}).status_code == 409

    own = checked(advisor.post(PATH, json={"name": saved["name"], "filters": {"min_read_seconds": 0}}), 201)
    assert own["filters"] == {"min_read_seconds": 0}
    assert checked(advisor.get(PATH)) == [own]
    assert advisor.delete(f"{PATH}/{saved['id']}").status_code == 404

    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(advisor.post("/api/team/accept", json=invite))
    assert checked(advisor.get(PATH)) == []
    assert advisor.delete(f"{PATH}/{own['id']}").status_code == 404
    assert advisor.delete(f"{PATH}/{saved['id']}").status_code == 404
    update = {"name": "Başka ad", "filters": {"outcome": "sent"}}
    assert advisor.put(f"{PATH}/{own['id']}", json=update).status_code == 404
    assert advisor.put(f"{PATH}/{saved['id']}", json=update).status_code == 404
    shared_workshop = checked(advisor.post(PATH, json={"name": saved["name"], "filters": {"outcome": "skipped"}}), 201)
    assert checked(advisor.get(PATH)) == [shared_workshop]
    assert checked(owner.get(PATH)) == [saved]
    assert advisor.delete(f"{PATH}/{shared_workshop['id']}").status_code == 204
    assert checked(advisor.get(PATH)) == []
    assert owner.delete(f"{PATH}/{saved['id']}").status_code == 204
    assert checked(owner.get(PATH)) == []


def test_update_saved_reminder_filter_preserves_id_and_replaces_criteria(clients):
    owner, other = clients
    first = checked(owner.post(PATH, json={
        "name": "Eski filtre", "filters": {"search": "ARAC-01", "read_duration": "shortest",
                                         "min_read_seconds": 3600, "min_read_unit": "hours"},
    }), 201)
    second = checked(owner.post(PATH, json={"name": "Diğer filtre", "filters": {"outcome": "skipped"}}), 201)
    url = f"{PATH}/{first['id']}"
    edited = {"name": "Yeni filtre", "filters": {"search": "ARAC-02", "max_read_seconds": 0}}
    assert other.put(url, json=edited).status_code == 404
    assert owner.put(url, json={**edited, "name": second["name"]}).status_code == 409
    assert owner.put(url, json={**edited, "filters": {"min_read_seconds": 120, "max_read_seconds": 60}}).status_code == 422
    assert owner.put(url, json={**edited, "filters": {}}).status_code == 422
    assert checked(owner.get(PATH)) == [second, first]

    updated = checked(owner.put(url, json=edited))
    assert updated == {
        **edited, "id": first["id"], "is_default": False, "is_shared": False, "is_owned": True, "revision": 2,
    }
    assert checked(owner.put(url, json=edited)) == updated
    assert checked(owner.get(PATH)) == [second, updated]


def test_saved_reminder_filters_reject_invalid_names_and_criteria(clients):
    owner, _ = clients
    for criteria in (
        {}, {"search": "  "}, {"max_read_unit": "hours"}, {"outcome": "other"},
        {"start_date": "2026-12-20", "end_date": "2026-12-19"},
        {"min_read_seconds": 2, "max_read_seconds": 1},
        {"min_read_seconds": -1}, {"max_read_seconds": 315537897600},
        {"technician_id": "invalid-id"},
    ):
        assert owner.post(PATH, json={"name": "Test", "filters": criteria}).status_code == 422
    for name in (" ", "a" * 81):
        assert owner.post(PATH, json={"name": name, "filters": {"search": "ARAC-01"}}).status_code == 422
    assert checked(owner.get(PATH)) == []


def test_default_reminder_filter_is_unique_personal_and_preserved_on_edit(clients):
    owner, advisor = clients

    def save(client, name, search):
        return checked(client.post(PATH, json={"name": name, "filters": {"search": search}}), 201)

    def choose(client, row, is_default=True):
        return client.put(f"{PATH}/{row['id']}/default", json={"is_default": is_default})

    def defaults(client):
        return [row["id"] for row in checked(client.get(PATH)) if row["is_default"]]

    first = save(owner, "İlk filtre", "ARAC-01")
    second = save(owner, "İkinci filtre", "ARAC-02")
    outsider = save(advisor, "Özel filtre", "ARAC-03")
    assert defaults(owner) == []
    assert choose(owner, first).status_code == 204
    assert choose(owner, first).status_code == 204
    assert choose(advisor, outsider).status_code == 204
    assert choose(owner, outsider).status_code == 404
    assert defaults(owner) == [first["id"]]

    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(advisor.post("/api/team/accept", json=invite))
    assert defaults(advisor) == []
    assert choose(advisor, first).status_code == 404
    assert choose(advisor, outsider).status_code == 404
    personal = save(advisor, "Atölye filtrem", "ARAC-04")
    assert choose(advisor, personal).status_code == 204
    assert choose(owner, second).status_code == 204
    assert choose(owner, first, False).status_code == 204
    assert defaults(owner) == [second["id"]]
    assert defaults(advisor) == [personal["id"]]

    edited = checked(owner.put(f"{PATH}/{second['id']}", json={"name": "Yeni ad", "filters": {"search": "ARAC-05"}}))
    assert edited["is_default"]
    assert choose(owner, second, False).status_code == 204
    assert defaults(owner) == []
    assert choose(owner, first).status_code == 204
    assert owner.delete(f"{PATH}/{first['id']}").status_code == 204
    assert defaults(owner) == []


def test_shared_reminder_filters_respect_workshop_roles_and_personal_defaults(clients):
    owner, teammate = clients
    payload = {"name": "Ekip filtresi", "filters": {"search": "ARAC-01", "outcome": "sent"}}
    personal = checked(owner.post(PATH, json=payload), 201)
    url = f"{PATH}/{personal['id']}"
    assert not personal["is_shared"]
    checked(owner.put(f"{url}/default", json={"is_default": True}), 204)
    checked(owner.put(f"{url}/sharing", json={"is_shared": True}), 204)
    assert checked(teammate.get(PATH)) == []
    assert teammate.put(f"{url}/sharing", json={"is_shared": False}).status_code == 404

    teammate_id = checked(teammate.get("/api/auth/me"))["user"]["id"]
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(teammate.post("/api/team/accept", json=invite))
    assert teammate.get(PATH).status_code == 403
    assert teammate.get("/api/workshop-queue/part-reminder-batches/export.pdf").status_code == 403
    checked(owner.patch(f"/api/team/members/{teammate_id}", json={"role": "advisor"}), 204)

    shared = checked(teammate.get(PATH))
    assert shared == [{**personal, "is_shared": True, "is_owned": False, "shared_by": "Test Workshop"}]
    assert teammate.put(f"{url}/default", json={"is_default": True}).status_code == 404
    assert teammate.put(f"{url}/sharing", json={"is_shared": False}).status_code == 404
    assert teammate.put(url, json={**payload, "name": "Başka ad"}).status_code == 404
    assert teammate.delete(url).status_code == 404

    adviser_filter = checked(teammate.post(PATH, json=payload), 201)
    checked(teammate.put(f"{PATH}/{adviser_filter['id']}/sharing", json={"is_shared": True}), 204)
    owned, received = sorted(checked(owner.get(PATH)), key=lambda row: not row["is_owned"])
    assert owned["id"] == personal["id"] and owned["is_default"]
    assert received["id"] == adviser_filter["id"] and not received["is_owned"]

    edit = {"name": "Güncel ekip filtresi", "filters": {"search": "ARAC-02"}}
    updated = checked(owner.put(url, json=edit))
    assert updated["is_shared"] and updated["is_default"]
    visible = next(row for row in checked(teammate.get(PATH)) if not row["is_owned"])
    assert (visible["name"], visible["filters"]) == (edit["name"], edit["filters"])

    checked(owner.put(f"{url}/sharing", json={"is_shared": False}), 204)
    assert [row["id"] for row in checked(teammate.get(PATH))] == [adviser_filter["id"]]
    checked(owner.put(f"{url}/sharing", json={"is_shared": True}), 204)
    checked(owner.delete(f"/api/team/members/{teammate_id}"), 204)
    assert checked(teammate.get(PATH)) == []
    assert [row["id"] for row in checked(owner.get(PATH))] == [personal["id"]]


def test_reminder_filter_copy_tracks_source_changes_without_overwriting_local_criteria(clients):
    owner, teammate = clients
    original = {"name": "Ekip", "filters": {"search": "ARAC-01", "min_read_seconds": 3600, "min_read_unit": "hours"}}
    source = checked(owner.post(PATH, json=original), 201)
    source_path = f"{PATH}/{source['id']}"
    payload = {
        "name": "Benim filtrem", "filters": {"search": "ARAC-02"},
        "source": {"id": source["id"], "revision": source["revision"]},
    }
    checked(owner.put(f"{source_path}/sharing", json={"is_shared": True}), 204)
    assert teammate.post(PATH, json=payload).status_code == 404
    assert owner.post(PATH, json=payload).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(teammate.post("/api/team/accept", json=invite))

    copy = checked(teammate.post(PATH, json=payload), 201)
    copy_path = f"{PATH}/{copy['id']}"
    assert copy["source"] == {"name": original["name"], "status": "current"}
    assert copy["filters"] == payload["filters"]
    assert not copy["is_shared"] and not copy["is_default"]
    versions = {"copy_revision": copy["revision"], "source_revision": source["revision"]}
    assert owner.get(f"{copy_path}/source").status_code == 404
    assert owner.put(f"{copy_path}/source", json=versions).status_code == 404
    assert teammate.get(f"{source_path}/source").status_code == 404
    assert teammate.put(f"{source_path}/source", json=versions).status_code == 404
    assert teammate.put(f"{copy_path}/source").status_code == 422
    checked(teammate.put(f"{copy_path}/default", json={"is_default": True}), 204)
    assert checked(owner.put(source_path, json=original))["revision"] == source["revision"]
    newer = {"name": "Güncel ekip filtresi", "filters": {"search": "ARAC-03", "sort": "read_desc"}}
    newer_source = checked(owner.put(source_path, json=newer))
    assert newer_source["revision"] == source["revision"] + 1
    assert checked(teammate.post(PATH, json={**payload, "name": "Eski kopya"}), 409)["detail"]["code"] == "reminder_filter_source_changed"

    def own_copy():
        return next(row for row in checked(teammate.get(PATH)) if row["id"] == copy["id"])

    assert own_copy()["source"] == {"name": newer["name"], "status": "updated"}
    assert own_copy()["filters"] == payload["filters"]
    preview = teammate.get(f"{copy_path}/source")
    assert preview.headers["Cache-Control"] == "private, no-store"
    assert checked(preview) == {
        "personal": {"name": copy["name"], "filters": copy["filters"], "revision": copy["revision"]},
        "source": {**newer, "revision": newer_source["revision"]},
    }
    assert teammate.put(f"{copy_path}/source", json=versions).status_code == 409
    assert own_copy()["filters"] == payload["filters"]
    versions["source_revision"] = newer_source["revision"]
    changed = checked(teammate.put(copy_path, json={"name": copy["name"], "filters": {"search": "ARAC-04"}}))
    assert changed["source"]["status"] == "updated"
    assert teammate.put(f"{copy_path}/source", json=versions).status_code == 409
    assert own_copy() == changed
    versions["copy_revision"] = checked(teammate.get(f"{copy_path}/source"))["personal"]["revision"]
    refreshed = checked(teammate.put(f"{copy_path}/source", json=versions))
    assert refreshed == {
        **changed, "filters": newer["filters"], "revision": changed["revision"] + 1,
        "source": {"name": newer["name"], "status": "current"},
    }
    assert teammate.put(f"{copy_path}/source", json=versions).status_code == 409
    versions["copy_revision"] = refreshed["revision"]
    assert checked(teammate.put(f"{copy_path}/source", json=versions)) == refreshed
    assert checked(owner.get(PATH)) == [newer_source]

    checked(owner.put(f"{source_path}/sharing", json={"is_shared": False}), 204)
    assert own_copy()["source"] == {"name": newer["name"], "status": "unavailable"}
    assert teammate.get(f"{copy_path}/source").status_code == 404
    assert teammate.put(f"{copy_path}/source", json=versions).status_code == 404
    checked(owner.delete(source_path), 204)
    assert own_copy() == {**refreshed, "source": {"name": newer["name"], "status": "unavailable"}}


def test_refresh_reminder_filter_merges_only_selected_fields_and_validates_the_result(clients):
    owner, teammate = clients
    original = {
        "start_date": "2026-05-01", "end_date": "2026-05-03", "search": "ARAC-01", "sort": "read_asc",
        "min_read_seconds": 60, "min_read_unit": "minutes", "max_read_seconds": 180, "max_read_unit": "minutes",
    }
    source = checked(owner.post(PATH, json={"name": "Ekip filtresi", "filters": original}), 201)
    source_path = f"{PATH}/{source['id']}"
    checked(owner.put(f"{source_path}/sharing", json={"is_shared": True}), 204)
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(teammate.post("/api/team/accept", json=invite))
    copy = checked(teammate.post(PATH, json={
        "name": "Kopyam", "filters": original, "source": {"id": source["id"], "revision": source["revision"]},
    }), 201)
    latest = {
        "start_date": "2026-05-05", "end_date": "2026-05-10", "search": "ARAC-02", "outcome": "sent",
        "min_read_seconds": 3600, "min_read_unit": "hours",
        "max_read_seconds": 7200, "max_read_unit": "hours",
    }
    source = checked(owner.put(source_path, json={"name": source["name"], "filters": latest}))
    url = f"{PATH}/{copy['id']}/source"
    revisions = {"copy_revision": copy["revision"], "source_revision": source["revision"]}
    for selection in ([], ["min_read_unit"], ["start_date"], ["min_read_seconds"]):
        assert teammate.put(url, json={**revisions, "fields": selection}).status_code == 422
        assert checked(teammate.get(url))["personal"]["filters"] == original

    updated = checked(teammate.put(url, json={
        **revisions, "fields": ["search", "outcome", "sort", "max_read_seconds"],
    }))
    assert updated["filters"] == {
        "start_date": original["start_date"], "end_date": original["end_date"],
        "search": latest["search"], "outcome": "sent",
        "min_read_seconds": 60, "min_read_unit": "minutes", "max_read_seconds": 7200, "max_read_unit": "hours",
    }
    assert updated["name"] == copy["name"]
    assert updated["source"]["status"] == "current"
    assert checked(owner.get(PATH)) == [source]
