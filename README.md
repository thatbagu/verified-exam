# verified-exam

A public exam on a codebase, built so that **anyone can check it** without trusting the person taking it.

The first one is planned for **the first half of 2027**: [@thatbagu](https://github.com/thatbagu), the maintainer of [nixlab](https://github.com/thatbagu/nixlab), will be examined on nixlab's own code by independent examiners. Passing it marks **nixlab 1.0.0**. Until then, nixlab is in beta (0.x).

## Why

Much of nixlab is written with AI assistance ([its disclosure](https://github.com/thatbagu/nixlab/blob/main/AI_DISCLOSURE.md)). That raises a fair question: does the maintainer actually understand the code? This exam answers it in public. The rules are fixed in advance, the questions are drawn by a public random seed nobody can predict, the exam is live and recorded, independent examiners grade it, and everything is published so anyone can re-check it.

## Call for examiners

We're looking for **one or two independent examiners**, ideally people known in the NixOS, Nix or Kubernetes (CNCF) communities, whose names others trust.

- **The work:** write or review a sealed set of questions (about 100) and a few broken-lab tasks, examine live for about three hours with follow-up questions, grade against a published rubric, and sign a public report. About 20–30 hours in total.
- **Paid**, with a fixed fee agreed in advance, paid regardless of the result and published with the rules. A fail is published like a pass.
- **Independent:** you keep the sealed material from the candidate and publish your verdict freely ([agreement template](templates/examiner-agreement.md)).
- **Remote or in person** (Kazakhstan); in the first half of 2027.

Interested? Write to **egor at mlship dot dev**, or open an issue here.

## How it works

The full protocol, with how each step is verified, is in **[PROTOCOL.md](PROTOCOL.md)**. In short:

1. **Pre-registration:** the rules (the frozen nixlab commit, how questions are drawn, the rubric, the pass mark, the examiners, the drand round that will pick the questions) are signed by everyone and timestamped in Bitcoin before the seed exists.
2. **Sealed material:** the examiners' questions and practical tasks are committed by hash only, and revealed after the exam.
3. **Exam day:** livestreamed, on an offline machine. When the drand round comes out, the questions are drawn on stream. Four parts: questions on random points in the code, the sealed questions, a broken lab to fix, and the examiners' follow-ups.
4. **Grading:** each examiner commits to their scores before seeing the other's, then both reveal.
5. **Report:** everything is published, with a 30-day window for objections. `vexam verify` re-checks it.

## Verifying a report

```sh
nix run github:thatbagu/verified-exam -- verify path/to/report
```

It checks the signatures (against the signers' GitHub SSH keys), the Bitcoin timestamp, the drand round's signature (against the drand network's key, pinned in [`src/vexam/drand.py`](src/vexam/drand.py)), recomputes the questions from the frozen commit, checks the sealed material matches its commitments, checks each grader's scores were committed before the reveal, and computes the result. What can't be checked by a program (a recording, a link's date) is listed for you to look at.

## The tool

`vexam` (Nix flake; Python for the cryptography):

| Command | What it does |
|---|---|
| `vexam round-at <time>` | the drand round published at a future time, to put in the pre-registration |
| `vexam commit <file>` | commit to a file without revealing it (writes `<file>.salt`: keep it secret until the reveal) |
| `vexam check-reveal <file> <commitment>` | check a revealed file against its commitment |
| `vexam sign <file> --user <github user>` | sign a file with an SSH key on your GitHub account |
| `vexam signers <users>...` | snapshot people's GitHub SSH keys |
| `vexam stamp <file>` | timestamp a file in Bitcoin (OpenTimestamps) |
| `vexam beacon <round>` | fetch a drand round from independent relays and verify it |
| `vexam select` | draw the questions from the pre-registration and the verified round |
| `vexam verify <report>` | re-check a whole published report |

The draw is specified in [PROTOCOL.md](PROTOCOL.md#the-draw), so anyone can reimplement it instead of trusting this code. `nix flake check` runs the tests, including real drand rounds and tampered reports.

## Status

The tool and the protocol are ready to review; the exam itself is planned for the first half of 2027. Still to come: the offline exam image (a reproducible NixOS live image), and practical tasks built on nixlab's VM tests (the examiners pick or replace those).

## License

[MIT](LICENSE)
