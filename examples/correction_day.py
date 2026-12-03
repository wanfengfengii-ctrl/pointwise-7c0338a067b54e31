import json
import sys
from contextlib import closing
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory

from desk.http_service import connect_workshop
from tests.http_fixture import Listener, issue_payload


def expect(client, status, method, path, payload=None):
    observed, body = client.request(method, path, payload)
    if observed != status:
        raise AssertionError((method, path, status, observed, body))
    return body


def publish(client, target_id):
    draft = expect(client, 201, "POST", "/drafts", {
        "paragraphs": [{"id": "A", "text": "翻页练习"}, {"id": target_id, "text": "练习"}],
        "references": [{"id": "r", "source": "A", "target": target_id}],
    })
    proof = expect(client, 201, "POST", "/proofs", {
        "draft_id": draft["id"],
        "pages": [{"slot": "1", "paragraph_ids": ["A"]},
                  {"slot": "2", "paragraph_ids": [target_id]}],
    })
    return expect(client, 201, "POST", "/impressions", {
        "proof_id": proof["id"], "request_id": f"sign-{target_id}",
    })


def seed_v1(press_path, classroom_path):
    press_path, classroom_path = Path(press_path), Path(classroom_path)
    if press_path.resolve() == classroom_path.resolve() or press_path.exists() or classroom_path.exists():
        raise ValueError("fixture requires two distinct new database paths")
    with Listener(press_path) as client:
        old = publish(client, "X")
        new = publish(client, "Y")
        copies = {
            reader: expect(client, 200, "POST", "/issues",
                           issue_payload(old["id"], f"issue-{reader}", reader))["copy_id"]
            for reader in ("jia", "yi", "bing")
        }
    with closing(connect_workshop(press_path)) as source, closing(connect_workshop(classroom_path)) as dest:
        source.backup(dest)
    return {"old": old, "new": new, "copies": copies, "reference_id": "r"}


def review_count(path):
    with closing(connect_workshop(path)) as db:
        return db.execute("SELECT COUNT(*) FROM reading_reviews").fetchone()[0]


def run_v1(press_path, classroom_path):
    seeded = seed_v1(press_path, classroom_path)
    target_ids = []
    for name, expected_id in (("old", "X"), ("new", "Y")):
        printed = seeded[name]
        assert printed["preflight"]["ok"], printed
        reference, = printed["edition"]["references"]
        assert reference["id"] == "r" and reference["source_id"] == "A", reference
        assert reference["target"] == {"slot": "2", "marker": 1}, reference
        assert reference["target_id"] == expected_id, reference
        target_ids.append(reference["target_id"])

    copy_id = seeded["copies"]["jia"]
    path = f"/copies/{copy_id}/references/r"
    with Listener(press_path, "press") as press, Listener(classroom_path, "desk") as classroom:
        first = expect(classroom, 200, "GET", path)
        press.stop()
        second = expect(classroom, 200, "GET", path)
    for reading in (first, second):
        assert reading["target_id"] == "X" and reading["target_paragraph"]["text"] == "练习", reading
        assert reading["target"] == {"slot": "2", "marker": 1}, reading
        assert reading["target_origin"]["impression_id"] == seeded["old"]["id"], reading
    assert first["review_id"] != second["review_id"], (first, second)
    counts = [review_count(press_path), review_count(classroom_path)]
    assert counts == [0, 2], counts
    return {"signed_targets": target_ids, "old_lookup_target": second["target_id"],
            "review_ids": [first["review_id"], second["review_id"]],
            "press_and_classroom_review_counts": counts}


