# R2 checks on other machines

Both hosts ran the Linux scalar and AVX2 executables from [the candidate manifest](../builds.sha256). The transfer included SHA-256 hashes, source files, patch files and expected results. Every positive vector required the exact output hash. Every negative vector required exit 1, the expected error text and preservation of an existing destination. Three additional files covered short data, an overlapping copy and a longer repeat, each with a window checksum.

| Test per executable | Apple silicon Mac | Intel Windows PC |
|---|---:|---:|
| Positive vectors | 30/30 | 30/30 |
| Negative vectors | 42/42 | 42/42 |
| Additional output comparisons | 3/3 | 3/3 |
| Checked window and error order suite | Not run | 58/58 |

The M3 Mac used a small Linux guest with Rosetta. Testing started after host memory pressure returned to normal. The Windows 11 Home machine used Ubuntu 24.04.5 under WSL2 on a Core i5-12500H. It also reran each rejection after creating an existing file and checked the inode, modification time and contents. The AVX-512 executable was excluded on both machines.

These were correctness checks. The [Intel timing records](../../evidence/cli-summary.csv) belong to the first candidate. Neither environment ran a new native macOS or Windows program.
