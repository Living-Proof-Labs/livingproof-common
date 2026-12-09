"""Build standard Python artifacts plus a pure Python Debian library."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


def checksums(files):
    return "".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
        for path in sorted(files)
    )


def checksum_manifest(out, files):
    manifest = out / "SHA256SUMS"
    staged = manifest.with_name(".SHA256SUMS.tmp")
    staged.write_text(checksums(files))
    staged.replace(manifest)


def build_debian(out, wheel, version):
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary)
        packages = stage / "usr/lib/python3/dist-packages"
        with zipfile.ZipFile(wheel) as archive:
            for entry in archive.infolist():
                path = Path(entry.filename)
                if (path.is_absolute() or ".." in path.parts or not path.parts
                        or path.parts[0] not in {"livingproof_common",
                                                 f"livingproof_common-{version}.dist-info"}):
                    raise ValueError("Unexpected wheel path")
                data = archive.read(entry)
                if data.startswith(b"\x7fELF") or path.suffix in {".so", ".dll", ".dylib", ".pyc"}:
                    raise ValueError("Architecture: all cannot include native code")
                if not entry.is_dir():
                    target = packages / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
        control = stage / "DEBIAN"
        control.mkdir()
        (control / "control").write_text(f"""Package: python3-livingproof-common
Version: {version}
Section: python
Priority: optional
Architecture: all
Depends: python3 (>= 3.11)
Maintainer: Living Proof Labs <rivet@rollerbot.ai>
Description: Shared version and build provenance library for Living Proof Labs
""")
        copyright = stage / "usr/share/doc/python3-livingproof-common/copyright"
        copyright.parent.mkdir(parents=True)
        shutil.copyfile("LICENSE", copyright)
        stage.chmod(0o755)
        for path in stage.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(stage),
                        str(out / f"python3-livingproof-common_{version}_all.deb")], check=True)


def seal_release(out, wheel, source, debian):
    """Select only successfully retrieved, digest-verified release bytes."""
    manifest = out / "SHA256SUMS"
    expected_python = checksums([wheel, source])
    if manifest.read_text() != expected_python:
        raise ValueError("Mandatory Python release files do not match their tested checksums")
    if debian.exists() or debian.is_symlink():
        raise ValueError("Unexpected Debian file in the mandatory Python artifact")
    expected_debian = os.environ.get("DEBIAN_SHA256", "")
    candidate = Path("artifacts/release-debian") / debian.name
    selected = ""
    if (
        re.fullmatch(r"[0-9a-f]{64}", expected_debian)
        and candidate.is_file()
        and not candidate.is_symlink()
        and hashlib.sha256(candidate.read_bytes()).hexdigest() == expected_debian
    ):
        shutil.copyfile(candidate, debian)
        checksum_manifest(out, [wheel, source, debian])
        selected = debian.as_posix()
    else:
        warning = "No verified Debian candidate was available; publishing only the Python artifacts."
        print(f"::warning::{warning}")
        if report := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(report).open("a") as stream:
                stream.write(f"{warning}\n")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"debian={selected}\n")


def main():
    (mode,) = sys.argv[1:]
    version = os.environ.get("VERSION", "0.0.0")
    stable = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    pattern = stable + r"(?:\.dev[0-9]+)?" if mode in {"debian", "include-debian"} else stable
    if not re.fullmatch(pattern, version):
        raise SystemExit(f"Unexpected VERSION for {mode}: {version}")
    out = Path("dist")
    wheel = out / f"livingproof_common-{version}-py3-none-any.whl"
    source = out / f"livingproof_common-{version}.tar.gz"
    debian = out / f"python3-livingproof-common_{version}_all.deb"
    if mode == "python":
        out.mkdir(exist_ok=True)
        for previous in (wheel, source, debian, out / "SHA256SUMS"):
            previous.unlink(missing_ok=True)
        subprocess.run(["uv", "build", "--out-dir", str(out)], check=True,
                       env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": version})
        checksum_manifest(out, [wheel, source])
    elif mode == "debian":
        checksum_manifest(out, [wheel, source])
        debian.unlink(missing_ok=True)
        build_debian(out, wheel, version)
    elif mode == "include-debian":
        checksum_manifest(out, [wheel, source, debian])
    elif mode == "release-assets":
        seal_release(out, wheel, source, debian)
    else:
        raise SystemExit("Usage: package.py {python|debian|include-debian|release-assets}")


if __name__ == "__main__":
    main()
