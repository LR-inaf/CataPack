"""Build/check the bundled offline manual. Run with the project's docs extra."""
import argparse
import hashlib
import inspect
from importlib.metadata import distribution
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/manual"
BUNDLE = ROOT / "src/catapack/_docs"


def fingerprint():
    """Detect stale docs after changes to source, tutorial or manual."""
    paths = [*SOURCE.rglob("*"), * (ROOT / "src/catapack").glob("*.py"),
             ROOT / "examples/manual_workflow.py", ROOT / "examples/manual_workflow.ipynb", Path(__file__)]
    digest = hashlib.sha256()
    for path in sorted(p for p in paths if p.is_file() and "__pycache__" not in p.parts):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def references():
    import catapack
    from catapack.cli import build_parser
    blocks = ["Python API reference\n====================\n",
              "The signatures below come from the installed source. See the tutorials for complete workflows.\n",
              "Inputs retain their original rows; arrays and tables returned in memory still require RAM. "
              "Cancellation callbacks return True to request a stop. Output paths normally must not exist.\n"]
    for name in catapack.__all__:
        obj = getattr(catapack,name)
        directive = "autoclass" if inspect.isclass(obj) else "autofunction"
        directive_block=f".. {directive}:: catapack.{name}\n"
        if inspect.isclass(obj):
            directive_block+="   :members:\n   :undoc-members:\n"
        blocks += [f"{name}\n{'-'*len(name)}\n",directive_block]
    (SOURCE / "api.rst").write_text("\n".join(blocks),encoding="utf-8")
    parser = build_parser()
    commands = next(a for a in parser._actions if isinstance(a,argparse._SubParsersAction))
    blocks = ["# Command-line reference", "Generated from the same parser as `catapack --help`. "
              "Use `python -m catapack` if the launcher is not on PATH. "
              "Paths containing spaces must be quoted in your shell.",
              "```text\n"+parser.format_help()+"```"]
    for name, command in commands.choices.items():
        blocks += [f"## {name}", "```text\n"+command.format_help()+"```"]
    (SOURCE / "cli.md").write_text("\n\n".join(blocks)+"\n",encoding="utf-8")


def third_party_notices():
    """Preserve upstream notices with the redistributed static manual assets."""
    sections=["Third-party notices for bundled documentation assets\n",
              "These notices retain their respective upstream terms; CataPack's GPL does not replace them.\n"]
    for name in ("sphinx","furo","sphinx-basic-ng","Pygments","snowballstemmer"):
        package=distribution(name)
        files=[f for f in package.files if any(p.endswith('.dist-info') for p in f.parts)
               and f.name in ("LICENSE","LICENSE.rst","COPYING","AUTHORS")]
        if not files:raise RuntimeError(f"Upstream license not found: {name}")
        for file in files:
            sections += [f"\n=== {name} {package.version} — {file.name} ===\n",
                         package.locate_file(file).read_text(encoding='utf-8')]
    (SOURCE/'_static/third-party-notices.txt').write_text('\n'.join(sections),encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="Reject a stale bundle without rebuilding")
    args=parser.parse_args()
    import catapack
    if args.check:
        manifest=json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))
        if manifest["version"] != catapack.__version__ or manifest["source_hash"] != fingerprint():
            raise SystemExit("Manual is stale: run python tools/build_manual.py with the docs extra installed.")
        print("Offline manual matches source and version.")
        return
    references()
    third_party_notices()
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manual-",dir=ROOT / ".tmp") as temporary:
        target=Path(temporary)/"html"
        subprocess.run([sys.executable,"-m","sphinx","-W","--keep-going","-b","html",
                        "-d",str(Path(temporary)/"doctrees"),str(SOURCE),str(target)],check=True)
        files=sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file())
        (target/"manifest.json").write_text(json.dumps({"version":catapack.__version__,
            "source_hash":fingerprint(),"api_exports":list(catapack.__all__),"files":files},indent=2)+"\n",encoding="utf-8")
        # Only replace this project's generated bundle, never an arbitrary path.
        if BUNDLE.resolve() != (ROOT / "src/catapack/_docs").absolute():
            raise RuntimeError("Unexpected documentation destination")
        # In-place synchronization avoids deleting cache directories held by a
        # Python interpreter/Windows antivirus. Bytecode is never package data.
        old_files=[p for p in BUNDLE.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc']
        shutil.copytree(target,BUNDLE,dirs_exist_ok=True)
        for old in old_files:
            if not (target/old.relative_to(BUNDLE)).exists():old.unlink()
    print(f"Bundled manual: {BUNDLE}")


if __name__ == "__main__":
    main()
