"""Build the files served under /static: styles, scripts and third-party libraries.

Downloads are pinned to exact versions and checksums, and only happen when something is missing.
Uses the standard library only, so that it runs anywhere Python does.

    python scripts/build_assets.py            build once
    python scripts/build_assets.py --watch    rebuild whenever a template, style or script changes
"""

import argparse
import base64
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import tarfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "app" / "frontend"
TEMPLATES = ROOT / "app" / "templates"
OUTPUT = Path(os.environ.get("STATIC_DIR", ROOT / "var" / "static"))
TOOLS = Path(os.environ.get("TOOLS_DIR", ROOT / "var" / "tools"))

TAILWIND_VERSION = "4.3.5"
TAILWIND_BINARIES = {
    ("Linux", "x86_64"): (
        "tailwindcss-linux-x64",
        "e47695cee3f0d90623a91f3939b08bdee610eb5ad99340adff9d4145b284d6cc",
    ),
    ("Linux", "aarch64"): (
        "tailwindcss-linux-arm64",
        "ffcd0d21dbd7c605dc12743ff0c0b47debc963c86b399674084c1c8f2c96ecad",
    ),
    ("Darwin", "arm64"): (
        "tailwindcss-macos-arm64",
        "f3f4f5d1727e2b693b8f1c9a1492b5dd87008c86ea286bee1589cb458e6235fc",
    ),
    ("Darwin", "x86_64"): (
        "tailwindcss-macos-x64",
        "a63702686a3ed048b3135d84a73be49ea9d47f880c9b20e54b3ef60934ad8cdf",
    ),
    ("Windows", "AMD64"): (
        "tailwindcss-windows-x64.exe",
        "2803583268c53f4713e89943e211081fddb186c0a4a7d07b5c342c6ae853ec95",
    ),
}


LOCK_FILE = "pyodide-lock.json"


@dataclass(frozen=True)
class Library:
    """Files taken from an npm package."""

    name: str
    version: str
    sha512: str
    # Paths, or folders ending in a slash, inside the package. The value is where they are placed.
    files: dict[str, str]


LIBRARIES = (
    Library(
        "htmx.org",
        "2.0.11",
        "Thx/WtpeOQqSrqBCw/A1cwGJGg4UrVa3+sW0GmrM3p4gJgO89ecH4qtbnyzDDWFvBTqjnIMCgELTNt636dtamA==",
        {"dist/htmx.min.js": "htmx.min.js", "LICENSE": "LICENSE"},
    ),
    Library(
        "katex",
        "0.19.3",
        "4iKRB0YN9h4gtFxOWZWS/Xhsn3+H7ltGNOcba6xU+TJVpqPmW3F8ExZtfJHiAZsbXUonadt9JNXRxxf6cvExzA==",
        {
            "dist/katex.min.js": "katex.min.js",
            "dist/katex.min.css": "katex.min.css",
            "dist/fonts/": "fonts/",
            "LICENSE": "LICENSE",
        },
    ),
    # The strict build does not need the browser permission to run text as code.
    Library(
        "plotly.js-strict-dist-min",
        "4.4.0",
        "81sbpS84i0MSyRuVakMjdi55BvivcAhQ/FaFuh4iWffprdLsXnwTy0Za/BQNaghVO7MbljlpIaswNWoU5kSokA==",
        {"plotly-strict.min.js": "plotly.min.js", "LICENSE": "LICENSE"},
    ),
    # Python for the browser. Its lock file lists the checksums of the packages below.
    Library(
        "pyodide",
        "314.0.8",
        "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ==",
        {
            "pyodide.mjs": "pyodide.mjs",
            "pyodide.asm.mjs": "pyodide.asm.mjs",
            "pyodide.asm.wasm": "pyodide.asm.wasm",
            "python_stdlib.zip": "python_stdlib.zip",
            "pyodide-lock.json": LOCK_FILE,
        },
    ),
)

# What lessons can import, besides Python's own modules.
PYTHON_PACKAGES = ("matplotlib", "numpy", "pandas", "plotly", "scipy")
# Pyodide does not include Plotly, so it is added to the lock file.
PLOTLY = {
    "name": "plotly",
    "version": "6.9.0",
    "file_name": "plotly-6.9.0-py3-none-any.whl",
    "sha256": "36bebe2f1bb13884774fe61689c329071446f6ce4a8927fb1f0d6fb24f581236",
    "install_dir": "site",
    "package_type": "package",
    "imports": ["plotly"],
    "depends": ["narwhals", "numpy", "packaging"],
}
PLOTLY_URL = "https://files.pythonhosted.org/packages/24/18/d8544811ab076f876c4892b3714f5b0dad335e1dc33aef826df431b8325d/"


