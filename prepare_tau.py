"""Materialize the public benchmark from a pinned commit, ignoring working files."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
URL = "https://github.com/sierra-research/tau2-bench.git"
REV = "989d3285ae669e49503324bdb9981bf14fccedeb"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="Existing local Git clone with the pinned commit")
    args = parser.parse_args()
    dest = ROOT / "tau2"
    if dest.exists():
        raise SystemExit("tau2 already exists. Refusing to overwrite local files.")
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".prepare-") as temp:
        staging = Path(temp)
        repo = args.repo or staging / "repo"
        if args.repo is None:
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "fetch", "--depth=1", "--no-tags", URL, REV], check=True)
        archive = staging / "benchmark.zip"
        subprocess.run(["git", "-C", str(repo), "archive", "--format=zip", "-0",
                        "-o", str(archive), REV, "src", "pyproject.toml", "README.md",
                        "LICENSE", "data/tau2", ":(exclude)data/tau2/results"], check=True)
        stage = staging / "tau2"
        with zipfile.ZipFile(archive) as files:
            files.extractall(stage)
        stage.rename(dest)
    print("Prepared tau2 at", REV)


if __name__ == "__main__":
    main()
