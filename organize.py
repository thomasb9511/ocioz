#!/usr/bin/env python3
"""organize.py - check, sort and rename downloaded .ocioz archives (stdlib only).

  organize.py check  <dir>  [--quick] [--strict]
  organize.py sort   <src> <dest> [--layout flat|source|owner|repo] [--move]
                                  [--skip-dupes] [--overwrite] [--dry-run]
  organize.py rename <dest> [--drop-redundant] [--strip-prefix S] [--replace OLD NEW]...
                            [--sep X] [--lower] [--add-prefix S] [--add-suffix S] [--dry-run]

check   zip integrity, a .ocio inside, *.sha256 match, manifest coverage, duplicate content.
        (reads every *.ocioz / *.sha256 / *manifest.tsv under <dir>, so unpacked
         per-chunk artifacts work as well as the merged release files)
sort    copies (or --move) archives into dest/<layout> folders using manifest.tsv
        (falls back to parsing the archive name) and writes dest/manifest.tsv.
rename  renames archives in place, keeps dest/manifest.tsv in sync. Order of steps:
        drop-redundant > strip-prefix > replace > sep > lower > add-prefix > add-suffix
        --drop-redundant removes 'owner__repo__' that the folder already says.
Layouts: flat = dest/x.ocioz | source = github/ codeberg/ blender/ | owner = dest/owner/
         repo = dest/owner/repo/   (Blender releases -> blender/releases/)
"""
import argparse, csv, hashlib, os, re, shutil, sys, zipfile
from pathlib import Path
from urllib.parse import urlparse

EXT = ".ocioz"
HOST_DIR = {"github.com": "github", "codeberg.org": "codeberg",
            "projects.blender.org": "blender", "gitlab.com": "gitlab"}
HEADER = ["archive", "repo", "commit", "config_path"]


# ---------- helpers ----------
def archives(root):
    return sorted(p for p in Path(root).rglob("*" + EXT) if p.is_file())


def content_sig(path):
    """hash of (inner name, crc, size): same config => same sig, ignores zip timestamps"""
    with zipfile.ZipFile(path) as z:
        items = sorted((i.filename, i.CRC, i.file_size) for i in z.infolist() if not i.is_dir())
    return hashlib.sha1(repr(items).encode()).hexdigest()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_manifests(root):
    """-> {relpath-or-name: [archive, repo, commit, config_path]}"""
    rows = {}
    for m in sorted(Path(root).rglob("*manifest.tsv")):
        with open(m, encoding="utf-8", newline="") as f:
            for r in csv.reader(f, delimiter="\t"):
                if len(r) >= 4 and r[0] != "archive":
                    rows[r[0]] = r[:4]
    return rows