def run_correction_day(press_path, classroom_path):
    """Full CORRECTIONS.md sample: 甲 delivered X before enablement with the
    success reply lost; 乙 only prepared a ticket and then returned unused;
    after install 丙 newly delivers Y while the press is stopped; the signed
    list contains only 甲's copy and 甲's original old reading receipt."""
    seeded = seed_v1(press_path, classroom_path)
    old, new, copies = seeded["old"], seeded["new"], seeded["copies"]
    reference_id = seeded["reference_id"]

    lost = {"armed": True}

    def lose_jia_reply(path, status, result):
        if (lost["armed"] and status == 200
                and path.startswith("/lesson-reads/") and path.endswith("/finish")
                and isinstance(result, dict) and result.get("copy_id") == copies["jia"]):
            lost["armed"] = False
            return True
        return False

    with Listener(press_path, "press") as press, \
            Listener(classroom_path, "desk", before_reply=lose_jia_reply) as desk:
        jia = expect(desk, 201, "POST", "/lesson-reads", {
            "request_id": "day-read-jia", "copy_id": copies["jia"], "reference_id": reference_id})
        jia_finish = f"/lesson-reads/{jia['read_id']}/finish"
        try:
            desk.request("POST", jia_finish, {"outcome": "delivered"})
        except RemoteDisconnected:
            pass
        else:
            raise AssertionError("expected the lost 甲 finish reply to drop the connection")
        jia_done = expect(desk, 200, "POST", jia_finish, {"outcome": "delivered"})
        assert jia_done["receipt"]["impression_id"] == old["id"]
        assert jia_done["receipt"]["target_id"] == "X"
        assert jia_done["receipt"]["target"] == {"slot": "2", "marker": 1}

        yi = expect(desk, 201, "POST", "/lesson-reads", {
            "request_id": "day-read-yi", "copy_id": copies["yi"], "reference_id": reference_id})

        corr = expect(press, 201, "POST", "/corrections", {
            "request_id": "day-correction",
            "old_impression_id": old["id"],
            "reference_id": reference_id,
            "new_impression_id": new["id"],
        })
        assert corr["correction_id"] == "correction-1"
        assert corr["old"]["reference_id"] == reference_id
        assert corr["old"]["source_id"] == "A" and corr["new"]["source_id"] == "A"
        assert corr["old"]["target_id"] == "X" and corr["new"]["target_id"] == "Y"
        assert corr["old"]["target"] == corr["new"]["target"] == {"slot": "2", "marker": 1}

        installed = expect(desk, 200, "POST", "/lesson-corrections/install", corr)
        assert installed["correction_id"] == corr["correction_id"]
        assert expect(desk, 200, "POST", "/lesson-corrections/install", corr) == installed

        bing = expect(desk, 201, "POST", "/lesson-reads", {
            "request_id": "day-read-bing", "copy_id": copies["bing"], "reference_id": reference_id})
        press.stop()
        bing_done = expect(desk, 200, "POST", f"/lesson-reads/{bing['read_id']}/finish",
                           {"outcome": "delivered"})
        assert bing_done["receipt"]["impression_id"] == new["id"]
        assert bing_done["receipt"]["target_id"] == "Y"
        assert bing_done["receipt"]["target_text"] == "练习"

        yi_done = expect(desk, 200, "POST", f"/lesson-reads/{yi['read_id']}/finish",
                         {"outcome": "unused"})
        assert yi_done["outcome"] == "unused" and "receipt" not in yi_done

        closure = expect(desk, 200, "GET",
                         f"/lesson-corrections/{corr['correction_id']}/closure")
        assert [group["copy_id"] for group in closure["copies"]] == [copies["jia"]]
        assert closure["copies"][0]["receipts"] == [jia_done["receipt"]]

    with Listener(press_path, "press") as press2:
        pending = press2.request("POST", f"/corrections/{corr['correction_id']}/close",
                                 {"closure": None})
        assert pending[0] == 202, pending
        closed = expect(press2, 200, "POST", f"/corrections/{corr['correction_id']}/close",
                        {"closure": closure})
        assert closed["copies"] == closure["copies"]
        replay = expect(press2, 200, "POST", f"/corrections/{corr['correction_id']}/close",
                        {"closure": closure})
        assert replay == closed
        record = expect(press2, 200, "GET", f"/corrections/{corr['correction_id']}")
        assert record["copies"] == closed["copies"]

    with Listener(classroom_path, "desk") as desk2:
        lookup = expect(desk2, 200, "GET",
                        f"/copies/{copies['jia']}/references/{reference_id}")
        assert lookup["target_id"] == "X"
        assert lookup["target_paragraph"]["text"] == "练习"

    return {
        "scenario": "correction_day",
        "correction_id": corr["correction_id"],
        "copy_ids": copies,
        "signed_copies": closure["copies"],
        "jia_receipt_id": jia_done["receipt"]["receipt_id"],
        "jia_replay_matches": True,
        "bing_used_impression_id": bing_done["receipt"]["impression_id"],
        "paper_lookup_target_id": lookup["target_id"],
    }


def main():
    if "--full" in sys.argv:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            v1 = run_v1(root / "press-v1.sqlite3", root / "class-v1.sqlite3")
            full = run_correction_day(root / "press.sqlite3", root / "classroom.sqlite3")
        print(json.dumps({"v1": v1, "correction": full}, ensure_ascii=False, sort_keys=True))
        return
    with TemporaryDirectory() as directory:
        root = Path(directory)
        observed = run_v1(root / "press.sqlite3", root / "classroom.sqlite3")
    print(json.dumps(observed, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
