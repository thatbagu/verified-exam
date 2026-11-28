import json
import pathlib
import shutil
import subprocess

import pytest

from vexam import seal, select, verify

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
ROUND = 2000000


def keygen(dir_, user):
    key = dir_ / f"{user}_key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", user, "-f", str(key)], check=True)
    return str(key), (dir_ / f"{user}_key.pub").read_text().strip()


def sign_as(path, user, key):
    sig = seal.sign(str(path), key)
    shutil.move(sig, f"{path}.{user}.sig")


# --- commitments and signatures ------------------------------------------


def test_commit_and_reveal(tmp_path):
    f = tmp_path / "bank.json"
    f.write_text('["q1", "q2"]')
    c, salt = seal.commit_file(str(f))
    seal.check_reveal(str(f), salt, c)
    f.write_text('["q1", "q3"]')
    with pytest.raises(seal.SealError, match="doesn't match"):
        seal.check_reveal(str(f), salt, c)


def test_a_file_is_committed_once(tmp_path):
    f = tmp_path / "bank.json"
    f.write_text("[]")
    seal.commit_file(str(f))
    with pytest.raises(seal.SealError, match="committed once"):
        seal.commit_file(str(f))


def test_the_same_content_gives_different_commitments(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("yes")
    b.write_text("yes")
    assert seal.commit_file(str(a))[0] != seal.commit_file(str(b))[0]


def test_signatures(tmp_path):
    key, pub = keygen(tmp_path, "alice")
    _, mallory_pub = keygen(tmp_path, "mallory")
    signers = tmp_path / "allowed_signers"
    signers.write_text(f"alice {pub}\nmallory {mallory_pub}\n")
    f = tmp_path / "doc"
    f.write_text("the rules")
    sign_as(f, "alice", key)
    seal.verify_signature(str(f), f"{f}.alice.sig", "alice", str(signers))
    with pytest.raises(seal.SealError):  # not mallory's signature
        seal.verify_signature(str(f), f"{f}.alice.sig", "mallory", str(signers))
    f.write_text("other rules")
    with pytest.raises(seal.SealError):
        seal.verify_signature(str(f), f"{f}.alice.sig", "alice", str(signers))


# --- a whole report ------------------------------------------------------


@pytest.fixture
def report(tmp_path):
    """A complete exam report, as the protocol produces it (minus the OpenTimestamps proof)."""
    # The subject repo, frozen at a commit.
    repo = tmp_path / "subject"
    (repo / "system").mkdir(parents=True)
    for n in range(8):
        (repo / "system" / f"m{n}.nix").write_text(f"# module {n}\n")
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    commit = git("rev-parse", "HEAD").stdout.decode().strip()

    people = {u: keygen(tmp_path, u) for u in ("candidate", "examiner1", "examiner2")}
    signers = tmp_path / "allowed_signers"
    signers.write_text("".join(f"{u} {pub}\n" for u, (_, pub) in people.items()))

    out = tmp_path / "report"
    (out / "banks").mkdir(parents=True)
    (out / "scores").mkdir()

    # The examiners seal their bank before the exam.
    bank = out / "banks" / "bank-b.json"
    bank.write_text(json.dumps([f"sealed question {i}" for i in range(1, 11)]))
    bank_commitment, _ = seal.commit_file(str(bank))

    prereg = {
        "protocol": "vexam/1",
        "candidate": "candidate",
        "examiners": ["examiner1", "examiner2"],
        "subject": {"commit": commit},
        "beacon": {"chain": "quicknet", "round": ROUND},
        "commitments": {"bank-b": bank_commitment},
        "rubric": {"max_score": 3, "pass_mark": 0.7},
        "categories": [
            {"id": "modules", "count": 2, "source": {"type": "files", "paths": ["system/*.nix"]}},
            {"id": "sealed", "count": 3, "source": {"type": "bank", "bank": "bank-b", "size": 10}},
        ],
    }
    pr = out / "preregistration.json"
    pr.write_text(json.dumps(prereg, indent=2))
    for u in ("candidate", "examiner1", "examiner2"):
        sign_as(pr, u, people[u][0])

    # Exam day: the round, then the questions.
    shutil.copy(FIXTURES / f"beacon-{ROUND}.json", out / "beacon.json")
    seed = bytes.fromhex(json.loads((out / "beacon.json").read_text())["randomness"])
    selection = select.select(prereg, seed, str(repo))
    (out / "selection.json").write_text(json.dumps(selection, indent=2, sort_keys=True))

    # Each grader commits to their scores, then reveals them.
    for g, score in (("examiner1", 3), ("examiner2", 2)):
        scores = out / "scores" / f"{g}.json"
        scores.write_text(json.dumps({"scores": [
            {"category": c["id"], "item": p["item"], "score": score, "evidence": "01:23"}
            for c in selection["categories"] for p in c["picked"]
        ]}))
        c, _ = seal.commit_file(str(scores))
        commitment = out / "scores" / f"{g}.commitment"
        commitment.write_text(c + "\n")
        sign_as(commitment, g, people[g][0])

    (out / "report.md").write_text("# Report\n")
    for u in ("examiner1", "examiner2"):
        sign_as(out / "report.md", u, people[u][0])
    return out, str(repo), str(signers)


def statuses(result):
    return [(s, m) for s, m in result.lines if s in ("FAIL", "PASS")]


def test_a_complete_report_verifies(report):
    out, repo, signers = report
    r = verify.verify_report(str(out), repo=repo, signers=signers)
    fails = [m for s, m in r.lines if s == "FAIL"]
    # The only failure: no OpenTimestamps proof (it needs the network).
    assert fails == ["pre-registration: no OpenTimestamps proof (preregistration.json.ots)"], r.render()
    passes = [m for s, m in r.lines if s == "PASS"]
    assert any("questions: recomputed, identical" in m for m in passes)
    assert any("revealed exactly as committed" in m for m in passes)
    assert any("result: 83% on average" in m and m.endswith(": passed") for m in passes), r.render()


@pytest.mark.parametrize(
    "tamper, expected",
    [
        ("selection", "questions: selection.json differs"),
        ("bank", "bank bank-b: "),
        ("scores", "scores by examiner2: "),
        ("prereg", "pre-registration: "),
        ("beacon", "seed: "),
    ],
)
def test_tampering_is_caught(report, tamper, expected):
    out, repo, signers = report
    if tamper == "selection":
        s = json.loads((out / "selection.json").read_text())
        s["categories"][0]["picked"][0]["item"] = "system/m7.nix" if s["categories"][0]["picked"][0]["item"] != "system/m7.nix" else "system/m0.nix"
        (out / "selection.json").write_text(json.dumps(s, indent=2, sort_keys=True))
    elif tamper == "bank":
        b = json.loads((out / "banks" / "bank-b.json").read_text())
        b[0] = "an easier question"
        (out / "banks" / "bank-b.json").write_text(json.dumps(b))
    elif tamper == "scores":
        f = out / "scores" / "examiner2.json"
        f.write_text(f.read_text().replace('"score": 2', '"score": 3'))
    elif tamper == "prereg":
        f = out / "preregistration.json"
        f.write_text(f.read_text().replace('"pass_mark": 0.7', '"pass_mark": 0.5'))
    elif tamper == "beacon":
        b = json.loads((out / "beacon.json").read_text())
        b["randomness"] = "11" * 32
        (out / "beacon.json").write_text(json.dumps(b))
    r = verify.verify_report(str(out), repo=repo, signers=signers)
    assert any(s == "FAIL" and m.startswith(expected) for s, m in r.lines), r.render()
