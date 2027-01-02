# Linux GNU SDK v0.1.0

[Download the release](https://github.com/lgdu/sharpyuv-rs/releases/tag/v0.1.0). The C SDK is opt-in. Keep the upstream installation and executable for rollback. The tested consumers use unmodified libwebp 1.6.0. This release covers Linux GNU on x86-64 and AArch64 only.

## Verify and install in a private prefix

Run the following in an empty directory on the target machine. The SDK contains C headers, pkg-config metadata, both library formats and the license files.

```bash
set -euo pipefail
arch=$(uname -m)
case "$arch" in
  x86_64|aarch64) ;;
  *) exit 1 ;;
esac
asset="sharpyuv-0.1.0-linux-$arch.tar.gz"
url=https://github.com/lgdu/sharpyuv-rs/releases/download/v0.1.0
for file in SHA256SUMS "$asset"; do
  curl --fail --location --proto '=https' --proto-redir '=https' --retry 2 "$url/$file" -o "$file"
done
grep -F "  $asset" SHA256SUMS | sha256sum -c -
test ! -e sdk
tar -xzf "$asset"
```

| Target | SDK SHA-256 |
|---|---|
| x86_64 | `bbee5d89b23d0abc73652d164b9091b6a94a44d98cd5dfb49d7d2160fb1bd8d2` |
| aarch64 | `6a0f644d195e4f77a778faa86397b4e1b5f0e62525ea9811562037c369d590e6` |

## Static consumers

Preserve your existing application objects and stock libwebp.a. Relink the final application using the explicit SDK archive path in place of the upstream libsharpyuv.a. Keep every other input in its original order. For example, a standard C consumer can link with the following command.

```sh
cc webp.o libwebp.a "$PWD/sdk/lib/libsharpyuv.a" -lm -o webp-p1
```

Verify the archive origin with the linker map. Keep the previous executable for rollback. The application must enable SharpYUV for the relevant RGB conversion. See [static link measurements](s1-link-x64.md) before tuning your own linker flags. Small, short-lived processes can regress. No universal speedup or co-linking guarantee for multiple Rust archives is implied.

## Shared consumers

Use a private prefix. Match the existing layout, preserve the original library and both symlinks, stop the application, swap the library and relative symlinks, and restart. Check the loaded file identity. To roll back, stop the application and restore all three entries before restarting. Avoid system-wide installation.

## Provenance and limits

The two SDKs are the original P1 builds. Their embedded build ID points to the original build revision `b82f5d9eea7ad890ccd35ffb2dbdff5929f3eb34`. The [public source snapshot](https://github.com/lgdu/sharpyuv-rs/tree/c75ea356a2ab25879764b5a469ff03e45504c443) has the identical Git tree `42ddf47cce298bf5cfb5c240e4379dd6ed13085a`. The release adds documentation and checks without altering Cargo files or product sources.

The separate `linux-<arch>.tar.gz` files are verification bundles with upstream controls and external build records. After verifying the bundle against SHA256SUMS, run the following from the tagged source checkout with Python 3.12+, a C compiler, binutils and pkg-config installed.

```bash
arch=$(uname -m)
python3 -IBS tools/release/ci.py "$PWD/linux-$arch.tar.gz" "$arch" "$PWD/accept"
```

The receiver verifies the SDK before compiling C clients. It exercises both assertion modes and restores the upstream implementation. It does not rebuild the SDK. See the [six Linux combinations](m4-linux.md), [native measurements](m3-native.md) and [static results](s1-link-x64.md) for tested environments and constraints. The SDK excludes the experimental dynamic loader variant. Older glibc versions, additional platforms and other layouts require separate validation.
