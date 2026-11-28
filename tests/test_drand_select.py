import json
import pathlib
import subprocess

import pytest

from vexam import drand, select

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
Q = drand.QUICKNET


def beacon(round_):
    return json.loads((FIXTURES / f"beacon-{round_}.json").read_text())


# --- drand ---------------------------------------------------------------


@pytest.mark.parametrize("round_", [1000, 2000000])
def test_real_rounds_verify(round_):
    b = beacon(round_)
    assert drand.check_beacon(Q, b, round_) == bytes.fromhex(b["randomness"])


def test_tampered_signature_is_rejected():
    b = beacon(1000)
    sig = bytearray(bytes.fromhex(b["signature"]))
    sig[-1] ^= 1
    b["signature"] = sig.hex()
    with pytest.raises(drand.BeaconError):
        drand.check_beacon(Q, b)


def test_a_rounds_signature_doesnt_pass_for_another_round():
    b = beacon(1000)
    b["round"] = 1001
    with pytest.raises(drand.BeaconError, match="doesn't verify"):
        drand.check_beacon(Q, b)


def test_randomness_must_be_the_signatures_hash():
    b = beacon(1000)
    b["randomness"] = "00" * 32
    with pytest.raises(drand.BeaconError, match="randomness"):
        drand.check_beacon(Q, b)


def test_the_pre_registered_round_is_required():
    with pytest.raises(drand.BeaconError, match="expected 2000000"):
        drand.check_beacon(Q, beacon(1000), 2000000)


def test_round_times():
    for r in (1, 2, 1000, 2000000):
        assert drand.round_at(Q, drand.round_time(Q, r)) == r
    # A time between two rounds gets the next one.
    assert drand.round_at(Q, drand.round_time(Q, 1000) + 1) == 1001


# --- selection -----------------------------------------------------------


@pytest.fixture
def subject(tmp_path):
    """A small subject repo, with a commit and an uncommitted file."""
    repo = tmp_path / "subject"
    (repo / "system" / "k3s").mkdir(parents=True)
    (repo / "docs").mkdir()
    for name in ("a", "b", "c", "d", "e"):
        (repo / "system" / f"{name}.nix").write_text(f"# module {name}\n")
    (repo / "system" / "k3s" / "default.nix").write_text("{ }\n")
    (repo / "docs" / "options.md").write_text(
        "".join(f"- **`setting{i}`**: what it does\n" for i in range(20))
    )
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    commit = git("rev-parse", "HEAD").stdout.decode().strip()
    (repo / "system" / "uncommitted.nix").write_text("{ }\n")
    return str(repo), commit


def prereg_for(commit):
    return {
        "protocol": "vexam/1",
        "subject": {"commit": commit},
        "beacon": {"chain": "quicknet", "round": 1000},
        "categories": [
            {"id": "modules", "count": 3, "source": {"type": "files", "paths": ["system/**/*.nix"]},
             "template": "Explain {item}."},
            {"id": "settings", "count": 4,
             "source": {"type": "regex", "paths": ["docs/*.md"], "pattern": r"^- \*\*`([^`]+)`\*\*"}},
            {"id": "sealed", "count": 5, "source": {"type": "bank", "bank": "bank-b", "size": 30}},
        ],
    }


def test_universes_come_from_the_commit(subject):
    repo, commit = subject
    files = select.universe(repo, commit, {"type": "files", "paths": ["system/**/*.nix"]})
    assert "system/k3s/default.nix" in files and "system/a.nix" in files
    assert "system/uncommitted.nix" not in files
    settings = select.universe(repo, commit, prereg_for(commit)["categories"][1]["source"])
    assert len(settings) == 20 and settings == sorted(settings)


def test_selection_is_deterministic(subject):
    repo, commit = subject
    seed = bytes.fromhex(beacon(1000)["randomness"])
    a = select.select(prereg_for(commit), seed, repo)
    b = select.select(prereg_for(commit), seed, repo)
    assert a == b
    picked = {c["id"]: [p["item"] for p in c["picked"]] for c in a["categories"]}
    assert len(picked["modules"]) == 3 and len(set(picked["modules"])) == 3
    assert len(picked["settings"]) == 4 and len(set(picked["settings"])) == 4
    assert all(1 <= int(i) <= 30 for i in picked["sealed"]) and len(set(picked["sealed"])) == 5
    assert a["categories"][0]["picked"][0]["question"].startswith("Explain system/")


def test_another_seed_picks_differently(subject):
    repo, commit = subject
    a = select.select(prereg_for(commit), bytes.fromhex(beacon(1000)["randomness"]), repo)
    b = select.select(prereg_for(commit), bytes.fromhex(beacon(2000000)["randomness"]), repo)
    assert a["categories"] != b["categories"]


def test_the_draw_is_uniform_enough():
    # Each of 10 items is picked first about equally often over many seeds.
    items = [str(i) for i in range(10)]
    counts = dict.fromkeys(items, 0)
    for n in range(5000):
        counts[select.draw(n.to_bytes(32, "big"), "c", items, 1)[0]] += 1
    assert all(400 < c < 600 for c in counts.values()), counts


def test_asking_for_too_many_is_refused(subject):
    repo, commit = subject
    p = prereg_for(commit)
    p["categories"][0]["count"] = 99
    with pytest.raises(select.SelectionError, match="only 6 available"):
        select.select(p, b"\0" * 32, repo)


def test_an_unknown_commit_is_refused(subject):
    repo, _ = subject
    with pytest.raises(select.SelectionError):
        select.select(prereg_for("0" * 40), b"\0" * 32, repo)
