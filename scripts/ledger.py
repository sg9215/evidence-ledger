#!/usr/bin/env python3
"""Evidence Ledger - offline claim-integrity linter for AI-written reports.

Reads a Markdown document that follows the Evidence Ledger protocol
(see references/protocol.md) and checks it against 12 gates, LE-01..LE-12.
The tool is deterministic, dependency-free and never touches the network.

Usage:
    python scripts/ledger.py lint report.md [--format text|markdown|json] [--quiet]
    python scripts/ledger.py init report.md

Exit codes:
    0  PASS   - no gate errors (warnings allowed)
    1  FAIL   - one or more gate errors
    2  ERROR  - tool error: unreadable file, binary input, size cap, bad usage
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

TOOL = "ledger.py"
VERSION = "1.0.0"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2

# Hard limits keep parsing bounded in time and memory.
MAX_FILE_BYTES = 5 * 1024 * 1024          # 5 MiB
MAX_CLAIMS = 2000                          # distinct claim IDs
MAX_SOURCES = 500                          # distinct source IDs
MAX_LINE_CHARS = 100000                    # 100k chars per line
MAX_FINDINGS_PER_GATE = 200                # per-gate reporting cap

VALID_STATUSES = ("verified", "reported", "assumed", "generated")
HEADER_CELLS = ("ID", "Status", "Source", "Note")

# A well-formed claim marker: [[C12]] with plain ASCII digits, C1..C9999.
RE_CLAIM = re.compile(r"\[\[C([1-9][0-9]{0,3})\]\]")
# Something that LOOKS like a claim marker but is not well formed:
# lowercase c, zero-width characters, zero, five digits, missing digits.
RE_CLAIM_LIKE = re.compile(r"\[\[\s*[Cc][^\]\n]{0,16}\]?\]?")
# A ledger table data row: first cell is Cn (C1..C9999).
RE_ROW_ID = re.compile(r"^C([1-9][0-9]{0,3})$")
# A source reference inside a ledger cell: [S3]
RE_SOURCE_REF = re.compile(r"^\[S([1-9][0-9]{0,3})\]$")
# A source definition line under Sources: - [S3] https://... description
RE_SOURCE_ENTRY = re.compile(r"^-\s*\[S([1-9][0-9]{0,3})\]\s+(\S+).*$")
# A Markdown heading. The line is stripped before matching, which keeps
# this regex linear (no trailing \s* backtracking).
RE_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)$")

# URL/DOI shapes accepted in the Source column and Sources section.
RE_URL = re.compile(r"^(https?)://([^/\s]+)(/[^\s]*)?$")
RE_DOI = re.compile(r"^10\.\d{4,9}/\S+$")

LEDGER_SECTION = "evidence ledger"
SOURCES_SECTION = "sources"


class Finding(object):
    """One gate result. Messages must never embed document prose."""

    __slots__ = ("gate", "severity", "message")

    def __init__(self, gate, severity, message):
        self.gate = gate
        self.severity = severity
        self.message = message

    def as_dict(self):
        return {"gate": self.gate, "severity": self.severity,
                "message": self.message}


def error(gate, message):
    return Finding(gate, "ERROR", message)


def warning(gate, message):
    return Finding(gate, "WARN", message)


class BoundedReport(object):
    """Collects findings with a per-gate cap to bound memory and output.

    The first MAX_FINDINGS_PER_GATE findings of each gate are kept;
    anything beyond is counted and summarized as one extra warning,
    so a hostile document cannot amplify its content into a huge report.
    """

    def __init__(self):
        self.items = []
        self._counts = {}
        self.cap = MAX_FINDINGS_PER_GATE

    def append(self, finding):
        key = (finding.gate, finding.severity)
        self._counts[key] = self._counts.get(key, 0) + 1
        if self._counts[key] <= self.cap:
            self.items.append(finding)

    def finish(self):
        out = self.items[:]
        for (gate, _sev), count in sorted(self._counts.items()):
            if count > self.cap:
                out.append(warning(
                    gate, "%d further %s findings suppressed" %
                    (count - self.cap, gate)))
        return out


# --------------------------------------------------------------------------
# Input loading - validation happens before any parsing.
# --------------------------------------------------------------------------

def load_text(path, allow_empty=False):
    """Read a UTF-8 text file with size and binary checks.

    Returns (text, error_message). On error, text is None.
    Never raises: all failures become exit-2 tool errors.
    """
    try:
        if not path.exists():
            return None, "file not found: %s" % path
        if not path.is_file():
            return None, "not a regular file: %s" % path
        size = path.stat().st_size
        if size == 0 and not allow_empty:
            return None, "file is empty: %s" % path
        if size > MAX_FILE_BYTES:
            return None, ("file is %d bytes, over the %d byte limit"
                          % (size, MAX_FILE_BYTES))
        raw = path.read_bytes()
    except OSError as exc:
        # OSError messages contain no document content.
        return None, "cannot read %s: %s" % (path, exc.strerror or exc)
    if b"\x00" in raw:
        return None, "file contains NUL bytes (binary input rejected)"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "file is not valid UTF-8"
    if text.startswith("\ufeff"):
        text = text[1:]  # tolerate a BOM
    for line in text.splitlines():
        if len(line) > MAX_LINE_CHARS:
            return None, ("line exceeds %d characters (refusing to "
                          "parse an oversized line)" % MAX_LINE_CHARS)
    return text, None


# --------------------------------------------------------------------------
# Hidden-character scan (anti-injection hygiene).
# --------------------------------------------------------------------------

def scan_hidden_characters(text):
    """Find zero-width / bidi / control characters used to hide content.

    Splits only on \\n so that characters Python's splitlines() would
    treat as line separators (vertical tab, form feed, NEL, ...) are
    still seen by this scan instead of vanishing into line breaks.
    Returns a list of (line_no, char_name), capped at 10 findings.
    """
    hits = []
    for idx, line in enumerate(text.split("\n"), start=1):
        for ch in line:
            if ch in "\t\n\r":
                continue
            if unicodedata.category(ch) in ("Cc", "Cf"):
                hits.append(
                    (idx, unicodedata.name(ch, "U+%04X" % ord(ch))))
                if len(hits) >= 10:
                    return hits
    return hits


# --------------------------------------------------------------------------
# Document model.
# --------------------------------------------------------------------------

class Document(object):
    """Parsed view of a protocol document.

    HTML comment blocks are inert: their content yields no claims, no
    headings, no table rows and no source entries. Ledger table lines
    and source definition lines never register claim uses, so a marker
    hidden in a note cell or in the Sources list cannot satisfy LE-11.

    Attributes:
        claim_uses       claim IDs used inline in body text, in order
        table_lines      raw ledger table lines: {cells, line}
        sources          source ID -> {"token": str, "line": int}
        source_entries   every source definition line: {id, token, line}
        ledger_lineno    line of the Evidence Ledger heading (or None)
        sources_lineno   line of the Sources heading (or None)
    """

    def __init__(self, text):
        self.text = text
        self.section = None
        self.claim_uses = []
        self.table_lines = []
        self.sources = {}
        self.source_entries = []
        self.ledger_lineno = None
        self.sources_lineno = None
        self._parse()

    def _parse(self):
        in_comment = False
        for lineno, line in enumerate(self.text.splitlines(), start=1):
            if in_comment:
                if "-->" in line:
                    in_comment = False
                    active = line.split("-->", 1)[1]
                    self._process_line(active, lineno)
                continue
            if "<!--" in line:
                before, after = line.split("<!--", 1)
                if "-->" in after:
                    closing, tail = after.split("-->", 1)
                    self._process_line(before + tail, lineno)
                else:
                    self._process_line(before, lineno)
                    in_comment = True
                continue
            self._process_line(line, lineno)

    def _process_line(self, line, lineno):
        m = self._match_heading(line)
        if m is not None:
            self.section = m
            if m == LEDGER_SECTION and self.ledger_lineno is None:
                self.ledger_lineno = lineno
            if m == SOURCES_SECTION and self.sources_lineno is None:
                self.sources_lineno = lineno
            return
        if self.section == LEDGER_SECTION and line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            self.table_lines.append({"cells": cells, "line": lineno})
            return  # table lines never register claim uses
        if self.section == SOURCES_SECTION:
            sm = RE_SOURCE_ENTRY.match(line)
            if sm:
                sid = int(sm.group(1))
                self.source_entries.append(
                    {"id": sid, "token": sm.group(2), "line": lineno})
                self.sources.setdefault(
                    sid, {"token": sm.group(2), "line": lineno})
                return  # source lines never register claim uses
        self.claim_uses.extend(int(n) for n in RE_CLAIM.findall(line))

    def _match_heading(self, line):
        """Return the lowercased heading text if line is a heading."""
        m = RE_HEADING.match(line.strip())
        if m is None:
            return None
        # tolerate CommonMark closing hashes: "## Name ##"
        # (linear backward walk; a regex tail search would backtrack
        # quadratically on long space runs)
        return strip_closing_hashes(m.group(2)).strip().lower()


def source_token_valid(token):
    """Validate a Source token: an https URL or a DOI.

    Returns (ok, reason).
    """
    if token.lower().startswith("doi:"):
        token = token[4:]
    if token.startswith("10."):
        if RE_DOI.match(token):
            return True, ""
        return False, "malformed DOI (expected 10.prefix/suffix)"
    m = RE_URL.match(token)
    if not m:
        return False, "not an https URL or DOI"
    if m.group(1).lower() != "https":
        return False, "http is not accepted (use https or a DOI)"
    authority = m.group(2)
    if authority.startswith("["):
        return False, "IPv6 literals are not accepted"
    if "@" in authority:
        return False, "embedded credentials in URLs are not accepted"
    host = authority
    if ":" in authority:
        host, port = authority.rsplit(":", 1)
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            return False, "invalid port"
    labels = host.split(".")
    if any(not label for label in labels):
        return False, "host has empty labels"
    if host != "localhost" and "." not in host:
        return False, "host has no dot"
    for ch in host:
        if unicodedata.category(ch) in ("Cf", "Cc"):
            return False, "host contains hidden characters"
    return True, ""


def is_separator_row(cells):
    """A table row made only of dashes and colons, e.g. --- | :---."""
    joined = "".join(cells)
    return bool(joined) and set(joined) <= set("-: ")


def strip_closing_hashes(title):
    """Remove a CommonMark closing sequence (spaces + hashes) from a
    heading title, in linear time. "Evidence Ledger ##" -> "Evidence
    Ledger"; "C#" is unchanged (no space before the hash)."""
    if not title.endswith("#"):
        return title
    i = len(title)
    while i > 0 and title[i - 1] == "#":
        i -= 1
    j = i
    while j > 0 and title[j - 1] in " \t":
        j -= 1
    if 0 < j < i:
        return title[:j]
    return title


