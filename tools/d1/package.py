#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Build one Linux SDK from a Git snapshot, or check its sealed inputs offline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
BASE = "3cd5f96d67e7a560e0f00bd73621c4e7042e58da"
SONAME = "libsharpyuv.so.0"
LIBS = {"libsharpyuv_c.so": SONAME + ".1.2", "libsharpyuv_c.a": "libsharpyuv.a"}
LINKS = {"libsharpyuv.so": SONAME, SONAME: LIBS["libsharpyuv_c.so"]}
PUBLIC = {"SharpYuv" + name for name in ("GetVersion", "GetConversionMatrix",
          "ComputeConversionMatrix", "OptionsInitInternal", "Convert", "ConvertWithOptions")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def manifest(directory):
    return {str(p.relative_to(directory)): sha(p) for p in sorted(directory.rglob("*"))
            if not p.is_symlink() and p.is_file()}


def write(file, data):
    file.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")


def read(file):
    return json.loads(file.read_text())


def run(*args, cwd=ROOT, env=None):
    if env is None:
        env = dict(os.environ, LC_ALL="C")
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def inspect(file, raw):
    shared = file.suffix == ".so"
    text = run("readelf", "-W", "--dyn-syms" if shared else "-s", file)
    exports = [line for line in text.splitlines()
               if " GLOBAL " in line and " UND " not in line]
    (raw / (file.name + ".exports")).write_text("\n".join(exports) + "\n")
    record = dict(size=file.stat().st_size, sha256=sha(file),
                  symbols=sorted(x.split()[-1] for x in exports if " SharpYuv" in x))
    if shared:
        elf = run("readelf", "-WhdV", file)
        (raw / "elf.txt").write_text(elf + "\n")
        match = re.search(r"\(SONAME\).*?\[(.*?)\]", elf)
        record["soname"] = match[1] if match else None
        record["needed"] = re.findall(r"\(NEEDED\).*?\[(.*?)\]", elf)
    return record


def check_flags(log, target):
    # Both target crates must use rustc's default CPU for this target. Per-function
    # #[target_feature] specializations never appear as global rustc options.
    crates = set()
    for line in log.splitlines():
        if "Running `" not in line or "--crate-name " not in line:
            continue
        args = shlex.split(line.split("Running `", 1)[1].rstrip("`"))
        if "--target" not in args:  # host build script
            continue
        require(args[args.index("--target") + 1] == target, "unexpected target")
        name = args[args.index("--crate-name") + 1]
        crates.add(name)
        for arg in args:
            if re.match(r"^(?:-C|--codegen=)?(?:target-cpu|target-feature|llvm-args)=", arg):
                raise ValueError(f"{name} CPU override: {arg}")
    require(crates == {"sharpyuv", "sharpyuv_c"}, "missing or extra target crate")
    require("native-static-libs:" in log and "-shared" in log, "incomplete link log")
    inputs = log.replace(f"-Wl,-soname,{SONAME}", "")
    require(not re.search(r"libsharpyuv\.(a|so)|-lsharpyuv\b", inputs), "unexpected C input")


def cpu_controls(log, target):
    # The unmodified build already includes function-local SIMD. Mutate only
    # the global compilation options in independent copies of its log.
    check_flags(log, target)
    tests = {"sharpyuv": "-Ctarget-cpu=native"}
    if target.startswith("x86_64"):
        tests = {"sharpyuv_c": "-C target-feature=+avx2", "sharpyuv": "-Ctarget-cpu=x86-64-v3"}
    failures = {}
    for crate, flag in tests.items():
        key = f"--crate-name {crate} "
        bad = log.replace(key, f"{key}{flag} ", 1)
        try:
            check_flags(bad, target)
        except ValueError as error:
            require(str(error).startswith(f"{crate} CPU override:"), str(error))
            failures[flag] = str(error)
        else:
            raise ValueError(f"accepted {crate} {flag}")
    return failures


def member_sources(archive, log, env):
    # Match every non-C-ABI object to an actual Rust archive in the linker log.
    sources = {}
    for path in re.findall(r'"([^"]+\.rlib)"', log):
        for name in run("ar", "t", path, env=env).splitlines():
            sources[name] = path
    result = []
    for name in run("ar", "t", archive, env=env).splitlines():
        source = "sharpyuv-capi" if name.startswith("sharpyuv_c.") else sources.get(name)
        require(source, f"unidentified archive member {name}")
        result.append([name, source])
    require(result, "empty archive")
    return result


def build(out, baseline, arm_linker=None):
    out.mkdir(parents=True)
    raw = out / "raw"
    raw.mkdir()
    commit = run("git", "rev-parse", BASE if baseline else "HEAD")
    tree = run("git", "rev-parse", commit + "^{tree}")
    sysroot = Path(run("rustc", "--print", "sysroot"))
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        src = work / "src"
        src.mkdir()
        # Exclude developer target directories, reference builds and Cargo caches.
        subprocess.run(["tar", "-x", "-C", src], check=True, input=subprocess.check_output(
            ["git", "archive", commit], cwd=ROOT))
        require(not any(p.is_symlink() for p in src.rglob("*")), "unexpected linked source")
        for path in (src, *src.parents):
            for name in ("config", "config.toml"):
                require(not (path / ".cargo" / name).exists(), f"unexpected Cargo config in {path}")
        files = manifest(src)
        require(not any(p.endswith((".a", ".o", ".so", ".rlib")) for p in files),
                "unexpected binary in source archive")
        env = dict(PATH=f"{sysroot}/bin:/usr/bin:/bin", HOME=tmp,
                   CARGO_HOME=str(work / "cargo"), CARGO_TARGET_DIR=str(work / "target"),
                   TMPDIR=tmp, LC_ALL="C", CARGO_INCREMENTAL="0")
        versions = {t: run(t, flag, env=env) for t, flag in [
            ("rustc", "-vV"), ("cargo", "-Vv"), ("cc", "--version"), ("ld", "--version")]}
        target = re.search(r"^host: (.*)$", versions["rustc"], re.M)[1]
        if arm_linker:
            target = "aarch64-unknown-linux-gnu"
            env["CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER"] = str(arm_linker)
            versions["cross_linker"] = run(arm_linker, "--version", env=env)
            versions["cross_linker_sha256"] = sha(arm_linker)
        require(target in ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"), target)
        metadata = json.loads(run("cargo", "metadata", "--format-version=1", "--frozen",
                                  env=env, cwd=src))
        require({Path(p["manifest_path"]) for p in metadata["packages"]} ==
                {src / "Cargo.toml", src / "capi/Cargo.toml"}, "unexpected dependency")
        write(raw / "metadata.json", metadata)
        cmd = ["cargo", "rustc", "--release", "--frozen", "--target", target,
               "-p", "sharpyuv-capi", "-vv", "--", "--print", "native-static-libs",
               "--print", "link-args"]
        with (raw / "cargo.log").open("w") as log_file:
            subprocess.run(cmd, cwd=src, env=env, stdout=log_file, stderr=subprocess.STDOUT,
                           check=True)
        log = (raw / "cargo.log").read_text()
        write(raw / "cpu-controls.json", cpu_controls(log, target))
        require(manifest(src) == files, "source changed during Rust build")
        release = work / "target" / target / "release"
        artifacts = {name: inspect(release / name, raw) for name in LIBS}
        write(raw / "members.json", member_sources(release / "libsharpyuv_c.a", log, env))
        for name in LIBS:
            shutil.copyfile(release / name, raw / name)
        for name in ("LICENSE", "NOTICE", "PATENTS", "capi/include/sharpyuv/sharpyuv.h",
                     "capi/include/sharpyuv/sharpyuv_csp.h"):
            shutil.copyfile(src / name, raw / Path(name).name)
        build = dict(build_id=uuid.uuid4().hex, commit=commit, tree=tree, baseline=baseline,
                     files=files, artifacts=artifacts, versions=versions, target=target,
                     command=cmd, env=env, raw=manifest(raw),
                     native=re.search(r"native-static-libs: (.*)", log)[1])
        write(out / "build.json", build)
    for path in [*raw.iterdir(), out / "build.json"]:
        path.chmod(0o444)
    return verify_build(out)


def verify_build(out):
    b = read(out / "build.json")
    raw = out / "raw"
    require(b["raw"] == manifest(raw), "raw Rust build changed")
    require(cpu_controls((raw / "cargo.log").read_text(), b["target"]) ==
            read(raw / "cpu-controls.json"), "CPU controls changed")
    require(set(b["artifacts"]) == set(LIBS), "wrong Rust artifacts")
    for name, art in b["artifacts"].items():
        require(art["sha256"] == sha(raw / name), f"raw mismatch {name}")
        expected = PUBLIC if b["baseline"] else PUBLIC | {"SharpYuvInit"}
        require(art["symbols"] == sorted(expected), f"unexpected exports {name}")
    if not b["baseline"]:
        require(b["artifacts"]["libsharpyuv_c.so"]["soname"] == SONAME, "wrong SONAME")
    return b


def stage(sdk, artifacts, metadata, b):
    lib = sdk / "lib"
    (lib / "pkgconfig").mkdir(parents=True, exist_ok=True)
    for path in ("include/sharpyuv", "include/webp/sharpyuv"):
        include = sdk / path
        include.mkdir(parents=True, exist_ok=True)
        for name in ("sharpyuv.h", "sharpyuv_csp.h"):
            shutil.copyfile(metadata / name, include / name)
    for name in ("LICENSE", "NOTICE", "PATENTS"):
        shutil.copyfile(metadata / name, sdk / name)
    for raw, name in LIBS.items():
        shutil.copyfile(artifacts / raw, lib / name)
        (lib / name).chmod(0o644 if raw.endswith(".a") else 0o755)
    for name, target in LINKS.items():
        (lib / name).unlink(missing_ok=True)
        (lib / name).symlink_to(target)
    (sdk / "COMMIT").write_text(b["commit"] + "\n")
    (sdk / "SOURCE_TREE").write_text(b["tree"] + "\n")
    (lib / "pkgconfig/libsharpyuv.pc").write_text("""prefix=${pcfiledir}/../..
libdir=${prefix}/lib
includedir=${prefix}/include

Name: libsharpyuv
Description: sharpyuv-rs 0.1.0, SharpYUV 0.4.2 C API, ELF ABI 0
Version: 1.6.0
Libs: -L${libdir} -lsharpyuv
Libs.private: """ + b["native"] + """
Cflags: -I${includedir}/webp -I${includedir}
""")
    write_manifest(sdk, b)


def write_manifest(sdk, b):
    path = sdk / "manifest.json"
    path.unlink(missing_ok=True)
    write(path, dict(build_id=b["build_id"], provider="sharpyuv-rs 0.1.0",
                     files=manifest(sdk), links=LINKS))


def pack(sdk, archive):
    subprocess.run(["tar", "--sort=name", "--owner=0", "--group=0", "--numeric-owner",
                    "--mtime=@0", "--mode=u+rwX,go+rX,go-w", "-czf", archive,
                    "-C", sdk.parent, sdk.name], check=True)


def check_sdk(sdk, build_id):
    files = manifest(sdk)
    files.pop("manifest.json")
    inner = read(sdk / "manifest.json")
    require(inner["files"] == files and inner["build_id"] == build_id, "SDK manifest mismatch")
    links = {str(p.relative_to(sdk)): os.readlink(p) for p in sdk.rglob("*") if p.is_symlink()}
    require(inner["links"] == LINKS and links == {"lib/" + n: v for n, v in LINKS.items()},
            "SDK symlink mismatch")
    for link in links:
        require((sdk / link).resolve(strict=True) == sdk / "lib" / LIBS["libsharpyuv_c.so"],
                "SDK symlink escaped")


def check_origin(sdk, b):
    for raw, file in LIBS.items():
        require(sha(sdk / "lib" / file) == b["artifacts"][raw]["sha256"],
                f"external build mismatch {file}")
    for path in ("include/sharpyuv", "include/webp/sharpyuv"):
        for name in ("sharpyuv.h", "sharpyuv_csp.h"):
            require(sha(sdk / path / name) == b["files"]["capi/include/sharpyuv/" + name],
                    f"header mismatch {path}/{name}")


def origin_control(sdk, b, upstream, name):
    # Repack after substitution, so the internal check must succeed before
    # testing the independent raw artifact comparison.
    with tempfile.TemporaryDirectory(dir=sdk.parent) as tmp:
        root = Path(tmp)
        test = root / "sdk"
        shutil.copytree(sdk, test, symlinks=True)
        shutil.copyfile(upstream, test / "lib" / name)
        write_manifest(test, b)
        pack(test, root / "bad.tar.gz")
        (root / "check").mkdir()
        subprocess.run(["tar", "-xzf", root / "bad.tar.gz", "-C", root / "check"], check=True)
        checked = root / "check/sdk"
        check_sdk(checked, b["build_id"])
        try:
            check_origin(checked, b)
        except ValueError as error:
            require(str(error) == f"external build mismatch {name}", str(error))
            return {"manifest": read(checked / "manifest.json"), "rejected": str(error)}
        raise ValueError("upstream substitution accepted")


def package(out, b, upstream_so, upstream_a):
    upstream, controls = {}, {}
    sdk = out / "sdk"
    archive = out / "sdk.tar.gz"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        staged = Path(tmp) / sdk.name
        stage(staged, out / "raw", out / "raw", b)
        pack(staged, archive)
    subprocess.run(["tar", "-xzf", archive, "-C", out], check=True)
    check_sdk(sdk, b["build_id"])
    check_origin(sdk, b)
    for raw, path in (("libsharpyuv_c.so", upstream_so), ("libsharpyuv_c.a", upstream_a)):
        if path:
            name = LIBS[raw]
            upstream[name] = sha(path)
            controls[name] = origin_control(sdk, b, path, name)
    write(out / "package.json", dict(build_id=b["build_id"], build_sha256=sha(out / "build.json"),
          sha256=sha(archive), upstream=upstream, controls=controls, sdk=manifest(sdk)))
    for f in [archive, out / "package.json", *sdk.rglob("*")]:
        if f.is_file() and not f.is_symlink():
            f.chmod(f.stat().st_mode & 0o555)
    verify(out)


def verify(out):
    """Recheck a relocated evidence directory without Git, Cargo or rebuilding."""
    b = verify_build(out)
    if b["baseline"]:
        return b
    saved = read(out / "package.json")
    require(saved["build_id"] == b["build_id"] and saved["build_sha256"] == sha(out / "build.json"),
            "wrong build record")
    require(saved["sha256"] == sha(out / "sdk.tar.gz"), "SDK archive mismatch")
    sdk = out / "sdk"
    check_sdk(sdk, b["build_id"])
    check_origin(sdk, b)
    require(saved["sdk"] == manifest(sdk), "SDK changed since extraction")
    # Match the archived payload itself to the frozen build even if a repacker
    # recomputed the outer digest and left the extracted installation untouched.
    files, links = {}, {}
    with tarfile.open(out / "sdk.tar.gz") as bundle:
        for item in bundle:
            if item.isdir():
                continue
            name = str(Path(item.name).relative_to("sdk"))
            require(name not in files and name not in links, "duplicate SDK member")
            if item.issym():
                links[name] = item.linkname
            else:
                require(item.isfile(), "invalid SDK member")
                files[name] = hashlib.sha256(bundle.extractfile(item).read()).hexdigest()
    require(files == saved["sdk"] and links == {"lib/" + k: v for k, v in LINKS.items()},
            "archived and extracted SDK differ")
    require(LIBS["libsharpyuv_c.so"] in saved["upstream"], "missing shared substitution")
    for name, expected in saved["upstream"].items():
        control = saved["controls"][name]
        files = dict(saved["sdk"])
        files.pop("manifest.json")
        require(files["lib/" + name] != expected, "identical providers")
        files["lib/" + name] = expected
        require(control["manifest"]["files"] == files and
                control["rejected"] == f"external build mismatch {name}", "wrong substitution")
    return saved


def development_sdk(out):
    """Keep the historical SDK command available for incremental developer builds."""
    sdk = out / f"sharpyuv-rs-0.1.0-linux-{platform.machine()}-gnu"
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        metadata = Path(tmp)
        for file in [*ROOT.glob("capi/include/sharpyuv/*.h"), ROOT / "LICENSE",
                     ROOT / "NOTICE", ROOT / "PATENTS"]:
            shutil.copyfile(file, metadata / file.name)
        revision = tree = "unversioned"
        if (ROOT / ".git").exists():
            revision = run("git", "rev-parse", "HEAD")
            tree = run("git", "rev-parse", "HEAD^{tree}")
            if run("git", "status", "--porcelain"):
                tree = "modified"
        stage(sdk, ROOT / "target/release", metadata,
              dict(commit=revision, tree=tree, native="-lpthread -lm -ldl", build_id="development"))
    archive = out / (sdk.name + ".tar.gz")
    pack(sdk, archive)
    print(sha(archive), archive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--baseline", action="store_true")
    mode.add_argument("--upstream-so", type=Path)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--dev", action="store_true")
    parser.add_argument("--upstream-a", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.verify:
        print(verify(out)["build_id"])
    elif args.dev:
        development_sdk(out)
    else:
        b = build(out, args.baseline)
        if not args.baseline:
            package(out, b, args.upstream_so, args.upstream_a)
        print(b["build_id"])


if __name__ == "__main__":
    main()
