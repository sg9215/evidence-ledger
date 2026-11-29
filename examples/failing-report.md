# Bad Faith Report

This document is broken on purpose, one gate at a time.
Every claim in it is unsound [[C1]].
This claim has no ledger row at all [[C2]].
This one hides a malformed marker [[C3 .
A zero-width character hides right he​re [[C4]].
The status below is not in the vocabulary [[C5]].
This reference dangles [[C6]].
This source is not TLS [[C7]].
This source is broken twice [[C8]].
This one is fine, then duplicated [[C9]].
This row has an empty note [[C11]].
The ledger below mislabels, dangles, duplicates and corrupts the rest.

## Evidence Ledger

| ID | Status | Source | Note |
| --- | --- | --- | --- |
| C1 | assumed | - | Fine on its own: an honest assumption |
| C4 | confirmed | [S1] | Invalid status vocabulary |
| C5 | verified | - | verified without a source |
| C6 | reported | [S9] | Dangling source reference |
| C7 | reported | http://plain.example.com | Non-TLS URL rejected |
| C8 | verified | https://ex ample.com | Two errors: broken token and a space |
| C9 | assumed | 10.1093/bioinformatics/btac123 | Valid DOI, this row is fine |
| C9 | assumed | - | Duplicate row |
| C10 | assumed | - | Never used in the text |
| C11 | assumed | - | |

## Sources

- [S1] https://example.org/one - first definition
- [S1] https://example.org/two - duplicate definition
- [S2] not-a-valid-location - malformed entry
