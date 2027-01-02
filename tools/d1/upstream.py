# SPDX-License-Identifier: BSD-3-Clause
"""Build the unmodified libwebp consumers once. Never configure in the source tree."""
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
TARBALL = "libwebp-1.6.0.tar.gz"
SHA = "e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564"
LIB = "libsharpyuv.so.0.1.2"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inventory(root):
    return {str(p.relative_to(root)): [p.stat().st_size, digest(p)]
            for p in sorted(root.rglob("*")) if p.is_file()}


def write(path, data):
    with path.open("x") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    path.chmod(0o444)


def fixtures(out):
    # Raw pixels and a lossless PNG of those exact bytes, filter type 0.
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data)))

    for w, h in [(4, 2), (5, 5)]:
        base = out / f"{w}x{h}"
        rows = [b"".join(bytes((255, 0, 0, 255) if x < w // 2 or
                               (w == 5 and (x + y) % 3 == 1) else (0, 0, 255, 255))
                         for x in range(w)) for y in range(h)]
        rgba = b"".join(rows)
        base.with_suffix(".rgba").write_bytes(rgba)
        base.with_suffix(".argb").write_bytes(b"".join(
            rgba[i+3:i+4] + rgba[i:i+3] for i in range(0, len(rgba), 4)))
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows)))
        base.with_suffix(".png").write_bytes(png + chunk(b"IEND", b""))


def build(work, archive, toolchain=None):
    src = work / "libwebp-1.6.0"
    record = work / "upstream"
    record.mkdir()
    log = record / "build.log"

    def run(*args):
        with log.open("a") as f:
            print("+", shlex.join(list(map(str, args))), file=f, flush=True)
            subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, check=True)

    if not archive:
        archive = work / TARBALL
        run("curl", "-fsSL", "--retry", "3",
            "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/" + TARBALL,
            "-o", archive)
    require(digest(archive) == SHA, "upstream tarball SHA-256")
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="data")
    for p in [src, *src.rglob("*")]:
        p.chmod(p.stat().st_mode & ~0o222)
    write(record / "source.json", inventory(src))
    for h in ("sharpyuv.h", "sharpyuv_csp.h"):
        require(digest(src/"sharpyuv"/h) == digest(ROOT/"capi/include/sharpyuv"/h), h)
    for tool in ("cmake", "cc", "ld", "make"):
        run(tool, "--version")
    if toolchain:
        shutil.copyfile(toolchain, record/"toolchain.cmake")
    for name, shared in (("dynamic", "ON"), ("static", "OFF")):
        prefix = work / name
        obj = work / ("build-" + name)
        run("cmake", "-S", src, "-B", obj, "-G", "Unix Makefiles",
            *(["--toolchain", str(toolchain)] if toolchain else []),
            "-DCMAKE_INSTALL_PREFIX=" + str(prefix), "-DCMAKE_INSTALL_LIBDIR=lib",
            "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=" + shared,
            "-DWEBP_ENABLE_SIMD=ON", "-DWEBP_BUILD_CWEBP=ON",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            *["-DWEBP_BUILD_" + opt + "=OFF" for opt in
              ("EXTRAS", "ANIM_UTILS", "DWEBP", "GIF2WEBP", "IMG2WEBP", "VWEBP",
               "WEBPINFO", "WEBPMUX", "LIBWEBPMUX", "WEBP_JS")])
        run("cmake", "--build", obj, "--parallel", "4", "--verbose")
        run("cmake", "--install", obj)
        files = record / name
        files.mkdir()
        for f in ("CMakeCache.txt", "install_manifest.txt", "compile_commands.json"):
            shutil.copyfile(obj / f, files / f)
        for link in obj.rglob("link.txt"):
            shutil.copyfile(link, files / ("-".join(link.relative_to(obj).parts)))
        write(files / "install.json", inventory(prefix))
    original = work / "dynamic/lib" / LIB
    arm = original.read_bytes()[18:20] == b"\xb7\0"
    kernel = "SharpYuvUpdateY_NEON" if arm else "SharpYuvUpdateY_SSE2"
    require(kernel in subprocess.check_output(["nm", original], text=True), "missing " + kernel)
    for lib in (original, work/"static/lib/libsharpyuv.a", work/"static/lib/libwebp.a"):
        shutil.copy2(lib, record / lib.name)
    fixtures(record)
    check_source(work)


def client(work, cc="cc"):
    record = work / "upstream"
    lib = work / "dynamic/lib"
    src = work / "libwebp-1.6.0"
    with (record / "client.log").open("x") as log:
        for args in ([cc, "-std=c11", "-O2", "-pthread", "-Wall", "-Wextra", "-Werror",
                      "-I", src, "-c", ROOT/"tools/d1/client.c", "-o", record/"client.o"],
                     [cc, record/"client.o", "-L", lib, "-Wl,-rpath," + str(lib),
                      "-lsharpyuv", "-pthread", "-o", record/"client"]):
            print("+", shlex.join(list(map(str, args))), file=log, flush=True)
            subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True)
    for file in (record/"client", work/"dynamic/bin/cwebp", work/"dynamic/lib/libwebp.so.7",
                 lib/LIB):
        metadata = subprocess.check_output(["readelf", "-WdhVs", file], text=True)
        (record/(file.name + ".elf")).write_text(metadata)
        if file != lib/LIB:
            require("[libsharpyuv.so.0]" in metadata, f"{file} needs separate SharpYUV")
        if file.name == "client":
            require("[libwebp.so" not in metadata, "direct client linked against WebP")
        if file.name == "cwebp":
            require("[libwebp.so.7]" in metadata and "[libpng" in metadata,
                    "expected shared libwebp and PNG input")


def check_source(work):
    require(inventory(work/"libwebp-1.6.0") ==
            json.loads((work/"upstream/source.json").read_text()), "upstream changed")