# --------------------------------------------------------------------------
# The 12 gates.
# --------------------------------------------------------------------------

def lint_document(text):
    """Run gates LE-01..LE-12. Returns (findings, stats)."""
    findings = BoundedReport()
    stats = {"claims": 0, "rows": 0, "sources": 0,
             "by_status": {s: 0 for s in VALID_STATUSES}}

    doc = Document(text)

    # --- LE-10: document hygiene (hidden characters) --------------------
    for lineno, name in scan_hidden_characters(text):
        findings.append(error(
            "LE-10", "hidden character %s on line %d" % (name, lineno)))

    # --- LE-01: claim syntax --------------------------------------------
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in RE_CLAIM_LIKE.finditer(line):
            if not RE_CLAIM.match(m.group(0)):
                findings.append(error(
                    "LE-01", "malformed claim marker near line %d "
                    "(expected [[C<n>]] with plain digits)" % lineno))
    distinct_claims = set(doc.claim_uses)
    if len(distinct_claims) > MAX_CLAIMS:
        findings.append(error(
            "LE-01", "document uses %d distinct claims, over the %d limit"
            % (len(distinct_claims), MAX_CLAIMS)))
    if len(doc.sources) > MAX_SOURCES:
        findings.append(error(
            "LE-01", "document defines %d sources, over the %d limit"
            % (len(doc.sources), MAX_SOURCES)))

    # --- LE-11: ledger presence ------------------------------------------
    # A linted document must (1) use at least one claim inline,
    # (2) carry an Evidence Ledger section for its claims, and
    # (3) not have a table with zero claims used (fresh init stays red).
    used_ids = set(doc.claim_uses)
    if not used_ids:
        if not doc.table_lines:
            findings.append(error(
                "LE-11", "document has no claims and no Evidence Ledger "
                "table (not a protocol document?)"))
        else:
            findings.append(error(
                "LE-11", "ledger table exists but no claims are used in "
                "the text - tag a sentence with [[C1]] first"))
    elif doc.ledger_lineno is None:
        findings.append(error(
            "LE-11", "document uses %d claims but has no '## Evidence "
            "Ledger' section" % len(used_ids)))

    # --- LE-09: ledger table structure -----------------------------------
    # The table must open with the exact header row, be followed by one
    # separator row, and continue with well-formed unique data rows.
    header_seen = False
    header_line = None
    sep_seen = False
    rows = {}          # row_id -> line number
    bad_lines = set()  # table lines with structural errors (skip later)
    for entry in doc.table_lines:
        cells, lineno = entry["cells"], entry["line"]
        if is_separator_row(cells):
            if header_seen and not sep_seen:
                sep_seen = True
            else:
                findings.append(error(
                    "LE-09", "separator row on line %d is only allowed "
                    "directly after the header row" % lineno))
                bad_lines.add(lineno)
            continue
        if not header_seen:
            header_seen = True
            header_line = lineno
            if tuple(cells) != HEADER_CELLS:
                findings.append(error(
                    "LE-09", "ledger table header on line %d must be "
                    "| ID | Status | Source | Note |" % lineno))
                bad_lines.add(lineno)
            continue
        if tuple(cells) == HEADER_CELLS:
            findings.append(error(
                "LE-09", "duplicate header row on line %d" % lineno))
            bad_lines.add(lineno)
            continue
        if not sep_seen:
            findings.append(error(
                "LE-09", "header on line %d must be followed by a "
                "separator row (| --- | --- | --- | --- |)" % header_line))
            sep_seen = True  # report once
        if len(cells) != 4:
            findings.append(error(
                "LE-09", "ledger row on line %d has %d cells (expected 4)"
                % (lineno, len(cells))))
            bad_lines.add(lineno)
            continue
        if not RE_ROW_ID.match(cells[0]):
            findings.append(error(
                "LE-09", "ledger row on line %d does not start with C<n>"
                % lineno))
            bad_lines.add(lineno)
            continue
        if cells[0] in rows:
            findings.append(error(
                "LE-09", "duplicate ledger row %s on lines %d and %d"
                % (cells[0], rows[cells[0]], lineno)))
            bad_lines.add(lineno)
            continue
        rows[cells[0]] = lineno
    if header_seen and not sep_seen and len(doc.table_lines) > 1:
        # header present, more table lines followed, but no separator
        findings.append(error(
            "LE-09", "header on line %d must be followed by a separator "
            "row (| --- | --- | --- | --- |)" % header_line))

    stats["rows"] = len(rows)
    stats["sources"] = len(doc.sources)
    stats["claims"] = len(used_ids)

    # --- LE-02 / LE-03: claims vs rows ------------------------------------
    claim_ids = {"C%d" % n for n in distinct_claims}
    for cid in sorted(claim_ids - set(rows)):
        findings.append(error(
            "LE-02", "claim %s is used in text but has no ledger row" % cid))
    for cid in sorted(set(rows) - claim_ids):
        findings.append(warning(
            "LE-03", "ledger row %s is defined but never used in text" % cid))

    # --- LE-04 / LE-05 / LE-06 / LE-07 -------------------------------------
    for entry in doc.table_lines:
        cells, lineno = entry["cells"], entry["line"]
        if lineno in bad_lines or len(cells) != 4:
            continue  # structural problems already reported by LE-09
        row_id, status, source, note = cells
        if row_id not in rows or rows[row_id] != lineno:
            continue  # malformed or duplicate row: already reported
        if tuple(cells) == HEADER_CELLS:
            continue

        if status not in VALID_STATUSES:
            # Do not echo the status cell: it is document prose and must
            # never reach output (credential / injection safety).
            findings.append(error(
                "LE-04", "row %s on line %d has an invalid status "
                "(expected one of: %s)"
                % (row_id, lineno, ", ".join(VALID_STATUSES))))
            continue

        stats["by_status"][status] += 1

        # LE-05: status / source consistency
        if status in ("verified", "reported") and source == "-":
            findings.append(error(
                "LE-05", "row %s is '%s' but has no source ('-' is only "
                "allowed for assumed/generated claims)" % (row_id, status)))
        if status == "generated" and source != "-":
            findings.append(error(
                "LE-05", "row %s is 'generated' so its source must be '-'"
                % row_id))
        if status in ("verified", "reported", "assumed") and not source:
            findings.append(error(
                "LE-05", "row %s has an empty source cell" % row_id))

        # LE-06 / LE-07: the source cell
        if source and source != "-":
            mref = RE_SOURCE_REF.match(source)
            if mref:
                sid = int(mref.group(1))
                if sid not in doc.sources:
                    findings.append(error(
                        "LE-06", "row %s references [S%d] but the Sources "
                        "section does not define it" % (row_id, sid)))
            elif source.startswith("[S"):
                findings.append(error(
                    "LE-07", "row %s has a malformed source reference "
                    "(expected [S<n>] with n between 1 and 9999)" % row_id))
            else:
                ok, why = source_token_valid(source)
                if not ok:
                    findings.append(error(
                        "LE-07", "row %s has invalid source token: %s"
                        % (row_id, why)))
                if " " in source:
                    findings.append(error(
                        "LE-07", "row %s source cell must be a single token "
                        "(https URL, DOI or [S<n>])" % row_id))
        if note == "" and status != "generated":
            findings.append(warning(
                "LE-12", "row %s has an empty note" % row_id))

    # --- LE-08: duplicate / malformed source definitions ------------------
    # Scoped to the Sources section by the parser (body bullets like
    # "- [S1] is the report we used" must not trigger this gate).
    seen_sources = {}
    for entry in doc.source_entries:
        sid, token, lineno = entry["id"], entry["token"], entry["line"]
        if sid in seen_sources:
            findings.append(error(
                "LE-08", "source [S%d] defined twice (lines %d and %d)"
                % (sid, seen_sources[sid], lineno)))
            continue
        seen_sources[sid] = lineno
        ok, why = source_token_valid(token)
        if not ok:
            findings.append(error(
                "LE-08", "source [S%d] has invalid location: %s"
                % (sid, why)))

    # --- LE-12: honesty mix --------------------------------------------------
    evidenced = (stats["by_status"]["verified"]
                 + stats["by_status"]["reported"])
    if stats["claims"] >= 5 and evidenced == 0:
        findings.append(warning(
            "LE-12", "document has %d claims but none are verified or "
            "reported - check the honesty mix" % stats["claims"]))

    return findings.finish(), stats


