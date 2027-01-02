# Linux M2 compatibility review

This review targets the libwebp 1.6.0 consumers and the two M1 SDK builds recorded in the delivery. It covers §4.5 and §8.2 of the v0.7 plan. The evidence is kept outside the candidate archives. The Rust crate, installed consumers and upstream build definitions are unchanged.

## Offline reproduction

Check the published SHA-256 sidecar before extracting the outer archive. From the extracted directory run

```sh
bash verify.sh /absolute/path/to/new-directory
```

The full bundle includes all five parent tars. With the smaller supplement supply a second argument naming a directory containing those tars. Allow 2 GiB of temporary space. Use the same Linux x86-64 analysis environment. The package checks the recorded executable and library hashes, including Python 3.13.5, GNU tar, zstd and glibc 2.41. No QEMU, compiler, encoder process, external image corpus or network access is needed for the review. A mismatch in the environment stops the review.

- `rebuild.py` extracts one parent at a time, checks archive identities and runs the original readers in separate empty directories. M1 dynamic, static and x86 CPU records, D2, the photo matrix, C grid and faults are recalculated separately. The old reports serve as comparison targets only after their respective recomputations.
- `worker.py` runs the M1 dynamic and CPU readers, new source checks and aggregate review in fresh isolated interpreters with restricted reads and writes. `origin.py` reconstructs the Git trees and compares the SDK to the external build files. `cpureview.py` matches every additional static executable to the corresponding parent or new series consumer.
- `sequence.py` verifies the same-request encoder observations, including reused pictures, overlapping workers and deliberately incorrect provider associations. `combine.py` independently expects six combinations and validates the links across their fresh reports. Successful initial reports retain a pending replay field.
- `sign.py` runs after reconstruction. It compares all canonical result bytes and component digests, exercises a single flipped status for each group and issues the separate receipt. Missing evidence or a failed check aborts sign-off. A matching pair of incomplete reports cannot authorize a pass.

Use `coverage.csv` for counts, `checks.csv` for the 42 decisions and `controls.csv` for the rejection evidence. Each parent carries its own raw records. In the new supplement, use `index.json` to map the combination, job and request number to output bytes and decoded RGBA. A content digest may occur in multiple runs.

## New acquisition on the original test host

`bash tools/acceptance/run.sh /workspace/new-acceptance /absolute/path/to/plan.txt` expects the previously provisioned M1 and M2 workspace, toolchains and guest roots. It compiles only supplemental clients. `collect.py` freezes the series programs and plans before guest runs. `cpu_extra.py` independently locks its inputs and model settings. `seal.py freeze` locks the additional source checks and aggregate rules ahead of the developer checks. `seal.py close` materializes the decoder outputs once, indexes the raw files and makes them read-only. Use a fresh directory for each new acquisition. The original test host and its paths are unnecessary for offline review.

The functional grade covers the measured glibc and guest CPU configurations. The Ivy Bridge supplementary launches do not represent another complete matrix. No performance run, production scan count, downstream libheif-rs certification or blanket deployment claim is included.
