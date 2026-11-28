"""`vexam verify <report>`: re-check a published exam, step by step.

The report directory (see README.md, "The report"):

  preregistration.json            the rules, fixed before the exam
  preregistration.json.<user>.sig signed by the candidate and every examiner
  preregistration.json.ots        OpenTimestamps proof (optional but expected)
  beacon.json                     the drand round the questions came from
  selection.json                  the questions it picked
  banks/<bank>.json[.salt]        the sealed banks, revealed after the exam
  scores/<grader>.commitment      each grader's commitment to their scores,
  scores/<grader>.commitment.<grader>.sig   signed, published before any reveal
  scores/<grader>.json[.salt]     the scores, revealed
  report.md[.<user>.sig]          the report, signed by the examiners

Each check prints PASS, FAIL, WARN (could only be partly checked here) or
MANUAL (a person has to look: a link, a recording). Any FAIL fails the run.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from . import drand, seal, select


@dataclass
class Result:
    lines: list[tuple[str, str]] = field(default_factory=list)

    def add(self, status: str, message: str) -> None:
        self.lines.append((status, message))

    @property
    def failed(self) -> bool:
        return any(s == "FAIL" for s, _ in self.lines)

    def render(self) -> str:
        return "\n".join(f"{s:6} {m}" for s, m in self.lines)


def _load(path: str):
    with open(path) as f:
        return json.load(f)


def _signed_by(r: Result, path: str, users: list[str], signers: str, what: str) -> None:
    for u in users:
        sig = f"{path}.{u}.sig"
        if not os.path.exists(sig):
            r.add("FAIL", f"{what}: no signature by {u} ({os.path.basename(sig)})")
            continue
        try:
            seal.verify_signature(path, sig, u, signers)
            r.add("PASS", f"{what}: signed by {u}")
        except seal.SealError as e:
            r.add("FAIL", f"{what}: {e}")


def _timestamp(r: Result, path: str, beacon_time: int | None) -> None:
    ots = path + ".ots"
    if not os.path.exists(ots):
        r.add("FAIL", "pre-registration: no OpenTimestamps proof (preregistration.json.ots)")
        return
    if not shutil.which("ots"):
        r.add("WARN", "pre-registration: `ots` isn't installed; timestamp not checked")
        return
    v = subprocess.run(["ots", "verify", "-f", path, ots], capture_output=True, text=True)
    out = v.stdout + v.stderr
    m = re.search(r"Success! Bitcoin block (\d+) attests existence as of (.+)", out)
    if v.returncode == 0 and m:
        r.add("PASS", f"pre-registration: existed by {m.group(2).strip()} (Bitcoin block {m.group(1)})")
        if beacon_time is not None:
            r.add("MANUAL", f"compare: that must be before the drand round's time, unix {beacon_time}")
        return
    info = subprocess.run(["ots", "info", ots], capture_output=True, text=True).stdout
    blocks = re.findall(r"BitcoinBlockHeaderAttestation\((\d+)\)", info)
    if blocks:
        r.add("WARN", f"pre-registration: anchored in Bitcoin block {blocks[0]}, not verified here "
                      "(`ots verify` needs a Bitcoin node; or check the block's time on an explorer)")
    else:
        r.add("WARN", "pre-registration: the timestamp isn't confirmed in Bitcoin yet (`ots upgrade` later)")


def _subject_repo(prereg: dict, repo: str | None) -> tuple[str | None, str | None]:
    """A local clone with the subject commit: the given path, or a fresh clone. Returns (path, temp dir)."""
    if repo:
        return repo, None
    url = prereg["subject"].get("repo")
    if not url:
        return None, None
    tmp = tempfile.mkdtemp(prefix="vexam-subject-")
    subprocess.run(["git", "clone", "--quiet", url, tmp], check=True)
    return tmp, tmp


def verify_report(report: str, repo: str | None = None, signers: str | None = None) -> Result:
    r = Result()
    p = lambda *parts: os.path.join(report, *parts)  # noqa: E731

    prereg_path = p("preregistration.json")
    try:
        prereg = _load(prereg_path)
        candidate, examiners = prereg["candidate"], list(prereg["examiners"])
        chain = drand.CHAINS[prereg["beacon"].get("chain", "quicknet")]
        round_ = int(prereg["beacon"]["round"])
    except (OSError, ValueError, KeyError) as e:
        r.add("FAIL", f"pre-registration: can't read it ({e})")
        return r
    graders = list(prereg.get("graders", examiners))
    people = sorted({candidate, *examiners, *graders})

    # 1. The rules, signed and timestamped before the seed existed.
    try:
        signers_file = seal.signers_file_for(people, signers)
    except Exception as e:
        r.add("FAIL", f"signatures: can't get the signers' GitHub keys ({e}); pass --signers")
        return r
    _signed_by(r, prereg_path, [candidate, *examiners], signers_file, "pre-registration")
    _timestamp(r, prereg_path, drand.round_time(chain, round_))
    for link in prereg.get("links", []):
        r.add("MANUAL", f"pre-registration also published at {link}: check its date is before the round")

    # 2. The seed: a genuine drand round, the pre-registered one.
    try:
        beacon = _load(p("beacon.json"))
        seed = drand.check_beacon(chain, beacon, round_)
        r.add("PASS", f"seed: drand {chain.name} round {round_} verifies against the network's key")
    except (OSError, ValueError, drand.BeaconError) as e:
        r.add("FAIL", f"seed: {e}")
        return r

    # 3. The questions: recomputed from the rules, the seed and the frozen commit.
    tmp = None
    try:
        needs_repo = any(c["source"]["type"] != "bank" for c in prereg["categories"])
        path, tmp = _subject_repo(prereg, repo) if needs_repo else (None, None)
        expected = select.select(prereg, seed, path)
        published = _load(p("selection.json"))
        if expected == published:
            r.add("PASS", "questions: recomputed, identical to selection.json")
        else:
            r.add("FAIL", "questions: selection.json differs from the recomputed selection")
    except (OSError, ValueError, KeyError, select.SelectionError, subprocess.CalledProcessError) as e:
        r.add("FAIL", f"questions: can't recompute ({e})")
        expected = None
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    # 4. The sealed banks: revealed as committed, and the picked items exist.
    for cat in prereg["categories"]:
        src = cat["source"]
        if src["type"] != "bank":
            continue
        bank = src["bank"]
        bank_path, salt_path = p("banks", f"{bank}.json"), p("banks", f"{bank}.json.salt")
        committed = prereg.get("commitments", {}).get(bank)
        if not committed:
            r.add("FAIL", f"bank {bank}: no commitment in the pre-registration")
            continue
        if not (os.path.exists(bank_path) and os.path.exists(salt_path)):
            r.add("FAIL", f"bank {bank}: not revealed (banks/{bank}.json and its .salt)")
            continue
        try:
            seal.check_reveal(bank_path, salt_path, committed)
            items = _load(bank_path)
            if not isinstance(items, list) or len(items) != int(src["size"]):
                r.add("FAIL", f"bank {bank}: {len(items)} items, the pre-registration says {src['size']}")
            else:
                r.add("PASS", f"bank {bank}: revealed exactly as committed ({len(items)} items)")
        except (OSError, ValueError, seal.SealError) as e:
            r.add("FAIL", f"bank {bank}: {e}")
        r.add("MANUAL", f"bank {bank}: that the candidate never saw it rests on the examiners' word")

    # 5. The scores: committed by each grader before any reveal, then revealed.
    if expected is not None:
        _scores(r, report, prereg, expected, graders, signers_file)

    # 6. The report itself, signed by the examiners.
    if os.path.exists(p("report.md")):
        _signed_by(r, p("report.md"), examiners, signers_file, "report")
    else:
        r.add("FAIL", "report: no report.md")
    for rec in prereg.get("recordings", []):
        r.add("MANUAL", f"recording: watch {rec}")
    return r


def _scores(r: Result, report: str, prereg: dict, selection: dict, graders: list[str], signers: str) -> None:
    max_score = int(prereg.get("rubric", {}).get("max_score", 3))
    picked = {(c["id"], p["item"]) for c in selection["categories"] for p in c["picked"]}
    totals = []
    for g in graders:
        base = os.path.join(report, "scores", g)
        commit_path, scores_path = base + ".commitment", base + ".json"
        try:
            with open(commit_path) as f:
                committed = f.read().strip()
            seal.verify_signature(commit_path, f"{commit_path}.{g}.sig", g, signers)
            seal.check_reveal(scores_path, scores_path + ".salt", committed)
            scores = _load(scores_path)["scores"]
        except (OSError, ValueError, KeyError, seal.SealError) as e:
            r.add("FAIL", f"scores by {g}: {e}")
            continue
        got = {(s["category"], s["item"]) for s in scores}
        bad = [s for s in scores if not (0 <= int(s["score"]) <= max_score)]
        if got != picked or bad:
            r.add("FAIL", f"scores by {g}: must score each picked question once, 0 to {max_score}")
            continue
        total = sum(int(s["score"]) for s in scores)
        totals.append(total)
        r.add("PASS", f"scores by {g}: committed before the reveal, {total}/{max_score * len(picked)}")
    if totals and len(totals) == len(graders):
        share = sum(totals) / (len(totals) * max_score * len(picked))
        mark = float(prereg.get("rubric", {}).get("pass_mark", 0.7))
        verdict = "passed" if share >= mark else "did not pass"
        r.add("PASS", f"result: {share:.0%} on average, pass mark {mark:.0%}: {verdict}")
