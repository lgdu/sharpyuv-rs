# P1 SDK compatibility recheck on Linux

The inputs are the completed v0.7 §5 releases for x86-64 and AArch64. The build IDs
and archive digests are fixed in setup.py and the external §5 manifest. The remaining
M1 and M2 materials supply upstream binaries, consumers, fixtures, compilation logs,
and observation tools. No earlier replacement-library outcome counts towards the six
new judgements.

## Replaying a delivery

After checking the outer SHA-256, unpack m3-p0-linux.tar. On the recorded Debian
amd64 replay host, run the following with a new destination on a volume with at least
4 GiB of free space.

    bash m3-p0-linux/verify.sh /path/to/new/check

The replay uses the frozen Python 3.13 runtime and its recorded shared libraries. A
different interpreter, dependency, tool or missing file invalidates the check. The
shell starts a fresh isolated interpreter for each suite with an empty environment
except for the locale and an unusable PATH. Audit hooks restrict parser reads, writes,
dynamic library loading, process creation and networking. Only the approved decoder
may decode captured WebP data. All expected and observed rows are reconstructed from
the sealed input tree before extracting the reference results. The signed tables are
derived only after all nine canonical reports agree byte for byte. The same code
checks the two independent runs used to produce the delivery.

The combined rules list the seven gates and the applicability of deployment,
static linkage, CPU and rollback tests for each combination. Per-suite approvals
predate the corresponding guest launches. The root manifest includes file lengths
and digests or literal symlink targets. Raw files and request associations are
under the following directories.

* matrix includes both A/A screens, the independent photo roster and two audits,
  6,576 main cases and 144 dynamic rollback requests. The two screens for each
  selected sample run before freezing the formal schedule. Only diagnostic
  scan counts are available.
* grid contains 76 runs of 1,152 cases, including upstream baselines and dynamic
  rollbacks. The parser checks calls, results, active pixels and row padding for
  both assertion configurations.
* fault contains independent negative, allocation and propagation trials. P1
  omits the former 75-byte input copy. The verifier decodes the first workspace
  call in Pipeline::new from the actual ELF and checks the nested allocator events,
  a 72-byte request with alignment 2, its result and same-process recovery.
  The external propagation control is separate.
* series and ivy contain fresh 106-request captures for each main group and
  supplementary restricted x86-64 runs. They include preconverted input,
  stale reuse and overlapping workers. The same x86-64 binaries run on both
  Haswell-noTSX and IvyBridge. The CPU probes independently execute VPADDD.
* extra includes the original installed D1 and minimal D2 deployments, the
  versioned ELF and runtime records, plus development-tool and source tests.
  The observer decoder runs outside the application root. It cannot supply any
  target dependency. On D1 its bytes must match the installed upstream decoder.
  A mismatched decoder is rejected separately.
* static records complete archive inventories, application and direct-client
  maps, missing and omitted archives, a relink with the wrong provider, crossed
  maps, and one-byte changes. S1 covers the logged application commands only.
* support holds verified §5 source and regression evidence for the exact candidate.
  Any excluded attempts are kept outside the successful raw suites.

## Recollecting on the prepared validation host

The collector assumes the original /workspace layout with the sealed m3/e,
matrix/e, grid/e, fault-final/e, upstream archives, M1 roots, preinstalled cross
tools in arch/use, prepared guest images, and the pinned qemu-system binaries.
Run bash tools/recheck/run.sh NEW_STAGING_DIRECTORY PLAN_TEXT_FILE from this
repository on a volume with room for the complete VM images and two extractions.
The collection host needs several CPU hours. Only the application links and
test diagnostics are rebuilt. Recollection creates new request IDs, timestamps,
and manifests. The same evidence can be replayed without recollecting.

A failed check exits before sign-off. Preserve the failed run and its diagnostics.
A parser correction requires a new tool approval before regenerating both reports.
There is no performance stage, general relocation claim or mixed Rust archive
claim in this workflow.