def write_manifest(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(HEADER)
        for k in sorted(rows):
            w.writerow(rows[k])


def load_sha(root):
    out = {}
    for s in sorted(Path(root).rglob("*.sha256")):
        for line in open(s, encoding="utf-8"):
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
            if m:
                out[Path(m.group(2)).name] = m.group(1).lower()
    return out


def rel(p, root):
    return Path(p).relative_to(root).as_posix()


def lookup(table, root, p):
    return table.get(rel(p, root)) or table.get(p.name)


# ---------- check ----------
def cmd_check(a):
    root = Path(a.dir)
    files = archives(root)
    if not files:
        sys.exit(f"no {EXT} files under {root}")
    shas, man = load_sha(root), load_manifests(root)
    errors = warns = 0
    sigs, total = {}, 0
    sha_seen = sha_missing = 0
    for p in files:
        r, size = rel(p, root), p.stat().st_size
        total += size
        problems = []
        if size == 0:
            problems.append("empty file")
        else:
            try:
                with zipfile.ZipFile(p) as z:
                    names = z.namelist()
                    if not any(n.lower().endswith(".ocio") for n in names):
                        problems.append("no .ocio inside")
                    if not a.quick:
                        bad = z.testzip()
                        if bad:
                            problems.append(f"corrupt member {bad}")
                sigs.setdefault(content_sig(p), []).append(r)
            except zipfile.BadZipFile:
                problems.append("not a valid zip")
        if shas:
            want = shas.get(p.name)
            if want is None:
                sha_missing += 1
            else:
                sha_seen += 1
                if size and sha256(p) != want:
                    problems.append("sha256 mismatch")
        if problems:
            errors += 1
            print(f"✖ {r}: {', '.join(problems)}")
    # manifest coverage
    if man:
        have = {rel(p, root) for p in files} | {p.name for p in files}
        for k in sorted(man):
            if k not in have:
                warns += 1
                print(f"⚠️  in manifest, file missing: {k}")
        for p in files:
            if not lookup(man, root, p):
                warns += 1
                print(f"⚠️  not in manifest: {rel(p, root)}")
    else:
        warns += 1
        print("⚠️  no manifest.tsv found (sorting will guess from names)")
    dupes = [v for v in sigs.values() if len(v) > 1]
    for v in dupes:
        warns += 1
        print("⚠️  identical content: " + "  =  ".join(v))
    print()
    print(f"{len(files)} archives, {total / 1048576:.1f} MiB | "
          f"{errors} bad, {len(dupes)} duplicate groups, "
          f"sha256 checked {sha_seen}" + (f" ({sha_missing} not listed - renamed?)" if sha_missing else ""))
    print("OK" if not errors and not (a.strict and warns) else "PROBLEMS FOUND")
    sys.exit(1 if errors or (a.strict and warns) else 0)


# ---------- sort ----------
def source_info(name, mrow):
    stem = name[: -len(EXT)]
    if mrow and mrow[1].startswith("http"):
        u = urlparse(mrow[1])
        parts = [x for x in u.path.split("/") if x]
        if len(parts) >= 2:
            return HOST_DIR.get(u.netloc, u.netloc), parts[0], parts[1]
    if (mrow and mrow[1].startswith("blender-")) or re.match(r"^blender-\d", stem):
        return "blender", "blender", "releases"
    parts = stem.split("__")
    if parts[0] in ("codeberg", "gitlab") and len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    if len(parts) >= 2:
        return "github", parts[0], parts[1]
    return "github", parts[0], parts[0]


def cmd_sort(a):
    src, dest = Path(a.src), Path(a.dest)
    man = load_manifests(src)
    canon = {}                                  # lower -> first-seen casing (case-insensitive FS safe)
    if dest.exists():
        for d in dest.rglob("*"):
            if d.is_dir():
                canon.setdefault(d.name.lower(), d.name)
    dest_man = load_manifests(dest) if dest.exists() else {}
    seen_sig, n_ok = {}, 0
    for p in archives(src):
        if dest.resolve() in p.resolve().parents:
            continue
        try:
            sig = content_sig(p)
        except zipfile.BadZipFile:
            print(f"✖ skip (not a valid zip): {rel(p, src)}")
            continue
        if a.skip_dupes and sig in seen_sig:
            print(f"= skip duplicate: {p.name}  (same as {seen_sig[sig]})")
            continue
        seen_sig.setdefault(sig, p.name)
        mrow = lookup(man, src, p)
        source, owner, repo = source_info(p.name, mrow)
        dirs = {"flat": [], "source": [source], "owner": [owner], "repo": [owner, repo]}[a.layout]
        dirs = [canon.setdefault(d.lower(), d) for d in dirs]
        target = dest.joinpath(*dirs, p.name)
        t_rel = rel(target, dest)
        if target.exists() and not a.overwrite:
            same = target.stat().st_size == p.stat().st_size
            print(f"= exists{'' if same else ' (DIFFERENT, use --overwrite)'}: {t_rel}")
            continue
        print(f"{'would ' if a.dry_run else ''}{'move' if a.move else 'copy'}  {p.name}  ->  {t_rel}")
        if not a.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.move if a.move else shutil.copy2)(p, target)
            if mrow:
                dest_man[t_rel] = [t_rel] + mrow[1:]
        n_ok += 1
    if not a.dry_run and dest_man:
        write_manifest(dest / "manifest.tsv", dest_man)
    print(f"\n{n_ok} archives {'planned' if a.dry_run else 'sorted'} into {dest}")


