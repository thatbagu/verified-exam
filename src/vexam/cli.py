"""vexam: run and verify a publicly verifiable exam. See README.md."""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

from . import drand, seal, select, verify


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def cmd_round_at(a) -> int:
    chain = drand.CHAINS[a.chain]
    when = datetime.datetime.fromisoformat(a.time)
    if when.tzinfo is None:
        print("give a time zone, e.g. 2027-03-01T15:00:00+05:00", file=sys.stderr)
        return 2
    r = drand.round_at(chain, int(when.timestamp()))
    published = datetime.datetime.fromtimestamp(drand.round_time(chain, r), datetime.timezone.utc)
    print(f"{chain.name} round {r}, published {published.isoformat()}")
    return 0


def cmd_beacon(a) -> int:
    chain = drand.CHAINS[a.chain]
    beacon = drand.fetch(chain, a.round)
    _write(a.out, _dump(beacon))
    print(f"round {a.round}: verified (from {beacon['relay']}), written to {a.out}")
    return 0


def cmd_select(a) -> int:
    with open(a.prereg) as f:
        prereg = json.load(f)
    with open(a.beacon) as f:
        beacon = json.load(f)
    chain = drand.CHAINS[prereg["beacon"].get("chain", "quicknet")]
    seed = drand.check_beacon(chain, beacon, int(prereg["beacon"]["round"]))
    result = select.select(prereg, seed, a.repo)
    _write(a.out, _dump(result))
    md = os.path.splitext(a.out)[0] + ".md"
    _write(md, select.to_markdown(result))
    print(f"written to {a.out} and {md}")
    return 0


def cmd_commit(a) -> int:
    c, salt = seal.commit_file(a.file)
    print(c)
    print(f"salt in {salt}: keep it secret, and publish it with {a.file} after the exam", file=sys.stderr)
    return 0


def cmd_check_reveal(a) -> int:
    seal.check_reveal(a.file, a.file + ".salt", a.commitment)
    print(f"{a.file} matches {a.commitment}")
    return 0


def cmd_sign(a) -> int:
    sig = seal.sign(a.file, a.key)
    target = f"{a.file}.{a.user}.sig"
    os.replace(sig, target)
    print(target)
    return 0


def cmd_signers(a) -> int:
    _write(a.out, seal.allowed_signers(a.users))
    print(f"the GitHub keys of {', '.join(a.users)}, written to {a.out}")
    return 0


def cmd_stamp(a) -> int:
    if not shutil.which("ots"):
        print("ots (opentimestamps-client) isn't installed", file=sys.stderr)
        return 1
    subprocess.run(["ots", "stamp", a.file], check=True)
    print(f"{a.file}.ots: confirmed in Bitcoin within hours; then run `ots upgrade {a.file}.ots`")
    return 0


def cmd_verify(a) -> int:
    result = verify.verify_report(a.report, repo=a.repo, signers=a.signers)
    print(result.render())
    print("\nFAILED" if result.failed else "\nOK: every automatic check passed (see MANUAL and WARN lines)")
    return 1 if result.failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vexam", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("round-at", help="the drand round published at a future time")
    s.add_argument("time", help="ISO time with zone, e.g. 2027-03-01T15:00:00+05:00")
    s.add_argument("--chain", default="quicknet", choices=sorted(drand.CHAINS))
    s.set_defaults(fn=cmd_round_at)

    s = sub.add_parser("beacon", help="fetch and verify a drand round")
    s.add_argument("round", type=int)
    s.add_argument("--chain", default="quicknet", choices=sorted(drand.CHAINS))
    s.add_argument("--out", default="beacon.json")
    s.set_defaults(fn=cmd_beacon)

    s = sub.add_parser("select", help="pick the questions from a pre-registration and a verified beacon")
    s.add_argument("--prereg", default="preregistration.json")
    s.add_argument("--beacon", default="beacon.json")
    s.add_argument("--repo", help="a clone of the subject repo (with the pre-registered commit)")
    s.add_argument("--out", default="selection.json")
    s.set_defaults(fn=cmd_select)

    s = sub.add_parser("commit", help="commit to a file without revealing it (writes <file>.salt)")
    s.add_argument("file")
    s.set_defaults(fn=cmd_commit)

    s = sub.add_parser("check-reveal", help="check a revealed file and its salt against a commitment")
    s.add_argument("file")
    s.add_argument("commitment")
    s.set_defaults(fn=cmd_check_reveal)

    s = sub.add_parser("sign", help="sign a file with an SSH key on your GitHub account")
    s.add_argument("file")
    s.add_argument("--user", required=True, help="your GitHub user name")
    s.add_argument("--key", default=os.path.expanduser("~/.ssh/id_ed25519"))
    s.set_defaults(fn=cmd_sign)

    s = sub.add_parser("signers", help="snapshot people's GitHub SSH keys (allowed_signers)")
    s.add_argument("users", nargs="+")
    s.add_argument("--out", default="allowed_signers")
    s.set_defaults(fn=cmd_signers)

    s = sub.add_parser("stamp", help="timestamp a file in Bitcoin (OpenTimestamps)")
    s.add_argument("file")
    s.set_defaults(fn=cmd_stamp)

    s = sub.add_parser("verify", help="re-check a published report")
    s.add_argument("report")
    s.add_argument("--repo", help="a clone of the subject repo (default: clone it)")
    s.add_argument("--signers", help="an allowed_signers file (default: the signers' GitHub keys now)")
    s.set_defaults(fn=cmd_verify)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (drand.BeaconError, seal.SealError, select.SelectionError, OSError, ValueError, KeyError) as e:
        print(f"vexam: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