# --------------------------------------------------------------------------
# Rendering.
# --------------------------------------------------------------------------

def render_text(path, findings, stats):
    errs = [f for f in findings if f.severity == "ERROR"]
    warns = [f for f in findings if f.severity == "WARN"]
    out = ["evidence-ledger %s  -  %s" % (VERSION, path)]
    out.append("claims: %d  rows: %d  sources: %d  "
               "(verified %d / reported %d / assumed %d / generated %d)"
               % (stats["claims"], stats["rows"], stats["sources"],
                  stats["by_status"]["verified"],
                  stats["by_status"]["reported"],
                  stats["by_status"]["assumed"],
                  stats["by_status"]["generated"]))
    if findings:
        out.append("")
        out.append("GATE   SEVERITY  MESSAGE")
        for f in findings:
            out.append("%-6s %-8s  %s" % (f.gate, f.severity, f.message))
    out.append("")
    out.append("RESULT: %s (%d errors, %d warnings)"
               % ("PASS" if not errs else "FAIL", len(errs), len(warns)))
    return "\n".join(out)


def render_markdown(path, findings, stats):
    errs = [f for f in findings if f.severity == "ERROR"]
    out = ["## Evidence Ledger lint - %s" % path, "",
           "- Claims: **%d**  Rows: **%d**  Sources: **%d**"
           % (stats["claims"], stats["rows"], stats["sources"]),
           "- verified %d / reported %d / assumed %d / generated %d"
           % (stats["by_status"]["verified"], stats["by_status"]["reported"],
              stats["by_status"]["assumed"],
              stats["by_status"]["generated"]), ""]
    if findings:
        out.append("| Gate | Severity | Message |")
        out.append("| --- | --- | --- |")
        for f in findings:
            out.append("| %s | %s | %s |"
                       % (f.gate, f.severity, f.message))
        out.append("")
    out.append("**%s** - %d errors, %d warnings"
               % ("PASS" if not errs else "FAIL", len(errs),
                  len([f for f in findings if f.severity == "WARN"])))
    return "\n".join(out)


