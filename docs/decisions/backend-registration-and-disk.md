# Shared registration, validated WCS and explicit disk results

The previous GUI implemented celestial registration logic independently of the CLI.
The array-level aligner and in-memory MatchResult remain compatible. Catalog-level
registration is now shared, and standard WCS fitting is a separate scientific result
with an explicit pixel origin and held-out validation. TAN is the default; SIP is
an explicit model choice. No fit convergence flag certifies scientific accuracy.

Large workflows use separate disk-result types rather than changing DataFrame
properties into surprising lazy operations. Adaptive Cartesian partitions avoid
spherical seams; SQLite holds global candidate counts and deterministic assignments.
Source row/ID fingerprints guard positional association reuse. Parquet block stores
support selected-row retrieval and existing recipes without resident input catalogs.
Streaming QR avoids ill-conditioned normal-equation accumulation.

Consequences: disk mode requires temporary storage and explicit result directories;
it incurs I/O and may be slower than RAM for small catalogs. GUI disk inspection is
an explicit separate workflow. Full out-of-core WCS calibration and parity of every
GUI control are not implied by the first disk implementation. Refer to BACKEND_0.10.md
and the version validation report for measured behavior and remaining limitations.