# ---------- rename ----------
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def new_stem(stem, parents, a):
    if a.drop_redundant and parents:
        cands = (["__".join(parents[-2:])] if len(parents) >= 2 else []) + [parents[-1]]
        for c in cands:
            if re.fullmatch(r"(?:(?:codeberg|gitlab)__)?" + re.escape(c), stem, re.I):
                stem = "config"
                break
            m = re.match(r"(?:(?:codeberg|gitlab)__)?" + re.escape(c) + "__", stem, re.I)
            if m:
                stem = stem[m.end():]
                break
    if a.strip_prefix and stem.startswith(a.strip_prefix):
        stem = stem[len(a.strip_prefix):]
    for old, new in a.replace or []:
        stem = stem.replace(old, new)
    if a.sep is not None:
        stem = stem.replace("__", a.sep)
    if a.lower:
        stem = stem.lower()
    stem = (a.add_prefix or "") + stem + (a.add_suffix or "")
    stem = BAD.sub("_", stem).strip() or "config"
    return stem


def cmd_rename(a):
    root = Path(a.dest)
    plan = []                                    # (old path, new path)
    for p in archives(root):
        parents = list(p.relative_to(root).parts[:-1])
        new = p.with_name(new_stem(p.name[: -len(EXT)], parents, a) + EXT)
        if new != p:
            plan.append((p, new))
    if not plan:
        print("nothing to rename")
        return
    moving = {p for p, _ in plan}
    taken = {str(q).lower() for q in archives(root) if q not in moving}
    final, skipped = [], 0
    for old, new in plan:
        key = str(new).lower()
        if key in taken:
            skipped += 1
            print(f"✖ skip (name taken): {rel(old, root)} -> {new.name}")
            continue
        taken.add(key)
        final.append((old, new))
        print(f"{'would rename' if a.dry_run else 'rename'}  {rel(old, root)}  ->  {new.name}")
    if not a.dry_run:
        tmp = []
        for i, (old, new) in enumerate(final):   # two-phase: safe for swaps / chains
            t = old.with_name(f".ocioz-tmp-{i}")
            old.rename(t)
            tmp.append((t, new))
        for t, new in tmp:
            t.rename(new)
        mpath = root / "manifest.tsv"
        if mpath.exists():
            rows = load_manifests(root)          # only reads this dest's manifest.tsv
            for old, new in final:
                k = rel(old, root)
                if k in rows:
                    row = rows.pop(k)
                    rows[rel(new, root)] = [rel(new, root)] + row[1:]
            write_manifest(mpath, rows)
    print(f"\n{len(final)} renamed, {skipped} skipped" + (" (dry run)" if a.dry_run else ""))


# ---------- cli ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("dir")
    c.add_argument("--quick", action="store_true", help="skip full CRC test")
    c.add_argument("--strict", action="store_true", help="warnings also fail")
    s = sub.add_parser("sort"); s.add_argument("src"); s.add_argument("dest")
    s.add_argument("--layout", choices=["flat", "source", "owner", "repo"], default="repo")
    s.add_argument("--move", action="store_true"); s.add_argument("--skip-dupes", action="store_true")
    s.add_argument("--overwrite", action="store_true"); s.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("rename"); r.add_argument("dest")
    r.add_argument("--drop-redundant", action="store_true")
    r.add_argument("--strip-prefix"); r.add_argument("--replace", nargs=2, action="append", metavar=("OLD", "NEW"))
    r.add_argument("--sep"); r.add_argument("--lower", action="store_true")
    r.add_argument("--add-prefix"); r.add_argument("--add-suffix"); r.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    {"check": cmd_check, "sort": cmd_sort, "rename": cmd_rename}[a.cmd](a)


if __name__ == "__main__":
    main()