def render_json(path, findings, stats):
    errs = [f for f in findings if f.severity == "ERROR"]
    return json.dumps({
        "tool": "evidence-ledger", "version": VERSION, "file": str(path),
        "pass": not errs, "errors": len(errs),
        "warnings": len(findings) - len(errs),
        "findings": [f.as_dict() for f in findings],
        "stats": stats,
    }, indent=2)


# --------------------------------------------------------------------------
# Commands.
# --------------------------------------------------------------------------

LEDGER_SKELETON = """

## Evidence Ledger

| ID | Status | Source | Note |
| --- | --- | --- | --- |
| C1 | generated | - | Replace with your first claim |

## Sources

<!-- - [S1] https://example.org/page - what this source supports -->
"""


def cmd_init(path):
    """Append a ledger skeleton. Refuses to touch an existing section."""
    text, err = load_text(path, allow_empty=True)
    if err:
        sys.stderr.write("init: %s\n" % err)
        return EXIT_ERROR
    for line in text.splitlines():
        m = RE_HEADING.match(line.strip())
        if m and strip_closing_hashes(m.group(2)).strip().lower() == \
                LEDGER_SECTION:
            sys.stderr.write(
                "init: refusing to add a second Evidence Ledger "
                "section (one already exists, heading level %s)\n"
                % m.group(1))
            return EXIT_FAIL
    if text.strip():
        new_text = text.rstrip("\n") + "\n" + LEDGER_SKELETON
    else:
        new_text = LEDGER_SKELETON.lstrip("\n")
    try:
        path.write_text(new_text, encoding="utf-8")
    except OSError as exc:
        sys.stderr.write("init: cannot write %s: %s\n"
                         % (path, exc.strerror or exc))
        return EXIT_ERROR
    print("init: Evidence Ledger skeleton appended to %s" % path)
    return EXIT_PASS


