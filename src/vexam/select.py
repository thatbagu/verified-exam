"""Picking the questions: deterministic, from the seed and the pre-registration.

Each category draws from a universe:
- "files":  the files of the subject repo, at the pre-registered commit,
            whose paths match the globs (e.g. a module to explain);
- "regex":  every match of a pattern's first group in those files (e.g. each
            setting in a reference page, each test in a test list);
- "bank":   item ids 1..size of a sealed bank (the examiner's questions or
            practical tasks), which stays secret until after the exam.

An item's place in the draw is sha256(seed || "vexam/1" 0x00 || category
0x00 || item): items are sorted by it and the first `count` are picked. So
the draw is uniform, without repeats, and anyone can recompute it from the
same inputs. The subject repo is read through git at the commit, never from
the working tree, so uncommitted files can't change the universe.
"""

import hashlib
import re
import subprocess
from pathlib import PurePosixPath

PROTOCOL = "vexam/1"


class SelectionError(Exception):
    pass


def _git(repo: str, *args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", "-C", repo, *args], check=True, capture_output=True
        ).stdout
    except subprocess.CalledProcessError as e:
        raise SelectionError(
            f"git {' '.join(args)}: {e.stderr.decode(errors='replace').strip()}"
        ) from e


def _files_at(repo: str, commit: str, globs: list[str]) -> list[str]:
    _git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
    names = _git(repo, "ls-tree", "-r", "--name-only", "-z", commit).split(b"\0")
    paths = [n.decode() for n in names if n]
    return sorted(p for p in paths if any(PurePosixPath(p).full_match(g) for g in globs))


def universe(repo: str | None, commit: str, source: dict) -> list[str]:
    """The sorted, de-duplicated items a category draws from."""
    kind = source.get("type")
    if kind == "bank":
        size = int(source["size"])
        if size < 1:
            raise SelectionError("a bank needs size >= 1")
        return [str(i) for i in range(1, size + 1)]
    if repo is None:
        raise SelectionError(f"a {kind!r} category needs the subject repo (--repo)")
    files = _files_at(repo, commit, source["paths"])
    if not files:
        raise SelectionError(f"no files at {commit} match {source['paths']}")
    if kind == "files":
        return files
    if kind == "regex":
        pattern = re.compile(source["pattern"], re.MULTILINE)
        if pattern.groups < 1:
            raise SelectionError(f"pattern {source['pattern']!r} needs a capture group")
        items = set()
        for f in files:
            text = _git(repo, "show", f"{commit}:{f}").decode("utf-8", errors="replace")
            items.update(m.group(1) for m in pattern.finditer(text))
        if not items:
            raise SelectionError(f"pattern {source['pattern']!r} matched nothing")
        return sorted(items)
    raise SelectionError(f"unknown source type {kind!r}")


def draw_key(seed: bytes, category: str, item: str) -> bytes:
    return hashlib.sha256(
        seed + PROTOCOL.encode() + b"\0" + category.encode() + b"\0" + item.encode()
    ).digest()


def draw(seed: bytes, category: str, items: list[str], count: int) -> list[str]:
    if count > len(items):
        raise SelectionError(
            f"category {category!r}: {count} wanted, only {len(items)} available"
        )
    return sorted(items, key=lambda i: draw_key(seed, category, i))[:count]


def universe_hash(items: list[str]) -> str:
    return hashlib.sha256("\n".join(items).encode()).hexdigest()


def select(prereg: dict, seed: bytes, repo: str | None) -> dict:
    """The selection for a pre-registration and a seed: the same inputs, the same output."""
    if prereg.get("protocol") != PROTOCOL:
        raise SelectionError(f"protocol must be {PROTOCOL!r}, not {prereg.get('protocol')!r}")
    commit = prereg["subject"]["commit"]
    ids = [c["id"] for c in prereg["categories"]]
    if len(set(ids)) != len(ids):
        raise SelectionError("category ids must be unique")
    categories = []
    for cat in prereg["categories"]:
        items = universe(repo, commit, cat["source"])
        picked = draw(seed, cat["id"], items, int(cat["count"]))
        template = cat.get("template")
        categories.append(
            {
                "id": cat["id"],
                "source": cat["source"]["type"],
                "universe_size": len(items),
                "universe_sha256": universe_hash(items),
                "picked": [
                    {"item": p, **({"question": template.format(item=p)} if template else {})}
                    for p in picked
                ],
            }
        )
    return {
        "protocol": PROTOCOL,
        "subject_commit": commit,
        "beacon_round": prereg["beacon"]["round"],
        "seed": seed.hex(),
        "categories": categories,
    }


def to_markdown(selection: dict) -> str:
    lines = [
        "# The questions",
        "",
        f"Picked with drand round {selection['beacon_round']} "
        f"(seed `{selection['seed']}`) from commit `{selection['subject_commit']}`.",
        "",
    ]
    for cat in selection["categories"]:
        lines += [f"## {cat['id']}", "", f"*{cat['universe_size']} possible, {len(cat['picked'])} picked.*", ""]
        for n, p in enumerate(cat["picked"], 1):
            if cat.get("source") == "bank":
                text = f"Sealed item #{p['item']} (revealed after the exam)"
            else:
                text = p.get("question", p["item"])
            lines.append(f"{n}. {text}")
        lines.append("")
    return "\n".join(lines)
