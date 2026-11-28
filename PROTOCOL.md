# The protocol (vexam/1)

How the exam runs, and how anyone can verify each step without trusting the candidate. The goal is a result people can check, not one they have to believe.

## What it has to show

1. **The questions were unpredictable to the candidate**, picked by a public random seed under rules fixed in advance.
2. **The questions are fair and not too easy**: independent examiners write or review them.
3. **The candidate answered alone**: no AI, no help, watched live.
4. **The grading is independent**: examiners score against a published rubric, without seeing each other's scores.
5. **Anyone can audit it afterwards**: every input is published, and the draw can be recomputed.

## Building blocks

| | What | Why it can be trusted |
|---|---|---|
| **Signatures** | SSH signatures (`ssh-keygen -Y`, namespace `vexam`) with keys on the signers' GitHub accounts | anyone can check them against `https://github.com/<user>.keys` |
| **Timestamps** | [OpenTimestamps](https://opentimestamps.org) proofs, anchored in Bitcoin; plus a Wayback Machine snapshot and a GitHub Discussion post | nobody can backdate a Bitcoin block, the Internet Archive or GitHub |
| **Commitments** | `sha256(salt ‖ file)`, with a 32-byte random salt | the file can't be changed after the commitment is published, or guessed from it |
| **Seed** | a [drand](https://drand.love) round (the quicknet chain), chosen in advance | nobody can predict it; each round carries a threshold BLS signature anyone can check against the network's public key |
| **Reproducible tools** | `vexam` and the exam image, Nix builds pinned in `flake.lock` | anyone can rebuild them and run the same checks |
| **Livestream** | a public stream with two camera angles | it can't be edited afterwards; the drand round appears on it, so it happened after the seed existed |

## The steps

| Step | What's published | How anyone verifies it | What's left to trust |
|---|---|---|---|
| **1. Pre-registration** | `preregistration.json` (format below): the frozen subject commit, the categories and how they're drawn, the commitments to the sealed material, the rubric and pass mark, the allowed resources, the examiners (and any conflicts of interest), the fee, and the drand round. Signed by the candidate and every examiner. Timestamped (`.ots`), snapshotted on the Wayback Machine, posted in a GitHub Discussion. | `vexam verify` checks the signatures and the timestamp. The timestamp, the snapshot and the post must all be older than the drand round's publication time. | Nothing |
| **2. The draw** | The draw is specified [below](#the-draw) and implemented in `vexam select`, pinned by the commit of this repo named in the pre-registration. | Rebuild `vexam` at that commit, or reimplement the draw from this document. | Nothing |
| **3. Sealed material** | Before: only the commitments to the examiners' question bank and practical tasks, inside the signed pre-registration. After: the files and their salts. | `vexam verify` checks each revealed file against its commitment, and that it holds as many items as pre-registered. | **That the candidate never saw them.** Nobody can prove a negative: this rests on the examiners' word and reputation. |
| **4. The exam machine** | A NixOS live image built from a pinned flake, and its hash: offline, with the allowed tools and offline documentation, and no browser able to reach an AI. | Rebuild the image and compare hashes. The stream shows it booting, and the network being off. | A second device (step 5) |
| **5. Exam day** | A public livestream: the screen, and a wide second camera showing the candidate, their hands and the desk. A terminal recording (asciinema) and an automatic transcript. Afterwards, all of it archived on the Internet Archive, with hashes in the report. | When the round comes out, `vexam beacon` fetches and verifies it on stream, then `vexam select` draws the questions. Viewers watch live. The archives match their hashes. | Help from outside the cameras' view: made hard by the second camera and by the examiners' unscripted follow-ups |
| **6. The questions** | `beacon.json` (the round, with its signature) and `selection.json` (what was drawn). | `vexam verify` checks the round's signature and recomputes the draw from the frozen commit; it must match `selection.json` exactly. | Nothing |
| **7. The practical task** | The fault, as a patch to the frozen commit, and the candidate's fix, as a diff. Both run through public CI. | Apply the fault: the subject's test fails. Apply the fix: it passes. The CI log is public. | Nothing |
| **8. Grading** | Each grader first publishes a signed commitment to their scores, before any grader reveals. Then the scores, each citing a timestamp in the recording. | `vexam verify` checks each commitment's signature, that the revealed scores match it, that every drawn question is scored once within the rubric's range, and computes the result. Anyone can rescore from the recording. | The graders' judgment, which is checkable because everything is public |
| **9. Report and objections** | `report.md`, signed by the examiners; the whole report directory in a public repo, tagged; a 30-day window for public objections, with the examiners' answers published. | `vexam verify <report>` re-runs every check above. | Nothing |

### What can't be fully proven

- **That the candidate never saw the sealed material.** It rests on the examiners' honesty. Choose examiners with public reputations, ideally two who don't know each other.
- **That there was no help at all.** Two cameras, an offline machine and live follow-ups make it hard, not impossible.
- **That an examiner didn't collude with the candidate.** The defence is that everything is public, so anyone can rescore and object.

## The four parts of the exam

- **A: random points in the code.** Drawn from universes taken from the frozen commit: settings, commands, tests, files. Each comes with a question template ("what it does, how it reaches the running system, why it's written that way"). There are hundreds of possible draws, so preparing for all of them is the same as knowing the code.
- **B: the sealed questions**, written or curated by the examiners, about 100, of which some are drawn.
- **C: a practical task:** a broken lab (a fault applied to the subject's code), diagnosed and fixed live.
- **D: follow-ups**, unscripted, on everything above. They're what separates understanding from memorized or fed answers.

## The draw

For each category, in the order listed in the pre-registration:

1. **The universe**, a sorted, de-duplicated list of strings:
   - `files`: every path in the subject repo at `subject.commit` (`git ls-tree -r`) matching any of the globs (`**` matches any number of directories);
   - `regex`: the first capture group of every match of the pattern (multi-line mode) in those files, read at the commit;
   - `bank`: the decimal ids `1` to `size`.
2. **Each item's key:** `sha256(seed ‖ "vexam/1" ‖ 0x00 ‖ category id ‖ 0x00 ‖ item)`, where seed is the 32 bytes of the drand round's randomness and the strings are UTF-8.
3. **The pick:** sort the universe by key (as bytes) and take the first `count` items.

`selection.json` records, per category, the universe's size and `sha256` of its items joined by `\n`, so a reimplementation can compare universes as well as picks.

## The files

### `preregistration.json`

```json
{
  "protocol": "vexam/1",
  "candidate": "<github user>",
  "examiners": ["<github user>", "<github user>"],
  "graders": ["<github user>", "..."],
  "subject": { "repo": "https://github.com/...", "commit": "<full sha>" },
  "tool": { "repo": "https://github.com/thatbagu/verified-exam", "commit": "<full sha>" },
  "beacon": { "chain": "quicknet", "round": 37030612 },
  "commitments": { "bank-b": "<sha256 hex>", "bank-c": "<sha256 hex>" },
  "rubric": { "max_score": 3, "pass_mark": 0.7, "document": "rubric.md" },
  "fee": "<amount, paid regardless of the result>",
  "allowed_resources": ["..."],
  "links": ["<Wayback snapshot>", "<GitHub Discussion>"],
  "recordings": ["<archive URLs, added in the report>"],
  "categories": [
    { "id": "settings", "count": 4,
      "source": { "type": "regex", "paths": ["docs/options/*.md"], "pattern": "^- \\*\\*`([^`]+)`\\*\\*" },
      "template": "The setting `{item}`: ..." },
    { "id": "sealed", "count": 8, "source": { "type": "bank", "bank": "bank-b", "size": 100 } }
  ]
}
```

`graders` defaults to the examiners. A complete example for nixlab is in [examples/nixlab/](examples/nixlab/preregistration.json).

### The report directory

```
preregistration.json             the rules
preregistration.json.<user>.sig  signed by the candidate and every examiner
preregistration.json.ots         its Bitcoin timestamp
beacon.json                      the drand round
selection.json, selection.md     the questions drawn
banks/<bank>.json, .salt         the sealed material, revealed (a JSON list of items)
scores/<grader>.commitment       a grader's commitment to their scores...
scores/<grader>.commitment.<grader>.sig   ...signed before any reveal
scores/<grader>.json, .salt      the scores: {"scores": [{"category", "item", "score", "evidence"}]}
report.md, report.md.<user>.sig  the report, signed by the examiners
allowed_signers                  optional: a snapshot of the signers' keys
```

## Timeline

| When | What |
|---|---|
| T − 4 weeks | Examiners agreed and paid half; they prepare the sealed material |
| T − 2 weeks | Pre-registration signed, timestamped, snapshotted and announced; `vexam round-at` gives the round for the exam's start |
| T | The exam, livestreamed |
| T + 1 week | Grades committed, then revealed; report published; the rest of the fee paid |
| T + 5 weeks | The objection window closes |