def cmd_lint(path, fmt, quiet):
    text, err = load_text(path)
    if err:
        sys.stderr.write("lint: %s\n" % err)
        return EXIT_ERROR
    findings, stats = lint_document(text)
    if not quiet:
        if fmt == "json":
            print(render_json(path, findings, stats))
        elif fmt == "markdown":
            print(render_markdown(path, findings, stats))
        else:
            print(render_text(path, findings, stats))
    errs = [f for f in findings if f.severity == "ERROR"]
    return EXIT_PASS if not errs else EXIT_FAIL


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog=TOOL,
        description="Offline claim-integrity linter for the Evidence "
                    "Ledger protocol.")
    parser.add_argument("--version", action="version",
                        version="evidence-ledger %s" % VERSION)
    sub = parser.add_subparsers(dest="command")

    p_lint = sub.add_parser("lint", help="check a document against "
                                         "gates LE-01..LE-12")
    p_lint.add_argument("file", help="Markdown file to lint")
    p_lint.add_argument("--format", choices=["text", "markdown", "json"],
                        default="text")
    p_lint.add_argument("--quiet", action="store_true",
                        help="no report, exit code only")

    p_init = sub.add_parser("init", help="append an Evidence Ledger "
                                          "skeleton to a document")
    p_init.add_argument("file", help="Markdown file to update")

    args = parser.parse_args(argv)
    if args.command == "lint":
        return cmd_lint(Path(args.file), args.format, args.quiet)
    if args.command == "init":
        return cmd_init(Path(args.file))
    parser.print_help(sys.stderr)
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
