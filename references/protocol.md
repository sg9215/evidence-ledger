# Evidence Ledger Protocol - v1

This is the normative specification of the Evidence Ledger document
format, as enforced by `scripts/ledger.py` (gates LE-01..LE-12).

## 1. Overview

An Evidence Ledger document is plain Markdown with three parts:

1. **Body** - the report itself, with inline claim markers.
2. **`## Evidence Ledger`** - a table with one row per claim.
3. **`## Sources`** - a list defining `[S<n>]` source references.

```markdown
# Quarterly AI Agent Market Brief

Agent skills became a mainstream category [[C1]].
Adoption tripled year over year [[C2]].
In our view, growth will continue [[C3]].

## Evidence Ledger

| ID | Status | Source | Note |
| --- | --- | --- | --- |
| C1 | verified | [S1] | Checked the vendor report directly |
| C2 | reported | https://example.org/adoption | Single source, not independently verified |
| C3 | assumed | - | Stated as an assumption, not a fact |

## Sources

- [S1] https://example.org/vendor-report - category definitions
```

## 2. Claim markers

- Syntax: `[[C<n>]]` where `<n>` is 1-4 plain ASCII digits (`[[C1]]`
  through `[[C9999]]`), uppercase `C`, no spaces, no zero-width or
  formatting characters.
- Place the marker immediately after the sentence it belongs to.
- A claim may be referenced by the same marker in several places.
- Any `[[C...]]`-shaped text that is not well-formed is an LE-01
  error. This includes `[[c1]]`, `[[C 1]]`, `[[C1 ]]` and markers
  containing zero-width characters.
- Maximum 2000 distinct claims and 500 sources per document.

## 3. Epistemic statuses

Exactly one status per claim:

| Status | Meaning | Source cell |
| --- | --- | --- |
| `verified` | The agent confirmed the fact against the source | required |
| `reported` | A source states it; the agent did not verify | required |
| `assumed` | A stated assumption or estimate | optional (`-`) |
| `generated` | Produced by the model: opinions, phrasing, structure | must be `-` |

`verified` is a strong claim about the agent's own process. When in
doubt, `reported` is the honest choice.

## 4. Source cell

One of:

- `[S<n>]` - a reference to the Sources section (LE-06 resolves it).
- A bare `https://` URL, single token, no spaces.
- A DOI of the form `10.<digits>/<suffix>` (an optional `doi:` prefix
  is tolerated).
- `-` - no source (only valid for `assumed` and `generated`).

`http://` (non-TLS) URLs are rejected: LE-07. URLs with embedded
credentials (`user:pass@host`), empty host labels (`https://./x`),
invalid ports or IPv6 literals are also rejected. `localhost` without
a port is accepted for local test fixtures.

## 5. Evidence Ledger table

- Lives under a heading named `Evidence Ledger`, matched
case-insensitively at any heading level 1-6; CommonMark closing
hashes (`## Evidence Ledger ##`) are tolerated. The first heading
registers the section; table lines in later sections with the same
heading continue the same logical table (a repeated header row is
an LE-09 error).
- Header row must be exactly `| ID | Status | Source | Note |`,
followed by exactly one separator row (`| --- | --- | --- | --- |`);
a missing separator, or one appearing mid-table, is an LE-09 error.
- Data rows: `| C<n> | <status> | <source> | <note> |` with
  `<n>` between 1 and 9999 (`[[C0]]` and `[[C10000]]` are malformed).
  - Exactly 4 columns; cells are trimmed.
  - Pipes are structural: do not use `|` inside cells.
  - A `C<n>` ID may appear in at most one row (LE-09).
- Every claim used in the body must have a row (LE-02); every row
  should be used in the body (LE-03, warning).
- Claim markers count only in body text. Markers inside ledger table
cells, inside source definition lines or inside HTML comment blocks
are data, not claim uses (LE-11).
- A linted document must use at least one claim inline. A document
  with no claims at all - and a fresh `init` scaffold - is an LE-11
  error until the first `[[C1]]` appears in the text.

## 6. Sources section

- Lives under a heading named `Sources` (matched case-insensitively
  with the same heading rules as the ledger section).
- Entry syntax: `- [S<n>] <https URL or DOI> - <short description>`
  with `<n>` between 1 and 9999. Entries are only recognized inside
  the Sources section; a body bullet like `- [S1] is the report we
  used` is plain prose and never triggers LE-08.
- Each `[S<n>]` is defined at most once (LE-08).
- URLs must be `https://` with a dotted host (LE-08); DOIs follow the
  `10.` prefix form.

## 7. Document hygiene

- UTF-8 only; a leading BOM is tolerated; NUL bytes and invalid UTF-8
  are rejected before parsing.
- Files over 5 MiB and lines over 100,000 characters are rejected.
- Zero-width, bidi and control characters anywhere in the document are
  LE-10 errors - including characters Python's `str.splitlines()`
  would treat as line separators (vertical tab, form feed, next
  line...). They are the classic carrier for hidden prompt injection,
  so the protocol forbids them outright.

## 8. Exit codes and output

`ledger.py lint <file>` exits `0` PASS (no errors; warnings allowed),
`1` FAIL (one or more gate errors), `2` tool error (unreadable,
binary, oversized or invalid input; bad usage). `init` exits `0` on
success, `1` when it refuses to touch a document that already has a
ledger section (never overwrites), `2` on tool errors. `init` can
bootstrap an empty file.

Per gate, at most 200 findings are reported; anything beyond is
summarized as a single warning, so hostile documents cannot amplify
their content into a huge report.

A fresh `init` scaffold is intentionally red: lint stays at FAIL
until the placeholder row's claim is actually used in the text with
`[[C1]]` and given an honest status.

Output formats: `--format text` (default, human), `--format markdown`
(comment-friendly table) and `--format json` (machine-readable:
`pass`, `errors`, `warnings`, `findings[]`, `stats`). `--quiet`
suppresses the report; the exit code still applies.

## 9. What the linter does NOT do

It does not fetch URLs, resolve DOIs, or judge whether a `verified`
claim is true. It enforces the structural honesty of the document:
claims are ID'd, sourced, and consistently labeled. Content
verification is a separate, online step that other skills can chain
after this gate.
