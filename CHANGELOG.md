# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-11-29

### Added

- Evidence Ledger protocol v1: inline claim markers (`[[C1]]`), an
  `## Evidence Ledger` table with four epistemic statuses
  (verified / reported / assumed / generated) and a `## Sources`
  section (`references/protocol.md`).
- `scripts/ledger.py`: zero-dependency offline linter with 12 gates
  (LE-01..LE-12), `lint` and `init` commands, text / markdown / json
  output, exit codes 0/1/2.
- `scripts/selftest.py`: 83-test adversarial suite covering normal
  workflows, gate-by-gate behavior, malformed and unexpected inputs,
  boundary conditions, prompt-injection bait, credential-leak checks,
  static security guarantees and idempotency.
- `examples/clean-report.md`: passing example on the agent-skills
  ecosystem.
- `examples/failing-report.md`: annotated example failing with 12
  errors and 2 warnings.
- CI workflow: Python 3.11-3.14 matrix running the self-test
  suite and both examples (3.9/3.10 are EOL and no longer provided
  by current GitHub runners; the code itself remains 3.9-compatible
  by construction).
- MIT license, README with security model and known limitations.

### Security

- Hardened following an independent pre-release security audit:
  - closed a document-prose leak in the LE-04 message (status cells
    are never echoed into any output format);
  - eliminated quadratic backtracking on heading lines with long
    space runs (heading parsing is now linear, regression-tested at
    audit scale);
  - scoped LE-08 strictly to the Sources section (body bullets like
    `- [S1] is the vendor report` no longer trigger false errors);
  - LE-10 now also catches control characters that Python's
    `str.splitlines()` would hide as line separators (VT, FF, NEL...);
  - findings are capped per gate (200), so hostile documents cannot
    amplify their content into a huge report;
  - claim markers inside ledger cells, source lines and HTML comment
    blocks no longer count as claim uses (LE-11 bypass closed);
  - URLs with embedded credentials, empty host labels, invalid ports
    or IPv6 literals are rejected; claim/source IDs are strictly
    1..9999.
- No network imports and no dynamic execution in `ledger.py`, enforced
  by static self-tests.
- Input validation before parsing: UTF-8 only, NUL-byte rejection,
  5 MiB size cap, 100k line-length cap, 2000-claim / 500-source caps.
- Hidden-character detection (zero-width, bidi, control) as gate
  LE-10, blocking the classic hidden prompt-injection carriers.
- Linter output never embeds document prose, preventing note-content
  leakage into logs.
- `init` refuses to modify documents that already contain a ledger.
