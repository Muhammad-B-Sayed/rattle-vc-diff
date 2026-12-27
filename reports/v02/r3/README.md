# Linux 0.2, third candidate

R3 uses an earlier block of a new file as history when preparing a full window would touch many memory pages. Large planned updates can hand completed windows to a separate writer. The [proof scope](../../../PROOF_SCOPE.md) explains the boundary between the checked copy rules and file operations.

All three [frozen binaries](builds.sha256) passed [65 GiB reconstruction and boundary checks](checks/files.txt), [98,304 randomized checks](checks/random.txt) and [28,500 tests after extraction](checks/package.txt). The [mutation test](checks/mutations.txt) rejected all 16 deliberate changes. Each binary passed 84 file comparisons on the [main suite](checks/matrix-main.csv) and [kernel releases](checks/matrix-kernel.csv) combined. Every comparison required identical output bytes.

The [small](evidence/small/summary.csv) and [medium](evidence/medium/summary.csv) comparisons used V1, R2, R3 and Lotlab on the same Ryzen 9 8945HS with warm inputs and memory-backed output. Four timed rounds followed one untimed check. The [aggregate scores](scores.csv) give each patch equal weight using the geometric mean of baseline time divided by R3 time. A ratio above one favors R3. The earlier candidate used noticeably less time on jq with large pages disabled. That regression prompted another round before testing the three largest releases for speed. They remain in the correctness suite.

See [how to repeat the tests](reproduce.md). Run `python3 -B reports/v02/recheck.py` for offline verification of the records.
