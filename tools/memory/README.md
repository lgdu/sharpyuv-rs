# Linux ARGB8 memory diagnostics

This directory covers v0.7 §5 and a subset of the new candidate's functional checks.
The SDK, development diagnostic executables and memory clients are separate binaries.
Only the reviewers read the captured results. No reviewer compiles the SDK, runs a client
or creates an input image.

## Evidence layout

* `base.json` fixes the original libwebp, upstream SharpYUV (A), prior candidate (P0),
  headers, probe and cases. `baseline.json` closes the first two runs before the P1 build.
  The parent `report.json` and `receipt.json` at this level refer exclusively to M2.
* `candidate.json` fixes the new SDK, raw Rust binaries, source archive and Git commit.
  The package verifier checks the extracted tree and both replacement controls.
* Each `ARCH/PROVIDER/runs/ID` has a JSON record and a text log. The supplementary
  large ARM cases are in `height/PROVIDER/ID`. Payloads are zlib streams in
  `blobs/SHA256`, named by the uncompressed digest. A digest may occur in many requests.
* Request 1 warms tables. Request 2 carries the measured frame. In fault cases request 3
  denies the first 72-byte workspace allocation. Request 4 repeats request 2 in the
  same process. A null allocation carries its attempted size. An r event is a realloc
  and fails review. Addresses are relative to the loaded ELF except for heap pointers.
* `bands/` holds separate Rust Stats and complete diagnostic sweeps.
  The diagnostic poisons the destination between sweeps. It retains intermediate planes,
  and references the measured final planes only after a byte-digest check.
  `regression/` contains the ordinary and wide differential and sRGB boundary checks.
* `grid/` uses the previously frozen dynamic C clients plus two static relinks per
  configuration. Counts come from the caller. They cannot supply F1 evidence.
  `cli/` records unmodified cwebp processes and loader logs.
* `smoke/raw/ARCH-GRADE/results/JOB/` contains the guest traces, stdout, raw WebP and
  RGBA. `index.json` maps each job and request to its outputs. The original M2
  verifier checks the new targets and series. Its B label means P1 in this tree.
  Reused pictures are intentional negative cases and are excluded from timings.

## Acquisition and replay

The collectors use the retained Linux M1 and M2 workspaces under /workspace.
Acquire the baseline with `measure.py baseline ROOT`, build once with `candidate.py ROOT`
at the clean candidate commit, then run `measure.py candidate ROOT`.
The review scripts can be taken from a later tools-only commit. Set up the ARM toolchain
before collecting guest or cross-linked data. `smoke.py ROOT` prepares and freezes inputs,
then `smoke.py ROOT ARCH GRADE` collects each guest. `height.py`, `cli.py` and
`gridcheck.py` take ROOT as their only argument. `bands.py` requires the two saved
diagnostic rlibs. Use `python3 -B` for collection and pass a fresh output directory.
The reference commands and toolchain for these rlibs are retained in `regression/run.sh`.

Run `python3 -B tools/memory/test_ledger.py` for the synthetic tests.
For a **completed** delivery, use the standalone `verify.sh` next to the evidence archive
and give it a new absolute directory. The worker requires the frozen x86-64 Linux
interpreter and decoder dependencies. It checks the manifest, tool bindings, source and
SDK provenance before decoding with the sealed decoder. Only the comparison process
opens the original P1 results. The raw tree is read-only. The CSV files are views of the
canonical JSON, with byte counts and native Linux VmHWM in KiB. Empty cells mean that a
measurement does not apply or lacks native evidence.

## Reading the heap figures

The counter covers synchronous glibc allocation calls whose return PC lies inside the
actual SharpYUV executable segment. The reviewer pairs frees by pointer and checks the
ordered sizes, live peaks, persistent allocations and failure position. For an even
working width p, the core payload in these cases is 36p plus 14p per allocated stage.
Preview windows are released before the main pipeline. A marginal prediction may use a
second, wider preview in other samples. The ledger deliberately rejects unknown sequences.
Neither pipeline capacity nor F1 call counts determine how many sweeps ran in a release SDK.
A process high-water mark includes the caller, libwebp and allocator overhead.
