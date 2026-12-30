#!/usr/bin/env python3
"""Compile a .tex resume to PDF and report the page count.

Usage: python build_pdf.py --install-engine [folder]     get tectonic (checksum-verified) when no engine is installed
       python build_pdf.py resume.tex [--engine tectonic|xelatex|pdflatex|lualatex] [--max-pages 1]

Looks for an engine on PATH and in tools/tectonic (tectonic first, since it is a single binary that
fetches only the packages a document uses). With no engine, or when LaTeX fails,
scripts/backup_pdf.py draws the same design from the same .tex file. Exits 3 if
neither works, 4 if the PDF exceeds --max-pages.
"""
import argparse, hashlib, io, os, platform, re, shutil, subprocess, sys, tarfile, urllib.request, zipfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
HOMES = [SKILL.parent / "tools/tectonic", SKILL / "tools/tectonic"]        # inside JobHunt, or this skill on its own
RELEASE = "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-"
BUILDS = {("Windows", "x86_64"): ("x86_64-pc-windows-msvc.zip", "f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f"),
          ("Darwin", "arm64"): ("aarch64-apple-darwin.tar.gz", "a3f1cac7c5678f01661a92212f58480ae3b0634115d880dbc59e2953ded45667"),
          ("Darwin", "x86_64"): ("x86_64-apple-darwin.tar.gz", "7c90ef5b6ddb1eb1937e4337add5237b79338e4b9676459fa91187d24d6cdf80"),
          ("Linux", "x86_64"): ("x86_64-unknown-linux-musl.tar.gz", "8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7"),
          ("Linux", "arm64"): ("aarch64-unknown-linux-musl.tar.gz", "b10954a95404f3ab2328d2fa59a5ebab8e657f893fab096f98be8db7c0c979b8")}


def install_engine(folder=None):
    """Download the official tectonic build, check it against the published checksum, and unpack only the program."""
    folder = Path(folder) if folder else HOMES[0] if (SKILL.parent / "AGENTS.md").is_file() else HOMES[1]
    cpu = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    if platform.system() == "Windows":
        cpu = "x86_64"                                       # also runs on ARM Windows
    if (platform.system(), cpu) not in BUILDS:
        sys.exit("No ready-made tectonic for this computer. Install it from https://tectonic-typesetting.github.io")
    name, want = BUILDS[platform.system(), cpu]
    print("Downloading the resume compiler (tectonic 0.17.0, about 22 MB)...", flush=True)
    try:
        raw = urllib.request.urlopen(RELEASE + name, timeout=120).read()
    except OSError as e:
        sys.exit(f"Could not download it ({type(e).__name__}). Check the connection, or allow network access if a sandbox blocks it.")
    if hashlib.sha256(raw).hexdigest() != want:
        sys.exit("The download doesn't match the official checksum, so it was not installed.")
    exe = "tectonic.exe" if name.endswith(".zip") else "tectonic"
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            data = z.read(next(n for n in z.namelist() if n.split("/")[-1] == exe))
    else:
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            data = t.extractfile(next(m for m in t.getmembers() if m.name.split("/")[-1] == exe)).read()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / exe).write_bytes(data)
    (folder / exe).chmod(0o755)
    print(f"Installed {folder / exe}")


ENGINES = ["tectonic", "xelatex", "pdflatex", "lualatex"]


def find_engine(preferred=None, extra_dirs=()):
    names = [preferred] if preferred else ENGINES
    for name in names:
        path = shutil.which(name)
        if path:
            return name, path
        for d in extra_dirs:
            for cand in (Path(d) / name, Path(d) / f"{name}.exe"):
                if cand.exists():
                    return name, str(cand)
    return None, None


def page_count(pdf: Path) -> int:
    try:
        from pypdf import PdfReader  # type: ignore
        return len(PdfReader(str(pdf)).pages)
    except Exception:
        data = pdf.read_bytes()
        m = re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", data)
        if m:
            return max(int(x) for x in m)
        return len(re.findall(rb"/Type\s*/Page\b(?!s)", data))


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def backup(tex, why):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import backup_pdf
    try:
        pdf = backup_pdf.draw(tex)
    except backup_pdf.CannotDraw as e:
        print(f"NO PDF YET ({why}). The built-in maker says: {e}\nChange that in the .tex file and run this again, or run: "
              f'python "{Path(__file__).resolve()}" --install-engine')
        sys.exit(3)
    print(f"Note: {why}, so the built-in maker drew the same design.")
    return pdf


def finish(tex, pdf, name, limit, warnings=()):
    n = page_count(pdf)
    print(f"BUILT WITH THE TEMPLATE\nengine: {name}\npdf: {pdf}\npages: {n}")
    if warnings:
        print(f"overfull boxes: {len(warnings)} (text may run into the margin)")
    if n > limit:
        print(f"OVER LIMIT: {n} pages > {limit}. Cut content; don't shrink the font below 10pt.")
        sys.exit(4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tex", nargs="?")
    ap.add_argument("--install-engine", nargs="?", const="", metavar="FOLDER")
    ap.add_argument("--engine")
    ap.add_argument("--no-backup", action="store_true", help="LaTeX only")
    ap.add_argument("--max-pages", type=int, default=1)
    ap.add_argument("--search-dir", action="append", default=[],
                    help="extra folder to look for an engine binary (e.g. where tectonic.exe was downloaded)")
    a = ap.parse_args()

    if a.install_engine is not None:
        return install_engine(a.install_engine)
    if not a.tex:
        ap.error("give a .tex file")
    tex = Path(a.tex).resolve()
    if not tex.exists():
        sys.exit(f"not found: {tex}")
    name, path = find_engine(a.engine, a.search_dir + [str(tex.parent), *map(str, HOMES)])
    if not path:
        if a.no_backup:
            sys.exit("No LaTeX engine found.")
        return finish(tex, backup(tex, "no LaTeX engine is installed"), "built-in", a.max_pages)

    if name == "tectonic":
        cmd = [path, "-X", "compile", str(tex)]
        offline = subprocess.run([*cmd[:3], "--only-cached", str(tex)], cwd=tex.parent, capture_output=True)      # works without network after the first build
        if offline.returncode == 0:
            cmd.insert(3, "--only-cached")
    else:
        cmd = [path, "-interaction=nonstopmode", "-halt-on-error", str(tex)]
    r = subprocess.run(cmd, cwd=tex.parent, capture_output=True, text=True)
    pdf = tex.with_suffix(".pdf")
    if r.returncode != 0 or not pdf.exists():
        tail = "\n".join((r.stdout + r.stderr).splitlines()[-25:])
        print(f"Compilation failed with {name}:\n{tail}")
        if a.no_backup:
            sys.exit(3)
        return finish(tex, backup(tex, "LaTeX failed, see above"), "built-in", a.max_pages)

    warnings = [l for l in (r.stdout + r.stderr).splitlines() if "Overfull" in l]
    finish(tex, pdf, name, a.max_pages, warnings)


if __name__ == "__main__":
    main()
