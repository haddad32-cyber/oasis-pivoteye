import json

from pivoteye.node.outbox import Outbox


def _mk(tmp_path, name, size=10):
    p = tmp_path / "src" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"x" * size)
    return p


def test_add_moves_file_and_writes_sidecar(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=10**6)
    src = _mk(tmp_path, "a.jpg")
    item_id = ob.add(src, {"k": 1})
    assert not src.exists()
    side = json.loads((tmp_path / "ob" / "pending" / f"{item_id}.json").read_text())
    assert side["meta"] == {"k": 1}
    assert side["original_name"] == "a.jpg"
    assert (tmp_path / "ob" / "pending" / side["file"]).exists()


def test_ids_unique_and_sorted(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=10**6)
    ids = [ob.add(_mk(tmp_path, f"{i}.jpg"), {}) for i in range(50)]
    assert len(set(ids)) == 50
    assert ids == sorted(ids)


def test_flush_moves_to_sent(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=10**6)
    ob.add(_mk(tmp_path, "a.jpg"), {"n": 1})
    ob.add(_mk(tmp_path, "b.jpg"), {"n": 2})
    calls = []

    def send(path, meta):
        assert path.exists() and path.parent.name == "pending"
        calls.append(meta["n"])
        return True

    assert ob.flush(send) == 2
    assert calls == [1, 2]
    assert list((tmp_path / "ob" / "pending").iterdir()) == []
    assert len(list((tmp_path / "ob" / "sent").iterdir())) == 4


def test_flush_stops_on_failure(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=10**6)
    for n in range(3):
        ob.add(_mk(tmp_path, f"{n}.jpg"), {"n": n})
    seen = []

    def send(path, meta):
        seen.append(meta["n"])
        return meta["n"] != 1

    assert ob.flush(send) == 1
    assert seen == [0, 1]  # stopped at first failure
    assert len(list((tmp_path / "ob" / "pending").glob("*.json"))) == 2


def test_flush_exception_counts_as_failure(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=10**6)
    ob.add(_mk(tmp_path, "a.jpg"), {})

    def send(path, meta):
        raise OSError("wifi down")

    assert ob.flush(send) == 0
    assert len(list((tmp_path / "ob" / "pending").glob("*.json"))) == 1


def test_prune_never_deletes_pending(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=1024)
    for n in range(3):
        ob.add(_mk(tmp_path, f"{n}.jpg", 1024), {})
    assert ob.prune() == 0
    assert len(list((tmp_path / "ob" / "pending").glob("*.jpg"))) == 3


def test_prune_deletes_oldest_sent_first(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=2500)
    ids = [ob.add(_mk(tmp_path, f"{n}.jpg", 1000), {}) for n in range(3)]
    assert ob.flush(lambda p, m: True) == 3
    deleted = ob.prune()
    assert deleted >= 2  # oldest item (data + sidecar) removed
    sent = [p.name for p in (tmp_path / "ob" / "sent").iterdir()]
    assert not any(n.startswith(ids[0]) for n in sent)
    assert any(n.startswith(ids[2]) for n in sent)
    total = sum(p.stat().st_size for p in (tmp_path / "ob").rglob("*") if p.is_file())
    assert total <= 2500


def test_prune_counts_pending_but_spares_it(tmp_path):
    ob = Outbox(tmp_path / "ob", max_bytes=1500)
    ob.add(_mk(tmp_path, "s.jpg", 1000), {})
    ob.flush(lambda p, m: True)
    ob.add(_mk(tmp_path, "p.jpg", 1000), {})
    ob.prune()
    assert list((tmp_path / "ob" / "sent").iterdir()) == []
    assert len(list((tmp_path / "ob" / "pending").glob("*.jpg"))) == 1
