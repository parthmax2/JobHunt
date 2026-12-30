#!/usr/bin/env python3
"""Mechanical checks on a resume. Judgement calls stay with the model; this finds the countable problems.

Usage:
  python check_resume.py resume.tex|resume.md|resume.pdf [--keywords keywords.txt] [--forbid "Acme,ProjectX"] [--master master.tex] [--json]

Reports:
  - keyword coverage against a target list (one keyword per line; "a|b" means either form counts)
  - bullets with no number, overlong bullets, first-person pronouns
  - weak / filler phrases and buzzwords
  - absolute or superlative claims that are hard to defend
  - forbidden terms (names the person asked to keep off)
  - dense bullets (tool lists), one verb opening many bullets
  - with --master: NOT TAILORED when most bullets are the master's own sentences
"""
import argparse, json, re, sys
from pathlib import Path

WEAK = ["responsible for", "worked on", "helped with", "involved in", "assisted with", "utilized", "leveraged",
        "various", "etc.", "hard-working", "passionate", "results-driven", "team player", "go-getter",
        "synergy", "detail-oriented", "self-starter", "dynamic", "cutting-edge", "state-of-the-art",
        "seamless", "robust solution", "spearheaded", "rockstar", "ninja", "guru"]
ABSOLUTE = [r"\bzero\b", r"\b100\s*%", r"\bguarantee", r"\bnever\b", r"\balways\b", r"\bbest[- ]in[- ]class\b",
            r"\bindustry[- ]leading\b", r"\bworld[- ]class\b", r"\bflawless", r"\bperfect\b", r"\bno downtime\b"]
FIRST_PERSON = re.compile(r"\b(I|me|my|mine|we|our)\b")
NUMBER = re.compile(r"\d")


def latex_to_text(t: str) -> str:
    t = re.sub(r"(?m)(?<!\\)%.*$", "", t)
    t = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", t)
    t = re.sub(r"\\(textbf|textit|emph|underline|small|large|Large|LARGE|normalsize)\{([^}]*)\}", r"\2", t)
    t = t.replace("\\item", "\n- ").replace("\\\\", "\n").replace("\\%", "%").replace("\\&", "&")
    t = t.replace("---", " — ").replace("--", "–").replace("\\textbar{}", "|")
    t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", t)
    t = re.sub(r"[{}]", "", t)
    return t


def load(path: Path):
    suf = path.suffix.lower()
    if suf == ".pdf":
        from pypdf import PdfReader  # type: ignore
        text = "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
        bullets = [l.strip("•-* ").strip() for l in re.split(r"\n(?=\s*[•\-*])", text) if l.strip().startswith(("•", "-", "*"))]
        return text, bullets
    raw = path.read_text(encoding="utf-8", errors="ignore")
    if suf == ".tex":
        body = raw[raw.find("\\begin{document}"):] if "\\begin{document}" in raw else raw
        bullets = [latex_to_text(b).strip() for b in re.findall(r"\\item\s+(.*?)(?=\\item|\\end\{itemize\})", body, re.S)]
        return latex_to_text(body), bullets
    bullets = [l.strip()[1:].strip() for l in raw.splitlines() if l.strip().startswith(("-", "*", "•"))]
    return raw, bullets


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def plain(b):
    return " ".join(re.findall(r"[a-z0-9]+", re.sub(r"\\\w+", " ", b).lower()))


def dense(b):
    """A line that lists instead of telling: long, many commas, or a bracket holding three or more items."""
    return len(b.split()) > 34 or b.count(",") >= 5 or any(x.count(",") + x.count(" and ") >= 2 for x in re.findall(r"\(([^)]*)\)", b))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("resume")
    ap.add_argument("--keywords")
    ap.add_argument("--forbid", default="")
    ap.add_argument("--master", help="the resume this one was tailored from")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    text, bullets = load(Path(a.resume))
    low = " ".join(text.lower().split())
    out = {"bullets": len(bullets)}

    if a.keywords:
        kws = [k.strip() for k in Path(a.keywords).read_text(encoding="utf-8").splitlines() if k.strip() and not k.startswith("#")]
        found, missing = [], []
        for k in kws:
            forms = [f.strip().lower() for f in k.split("|")]
            (found if any(re.search(r"(?<![a-z0-9])" + re.escape(f) + r"(?![a-z0-9])", low) for f in forms) else missing).append(k)
        out["keyword_coverage"] = round(100 * len(found) / max(1, len(kws)))
        out["keywords_missing"] = missing

    out["bullets_without_number"] = [b[:90] for b in bullets if not NUMBER.search(b)]
    out["dense_bullets"] = [b[:90] for b in bullets if dense(b)]
    first = [b.split()[0].lower() for b in bullets if b.split()]
    out["repeated_openings"] = [f"{w} x{first.count(w)}" for w in dict.fromkeys(first) if first.count(w) > 2]
    if a.master:
        old = {plain(b) for b in load(Path(a.master))[1]}
        out["same_as_master_pct"] = round(100 * sum(plain(b) in old for b in bullets) / max(1, len(bullets)))
        out["not_tailored"] = out["same_as_master_pct"] > 50
    out["weak_phrases"] = sorted({w for w in WEAK if w in low})
    out["absolute_claims"] = sorted({m.group(0) for p in ABSOLUTE for m in re.finditer(p, low)})
    out["first_person"] = sorted({m.group(0) for b in bullets for m in FIRST_PERSON.finditer(b)})
    forb = [f.strip() for f in a.forbid.split(",") if f.strip()]
    out["forbidden_found"] = [f for f in forb if f.lower() in low]
    share = 100 * (len(bullets) - len(out["bullets_without_number"])) / max(1, len(bullets))
    out["bullets_with_numbers_pct"] = round(share)

    fail = 1 if out["forbidden_found"] or out.get("not_tailored") else 0
    if a.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        sys.exit(fail)
    print(f"bullets: {out['bullets']}  |  with numbers: {out['bullets_with_numbers_pct']}%")
    if a.master:
        print(f"same sentences as the master: {out['same_as_master_pct']}%" + ("  NOT TAILORED: rewrite the bullets for this job" if out["not_tailored"] else ""))
    if "keyword_coverage" in out:
        print(f"keyword coverage: {out['keyword_coverage']}%")
        if out["keywords_missing"]:
            print("  missing (add only if true):", ", ".join(out["keywords_missing"]))
    for key, label in [("forbidden_found", "FORBIDDEN TERMS PRESENT"), ("absolute_claims", "absolute claims"),
                       ("weak_phrases", "weak/filler phrases"), ("first_person", "first-person words"),
                       ("dense_bullets", "dense bullets (split, or move tools to Skills)"), ("repeated_openings", "same opening word"), ("bullets_without_number", "bullets without a number")]:
        if out[key]:
            print(f"{label}:")
            for x in out[key]:
                print(f"  - {x}")
    sys.exit(fail)


if __name__ == "__main__":
    main()
