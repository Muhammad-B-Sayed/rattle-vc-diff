# Compatibility checks on other machines

The Intel Core i5-12500H ran Ubuntu 24.04.5 through WSL2 on Windows 11. The Linux scalar executable matched the [R4 build digest](../builds.sha256). The host ran 41 file checks on that executable. The additional four dense cases ran on AMD after this transfer. These results cover the Linux command. The native Windows preview remains at 0.1.

The first R4 timing attempt stopped when Windows reported low available memory. The [saved comparison](../evidence/intel/summary.csv) comes from a fresh run. It covers 20 small patches with warm inputs and memory-backed output, CPU 0 or CPUs 0 through 2 and both large-page policies. Four programs ran four timed rounds and one probe per combination. All 1,280 measured runs and 320 probes produced the expected file. The offline verifier on the AMD machine checked the raw records again.

The final series recorded at least 2,483 MiB of Windows memory available, no page-outs and no guest swap use. Cleanup removed the temporary Linux distribution. The larger release pairs were outside the memory budget.

The Mac reported memory pressure before startup, so it did not run R4. The [Mac results for R2](../../r2/checks/other-hosts.md) apply only to the older Linux executables.
