import json
from contextlib import closing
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


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        observed = run_v1(root / "press.sqlite3", root / "classroom.sqlite3")
    print(json.dumps(observed, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
