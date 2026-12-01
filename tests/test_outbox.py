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


# ---- crash-recovery tests ----
import logging


def _ob(tmp_path):
    return Outbox(tmp_path / "ob", max_bytes=10**6)


def test_split_flush_state_is_finished_not_wedged(tmp_path):
    # power cut after data moved to sent/ but before sidecar moved
    ob = _ob(tmp_path)
    a = ob.add(_mk(tmp_path, "a.jpg"), {"n": 0})
    ob.add(_mk(tmp_path, "b.jpg"), {"n": 1})
    root = tmp_path / "ob"
    data = next((root / "pending").glob(f"{a}_*"))
    data.rename(root / "sent" / data.name)
    seen = []
    assert _ob(tmp_path).flush(lambda p, m: seen.append(m["n"]) or True) == 1
    assert seen == [1]
    assert (root / "sent" / f"{a}.json").exists()
    assert not (root / "pending" / f"{a}.json").exists()


def test_split_state_handled_by_flush_without_restart(tmp_path):
    ob = _ob(tmp_path)
    a = ob.add(_mk(tmp_path, "a.jpg"), {"n": 0})
    ob.add(_mk(tmp_path, "b.jpg"), {"n": 1})
    root = tmp_path / "ob"
    data = next((root / "pending").glob(f"{a}_*"))
    data.rename(root / "sent" / data.name)
    assert ob.flush(lambda p, m: True) == 1


def test_bad_sidecar_is_quarantined_and_does_not_block(tmp_path):
    ob = _ob(tmp_path)
    root = tmp_path / "ob"
    (root / "pending" / "00000000000000000001.json").write_text("{not json")
    ob.add(_mk(tmp_path, "a.jpg"), {"n": 7})
    seen = []
    assert ob.flush(lambda p, m: seen.append(m["n"]) or True) == 1
    assert seen == [7]
    assert not (root / "pending" / "00000000000000000001.json").exists()
    assert any((root / "bad").iterdir())


def test_startup_recovers_orphans_and_stale_tmp(tmp_path):
    ob = _ob(tmp_path)
    root = tmp_path / "ob"
    ob.add(_mk(tmp_path, "keep.jpg"), {"n": 1})
    orphan = root / "pending" / "00000000000000000005_lost.jpg"
    orphan.write_bytes(b"photo")
    # crash between move-into-incoming and final rename: only copy of the photo
    (root / "incoming").mkdir(exist_ok=True)
    (root / "incoming" / "00000000000000000007_inflight.jpg").write_bytes(b"only copy")
    # real photos whose own names end in .tmp/.part must never be treated as scratch
    (root / "pending" / "00000000000000000009_foo.tmp").write_bytes(b"a")
    (root / "pending" / "00000000000000000010_foo.part").write_bytes(b"b")
    (root / "pending" / "00000000000000000006.tmp").write_text("{")  # stale sidecar tmp
    # data whose sidecar is bad: quarantined, then adopted on the SAME startup
    (root / "pending" / "00000000000000000011_x.jpg").write_bytes(b"c")
    (root / "pending" / "00000000000000000011.json").write_text("garbage")
    # sidecar whose data never arrived
    (root / "pending" / "00000000000000000008.json").write_text(
        '{"meta": {}, "original_name": "g.jpg", "file": "00000000000000000008_g.jpg"}')
    ob2 = _ob(tmp_path)
    assert not (root / "pending" / "00000000000000000006.tmp").exists()
    sent = []
    assert ob2.flush(lambda p, m: sent.append(p.name) or True) == 6
    assert set(sent) == {
        "00000000000000000005_lost.jpg", "00000000000000000007_inflight.jpg",
        "00000000000000000009_foo.tmp", "00000000000000000010_foo.part",
        "00000000000000000011_x.jpg"} | {n for n in sent if n.endswith("_keep.jpg")}
    assert (root / "sent" / "00000000000000000007_inflight.jpg").read_bytes() == b"only copy"


def test_send_exception_and_bad_sidecar_are_logged(tmp_path, caplog):
    ob = _ob(tmp_path)
    item = ob.add(_mk(tmp_path, "a.jpg"), {})
    (tmp_path / "ob" / "pending" / "00000000000000000001.json").write_text("zzz")

    def send(p, m):
        raise OSError("wifi down")

    with caplog.at_level(logging.WARNING):
        assert ob.flush(send) == 0
    text = caplog.text
    assert item in text and "00000000000000000001" in text


def test_id_counter_seeded_from_existing_ids(tmp_path):
    ob = _ob(tmp_path)
    root = tmp_path / "ob"
    future = "09999999999999999999"
    (root / "sent" / f"{future}.json").write_text("{}")
    new = _ob(tmp_path).add(_mk(tmp_path, "a.jpg"), {})
    assert new > future