def download(url: str, algorithm: str, digest: bytes) -> bytes:
    print(f"Downloading {url}")
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - fixed https URLs
        content: bytes = response.read()
    if hashlib.new(algorithm, content).digest() != digest:
        raise SystemExit(f"Checksum mismatch: {url}")
    return content


def install_library(library: Library) -> None:
    target = OUTPUT / "vendor" / library.name
    stamp = target / "VERSION"
    if stamp.is_file() and stamp.read_text() == library.version:
        return
    archive = download(
        f"https://registry.npmjs.org/{library.name}/-/{library.name}-{library.version}.tgz",
        "sha512",
        base64.b64decode(library.sha512),
    )
    shutil.rmtree(target, ignore_errors=True)
    found = set()
    with tarfile.open(fileobj=io.BytesIO(archive)) as package:
        for member in package.getmembers():
            path = member.name.removeprefix("package/")
            for source, destination in library.files.items():
                if path != source and not (source.endswith("/") and path.startswith(source)):
                    continue
                file = package.extractfile(member)
                if file is None:
                    continue
                output = target / (destination + path.removeprefix(source))
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(file.read())
                found.add(source)
    if missing := library.files.keys() - found:
        raise SystemExit(f"{library.name} does not contain: {', '.join(sorted(missing))}")
    # Written last, so that an interrupted installation is repeated.
    stamp.write_text(library.version)


def install_python_packages() -> None:
    """Add the packages that lessons use, and everything they depend on."""
    folder = OUTPUT / "vendor" / "pyodide"
    lock = json.loads((folder / LOCK_FILE).read_text(encoding="utf-8"))
    packages = lock["packages"]
    packages["plotly"] = PLOTLY
    version = next(library.version for library in LIBRARIES if library.name == "pyodide")
    needed = list(PYTHON_PACKAGES)
    for name in needed:
        needed += [other for other in packages[name]["depends"] if other not in needed]

    def install(name: str) -> None:
        file = folder / packages[name]["file_name"]
        if file.is_file():
            return
        base = f"https://cdn.jsdelivr.net/pyodide/v{version}/full/"
        url = (PLOTLY_URL if name == "plotly" else base) + file.name
        partial = file.with_suffix(".partial")
        partial.write_bytes(download(url, "sha256", bytes.fromhex(packages[name]["sha256"])))
        partial.replace(file)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(install, needed))
    # Other packages are not here, so Python should not try to load them.
    lock["packages"] = {name: packages[name] for name in sorted(needed)}
    (folder / LOCK_FILE).write_text(json.dumps(lock), encoding="utf-8")


def install_tailwind() -> Path:
    system = (platform.system(), platform.machine())
    if system not in TAILWIND_BINARIES:
        raise SystemExit(f"Tailwind CSS has no pinned binary for {' '.join(system)}")
    name, sha256 = TAILWIND_BINARIES[system]
    binary = TOOLS / f"{TAILWIND_VERSION}-{name}"
    if not binary.is_file():
        content = download(
            f"https://github.com/tailwindlabs/tailwindcss/releases/download/v{TAILWIND_VERSION}/{name}",
            "sha256",
            bytes.fromhex(sha256),
        )
        TOOLS.mkdir(parents=True, exist_ok=True)
        partial = binary.with_suffix(".partial")
        partial.write_bytes(content)
        partial.chmod(0o755)
        partial.replace(binary)
    return binary


def build(tailwind: Path) -> bool:
    for script in FRONTEND.glob("*.js"):
        shutil.copyfile(script, OUTPUT / script.name)
    command = [tailwind, "--input", FRONTEND / "app.css", "--output", OUTPUT / "app.css"]
    result = subprocess.run([*command, "--minify"], cwd=ROOT, check=False)  # noqa: S603
    return result.returncode == 0


def fingerprint() -> dict[Path, int]:
    files = [*FRONTEND.rglob("*"), *TEMPLATES.rglob("*")]
    return {path: path.stat().st_mtime_ns for path in files if path.is_file()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the files served under /static.")
    parser.add_argument("--watch", action="store_true", help="rebuild when sources change")
    watch = parser.parse_args().watch

    OUTPUT.mkdir(parents=True, exist_ok=True)
    for library in LIBRARIES:
        install_library(library)
    install_python_packages()
    tailwind = install_tailwind()
    built = fingerprint()
    if not build(tailwind) and not watch:
        raise SystemExit(1)

    # Polling, because file change events do not cross from Windows drives into containers.
    while watch:
        time.sleep(1)
        current = fingerprint()
        if current != built:
            built = current
            build(tailwind)


if __name__ == "__main__":
    main()
