#!/usr/bin/env python3
"""Archive naming + manifest for ocioz.

  names.py plan                      stdin: ./host/owner/repo/... .ocio paths
                                     stdout: <archive-name>\t<path>
  names.py manifest <plan> <outdir>  stdout: archive\trepo\tcommit\tconfig_path
                                     (only for archives that actually exist)

Names: [host__]owner__repo[__subdir...][__file], dropping noise:
  github.com host, 'config'/'configs'/'ocio' dirs, a file stem of 'config' or
  equal to the repo name. Blender releases: blender-<ver>[__file].
Collisions (case-insensitive) get a stable 6-char hash of the full path.
"""
import collections, hashlib, os, re, subprocess, sys

NOISE_DIRS = {"config", "configs", "ocio", "release", "datafiles", "colormanagement"}
HOSTS = {"github.com": None, "projects.blender.org": None,
         "codeberg.org": "codeberg", "gitlab.com": "gitlab"}


def clean(seg):
    return re.sub(r"[^A-Za-z0-9._+-]+", "_", seg).strip("._-") or "x"


def split(rel, terse=True):
    """-> (name_parts, repo_label, repo_dir, config_path).
    terse=False keeps the noise dirs / 'config' stem (used to resolve collisions)."""
    p = rel.split("/")
    stem = re.sub(r"\.ocio$", "", p[-1], flags=re.I)
    if p[0].startswith("blender-") and len(p) >= 3 and p[1].endswith("-linux-x64"):
        sub = [d for d in p[2:-1] if d not in NOISE_DIRS and not re.fullmatch(r"\d+\.\d+", d)]
        parts = [p[0]] + sub + ([] if terse and stem.lower() == "config" else [stem])
        return parts, p[0], None, "/".join(p[2:])
    if len(p) >= 4:
        host, owner, repo = p[0], p[1], p[2]
        sub = [d for d in p[3:-1] if not (terse and d.lower() in NOISE_DIRS)]
        bare = re.sub(r"\.ocio$", "", repo, flags=re.I).lower()
        drop_stem = terse and stem.lower() in ("config", repo.lower(), bare)
        who = [owner] if owner.lower() == repo.lower() else [owner, repo]
        h = HOSTS.get(host, host)
        parts = ([h] if h else []) + who + sub + ([] if drop_stem else [stem])
        return parts, f"https://{host}/{owner}/{repo}", "/".join(p[:3]), "/".join(p[3:])
    return p[:-1] + [stem], rel, None, rel


def make_name(rel, terse=True):
    name = "__".join(clean(x) for x in split(rel, terse)[0])
    name = re.sub(r"\.ocioz?$", "", name, flags=re.I)
    if len(name) > 160:
        name = name[:140] + "__" + hashlib.sha1(rel.encode()).hexdigest()[:6]
    return name


def plan(paths):
    rows = [[None, path, path[2:] if path.startswith("./") else path] for path in paths]
    for r in rows:
        r[0] = make_name(r[2])
    # pass 1 collisions (case-insensitive): retry with full detail
    for terse in (False,):
        groups = collections.defaultdict(list)
        for r in rows:
            groups[r[0].lower()].append(r)
        for g in groups.values():
            if len(g) > 1:
                for r in g:
                    r[0] = make_name(r[2], terse=terse)
    # pass 2: anything still colliding gets a stable hash
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r[0].lower()].append(r)
    for g in groups.values():
        if len(g) > 1:
            for r in g:
                r[0] += "__" + hashlib.sha1(r[2].encode()).hexdigest()[:6]
    return rows


def commit(repo_dir, cache={}):
    if repo_dir not in cache:
        try:
            cache[repo_dir] = subprocess.run(
                ["git", "-C", repo_dir, "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            cache[repo_dir] = ""
    return cache[repo_dir]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        paths = [l.rstrip("\n") for l in sys.stdin if l.strip()]
        for name, path, _ in plan(paths):
            print(f"{name}\t{path}")
    elif cmd == "manifest":
        planfile, outdir = sys.argv[2], sys.argv[3]
        for line in open(planfile, encoding="utf-8"):
            name, path = line.rstrip("\n").split("\t", 1)
            if not os.path.isfile(os.path.join(outdir, name + ".ocioz")):
                continue
            rel = path[2:] if path.startswith("./") else path
            _, repo, repo_dir, cfg = split(rel)
            sha = commit(repo_dir) if repo_dir else ""
            print("\t".join([name + ".ocioz", repo, sha, cfg]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
