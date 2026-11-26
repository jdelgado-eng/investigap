from datetime import datetime, timedelta, timezone
from pathlib import Path
from investigap import storage, retention
from _helpers import isolate


def _paper(owner, sha, data=b"%PDF-1.7\nx"):
    return storage.save_paper({"id": sha, "sha256": sha, "filename": sha + ".pdf", "title": "T"}, data, owner=owner)


def test_each_user_only_sees_own_papers_and_cases(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    a = _paper("a@x.com", "same")
    b = _paper("b@x.com", "same")        # mismo PDF, otro usuario → registro y copia propios
    assert a["id"] != b["id"] and a["path"] != b["path"]
    assert [p["id"] for p in storage.list_papers("a@x.com")] == [a["id"]]
    assert [p["id"] for p in storage.list_papers("b@x.com")] == [b["id"]]
    case = storage.create_case({"titulo": "x"}, [a["id"]], owner="a@x.com")
    assert [c["id"] for c in storage.list_cases("a@x.com")] == [case["id"]]
    assert storage.list_cases("b@x.com") == []


def test_legacy_items_without_owner_stay_visible_and_are_never_purged(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    legacy = storage.save_paper({"id": "old", "sha256": "old", "filename": "o.pdf", "title": "T",
                                 "uploaded_at": "2020-01-01T00:00:00+00:00"}, b"%PDF-1.7\nx")
    assert legacy["id"] in [p["id"] for p in storage.list_papers("cualquiera@x.com")]
    retention.purge_expired(None, hours=1)
    assert storage.get_paper("old") is not None and Path(legacy["path"]).is_file()


class FakeGateway:
    def __init__(self): self.deleted = []
    def delete_store(self, store): self.deleted.append(store)


def test_expired_owned_material_is_purged_but_report_is_kept(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    paper = _paper("a@x.com", "p1")
    case = storage.create_case({"titulo": "x"}, [paper["id"]], owner="a@x.com")
    old = (datetime.now(timezone.utc) - timedelta(hours=100)).isoformat()
    storage.patch_case(case["id"], store="fileSearchStores/s", created_at=old, status="completo",
                       sections={"intro": "texto"})
    stored = storage.get_paper(paper["id"]); stored["uploaded_at"] = old; storage.save_paper(stored)
    gateway = FakeGateway()
    removed = retention.purge_expired(gateway, hours=72)
    assert removed == {"pdfs": 1, "stores": 1} and gateway.deleted == ["fileSearchStores/s"]
    after = storage.get_case(case["id"])
    assert after["store"] is None and after["purged"] and after["sections"] == {"intro": "texto"}
    assert storage.get_paper(paper["id"]) is None and not Path(paper["path"]).exists()


def test_recent_material_and_running_cases_are_kept(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    paper = _paper("a@x.com", "p1")
    case = storage.create_case({"titulo": "x"}, [paper["id"]], owner="a@x.com")
    storage.patch_case(case["id"], store="fileSearchStores/s")
    assert retention.purge_expired(FakeGateway(), hours=72) == {"pdfs": 0, "stores": 0}


def test_user_can_delete_own_data_only(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    mine, theirs = _paper("a@x.com", "p1"), _paper("b@x.com", "p2")
    assert retention.delete_user_data("a@x.com", None)["pdfs"] == 1
    assert storage.get_paper(mine["id"]) is None and storage.get_paper(theirs["id"]) is not None


def test_concurrent_patch_case_does_not_lose_updates(tmp_path, monkeypatch):
    import threading
    isolate(tmp_path, monkeypatch)
    case = storage.create_case({"titulo": "x"}, [])
    def worker(i):
        for j in range(5):
            case_now = storage.get_case(case["id"])
            storage.patch_case(case["id"], **{f"k{i}_{j}": True})
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    [t.start() for t in threads]; [t.join() for t in threads]
    final = storage.get_case(case["id"])
    assert all(final.get(f"k{i}_{j}") for i in range(4) for j in range(5))
