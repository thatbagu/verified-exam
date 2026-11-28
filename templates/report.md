# Exam report: <candidate> on <subject> (vexam/1)

**Result: <passed / did not pass>**, <score> (pass mark <mark>), graded by <examiners>.

## The exam

- Pre-registration: `preregistration.json`, signed by <...>, timestamped in Bitcoin block <...>, snapshot <link>, announced <link>.
- Seed: drand quicknet round <round>, published <time>.
- Subject: <repo> at `<commit>`. Tool: verified-exam at `<commit>`.
- Recordings: <links>, hashes <...>.

## Scores

| Category | Question | <grader 1> | <grader 2> | Evidence |
|---|---|---|---|---|

## Notes from the examiners

<What went well, what didn't, anything unusual during the exam (interruptions, technical problems).>

## Verify it

```sh
nix run github:thatbagu/verified-exam/<commit> -- verify .
```

Objections until <date>: open an issue in this repo.
