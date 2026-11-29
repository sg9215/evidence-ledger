# Evidence Ledger

**The offline fact-integrity gate for AI-written reports: every claim ID'd, sourced, and honestly labeled — or the build fails.**

[![CI](https://github.com/sg9215/evidence-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/sg9215/evidence-ledger/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

AI agents write fluent reports in which verified facts, second-hand
claims, stated assumptions and pure hallucinations sit next to each
other with the same confident tone. Online citation-checkers can verify
*links*, but nothing forces the agent to be honest about *which kind of
statement each sentence is* while it writes.

Evidence Ledger fixes that at authoring time, offline:

- a **claim-ledger protocol**: every factual statement is tagged
  `[[C1]]` inline and registered in a ledger table with an epistemic
  status — `verified`, `reported`, `assumed` or `generated` — plus a
  source;
- a **zero-dependency linter** (`ledger.py`) that checks the document
  against 12 gates and exits non-zero when claims are orphaned,
  unsourced, mislabeled, duplicated or hiding hidden characters;
- **CI-ready**: exit codes `0/1/2` and a JSON format make it a build
  gate for any pipeline that ships AI-generated Markdown.

## Quickstart

```
# 1. add a ledger skeleton to your report (refuses if one exists)
python scripts/ledger.py init report.md

# 2. while writing, tag claims: "Adoption tripled [[C2]]."

# 3. lint - fix every ERROR until PASS
python scripts/ledger.py lint report.md

# 4. machine-readable output for CI
python scripts/ledger.py lint report.md --format json
```

A fresh `init` is intentionally red: lint stays at FAIL until the first
`[[C1]]` actually appears in the text. Worked examples:
[`examples/clean-report.md`](examples/clean-report.md) (passes),
[`examples/failing-report.md`](examples/failing-report.md)
(fails with 12 errors, 2 warnings — each one annotated in the doc).

## The protocol in 30 seconds

```markdown
Agent skills became a mainstream category [[C1]].
Adoption tripled year over year [[C2]].
In our view, growth will continue [[C3]].

## Evidence Ledger

| ID | Status | Source | Note |
| --- | --- | --- | --- |
| C1 | verified | [S1] | Checked the vendor report directly |
| C2 | reported | https://example.org/adoption | Single source, not re-verified |
| C3 | assumed | - | Stated assumption, not a fact |

## Sources

- [S1] https://example.org/vendor-report - category definitions
```

The honesty lives in the status column: `verified` means the agent
confirmed it, `reported` means a source says so, `assumed` is a stated
assumption, `generated` is the model's own phrasing. Full normative
spec: [`references/protocol.md`](references/protocol.md).

## The 12 gates

| ID | Gate | Severity |
| --- | --- | --- |
| LE-01 | Claim markers well-formed (`[[C<n>]]`, plain digits) | BLOCKER |
| LE-02 | Every claim used in text has a ledger row | BLOCKER |
| LE-03 | Every ledger row is used in text | WARN |
| LE-04 | Status is one of the four epistemic statuses | BLOCKER |
| LE-05 | Status/source consistency (verified/reported need sources) | BLOCKER |
| LE-06 | `[S<n>]` references resolve in the Sources section | BLOCKER |
| LE-07 | Source tokens are valid https URLs or DOIs | BLOCKER |
| LE-08 | No duplicate or malformed source definitions | BLOCKER |
| LE-09 | Ledger table structure (exact header, 4 columns, unique rows) | BLOCKER |
| LE-10 | No hidden/control characters (anti-injection) | BLOCKER |
| LE-11 | Document uses >=1 claim inline and carries its ledger | BLOCKER |
| LE-12 | Honesty mix and note hygiene | WARN |

## What makes it different

- **Structural, not online.** Citation-checker skills verify links
  against the live web. Evidence Ledger enforces honesty *about the
  epistemic status of every claim* — a different, complementary
  problem — with zero network calls.
- **A quality gate, not prose.** The viral workflow-discipline skills
  (pstack-style packs) enforce *coding* workflow; this applies the
  same discipline to *report writing*, with exit codes CI can gate on.
- **Anti-injection by construction.** Hidden characters (zero-width,
  bidi, control) are gate LE-10 errors because they are the classic
  carrier for prompt injection; ledger cells are parsed as data and
  never executed; linter output never echoes document prose, so
  secrets or injected instructions in a note cannot leak into logs.
- **Zero dependencies, Python 3.9+, fully offline.** Pure standard
  library, deterministic, bounded (size caps, claim caps, line caps).

## Architecture

```
evidence-ledger/
├── SKILL.md                  # agent-facing skill definition (frontmatter)
├── scripts/
│   ├── ledger.py             # the linter + init CLI (stdlib only)
│   └── selftest.py           # 83-test adversarial suite (CI entry point)
├── references/
│   └── protocol.md           # normative protocol specification
├── examples/
│   ├── clean-report.md       # passing example on a real topic
│   └── failing-report.md     # annotated 12-error example
└── .github/workflows/ci.yml  # Python 3.11-3.14 matrix
```

`ledger.py` has three layers, each pure and independently testable:
`load_text` (input validation: UTF-8, size, NUL, line caps),
`Document` (deterministic parsing into claims / table / sources) and
`lint_document` (gates LE-01..LE-12 over the parsed model), plus
renderers for text / markdown / json.

## Security model

- **No network, ever.** No `urllib`, `socket` or `requests` imports —
  enforced by a static self-test. The linter cannot phone home or
  fetch URLs.
- **No dynamic execution.** No `eval`, `exec`, `subprocess` or
  `shell=True` — enforced by a static self-test. Document content is
  data, never code.
- **Bounded resources.** 5 MiB file cap, 100k-char line cap, 2000
  claim / 500 source caps; malformed input is rejected before parsing.
- **No prose leakage.** Findings contain claim IDs, gates, statuses
  and line numbers — never document text. Secrets in a note cannot
  appear in output or logs (test-covered).
- **Refuses overwrites.** `init` never touches a document that already
  has a ledger; lint never writes anything at all.

Honest limits: the linter verifies *structure*, not *truth*. A
`verified` claim with a well-formed but wrong URL still passes; online
verification is a separate, deliberate step other skills can chain
after this gate. Pattern-based hidden-character detection catches
zero-width/bidi/control characters, not semantic steganography.

## Testing

```
python scripts/selftest.py
```

83 tests: normal workflows, gate-by-gate coverage, malformed inputs,
boundary conditions (BOM, CRLF, caps), tool errors (missing, empty,
binary, oversized, unreadable), prompt-injection bait (inert data),
credential-leak checks, static security guarantees, output schemas,
idempotency and init behavior. CI runs the suite on Python 3.11-3.14. The code is written
to stay 3.9-compatible, but 3.9 and 3.10 are EOL and no
longer installable on current GitHub runners, so CI cannot
verify them.

## Installation

Drop the folder into your agent's skills directory (Claude Code:
`~/.claude/skills/`, or `.claude/skills/` per project; other agents use
the same SKILL.md convention). Requires Python 3.9+; no dependencies
to install. Run the CLI directly from `scripts/ledger.py` if you just
want the linter.

## Configuration

None. No environment variables, no API keys, no config files — by
design.

## Known limitations

- Pipes are structural in table cells: `|` inside a note is a syntax
  error (LE-09), not escaped content.
- Claim markers are not Markdown-aware: a `[[C...]]` pattern inside
  code spans, fenced code blocks or wikilinks is still parsed as a
  claim (or a malformed one). Keep claim markers in plain prose.
- `http://` (non-TLS) sources are rejected by policy; DOIs are
  accepted unvalidated (structure only).
- The linter does not fetch or resolve sources (see Security model).
- CI covers Python 3.11-3.14; 3.9/3.10 compatibility is enforced
  by code review (no post-3.9 syntax or stdlib usage) but cannot
  be executed on current GitHub runners, which dropped EOL
  Python versions.

## License

[MIT](LICENSE)

## Contributing

Issues and pull requests are welcome. Please include a test for any
behavior change (`scripts/selftest.py`), keep `ledger.py` dependency-
free, and follow the existing gate numbering (LE-xx) in
`references/protocol.md` when proposing new checks.
