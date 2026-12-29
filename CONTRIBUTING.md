# Contributing

Run `cargo test --locked --workspace` and `cargo fmt --all -- --check` before submitting a change. Run `cargo clippy --workspace --locked --all-targets -- -D warnings` with stable Rust. The minimum Rust version is 1.85.

For changes to arithmetic, row dependencies or SIMD, add a deterministic regression test and run [the differential suite](docs/validation.md) against upstream. Keep the scalar path available. New unsafe code must explain the runtime feature and slice bounds that make the operation valid.

For performance changes, record the compiler, machine, source revision and per-case measurements. Include any cases that regress. Keep downloaded media and local paths out of the repository. The public fixture manifests use URLs and checksums.

The project uses the BSD 3-Clause license. Preserve notices and provenance for work based on upstream.
