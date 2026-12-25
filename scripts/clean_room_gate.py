#!/usr/bin/env python3
"""Hash-based clean-room publication gate (stdlib only).

Scans a repository for private markers without containing any marker in
plaintext: markers are stored only as salted SHA-256 digests of normalized
token n-grams (scripts/clean_room_markers.json). Findings are reported by
opaque marker id, never by the matched text.

Surfaces scanned:
  * working tree: every file (text decoded as UTF-8, PDFs via pdftotext,
    path names), plus a pass that joins adjacent string literals split with
    "+" so trivially split markers are still caught;
  * git history of the checked-out branch (or --all-refs): every blob ever
    stored, every historical path name, every commit message and identity;
  * structural: model-weight / large binary files in the tree or in history,
    unless allowlisted in the marker file.

Exit codes: 0 clean, 1 findings, 2 usage/environment error (fail closed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

SCHEMA = "clean-room-markers/v1"
DEFAULT_MARKERS = Path(__file__).resolve().parent / "clean_room_markers.json"
WEIGHT_SUFFIXES = (
    ".pt",
    ".pth",
    ".onnx",
    ".safetensors",
    ".ckpt",
    ".engine",
    ".tflite",
    ".pb",
    ".h5",
    ".hdf5",
    ".weights",
    ".gguf",
    ".bin",
)
IMAGE_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".tif",
    ".tiff",
    ".ico",
)
MAX_TEXT_BYTES = 64 * 1024 * 1024

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)*%?|[^\W\d_]+", re.UNICODE)
_CONCAT_RE = re.compile(r"""(['"])\s*\+?\s*(['"])""")
_PDF_IMAGE_RE = re.compile(rb"/Subtype\s*/Image\b")


class GateError(Exception):
    pass


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize(text))


def digest(salt: str, gram: str) -> str:
    return hashlib.sha256((salt + "\x00" + gram).encode("utf-8")).hexdigest()


def join_split_literals(text: str) -> str:
    """Turn  "abc" + "def"  into  "abcdef"  (also handles implicit adjacency)."""
    prev = None
    while prev != text:
        prev = text
        text = _CONCAT_RE.sub("", text)
    return text


class Markers:
    def __init__(self, doc: dict):
        if doc.get("schema") != SCHEMA:
            raise GateError("unsupported marker file schema")
        self.salt = str(doc["salt"])
        self.max_n = int(doc.get("max_ngram", 6))
        self.grams: dict[str, str] = {}
        self.compact: dict[str, str] = {}
        for m in doc.get("markers", []):
            mid = str(m["id"])
            for h in m.get("sha256", []):
                self.grams[h] = mid
            for h in m.get("compact_sha256", []):
                self.compact[h] = mid
        if not self.grams and not self.compact:
            raise GateError("marker file contains no hashes")
        st = doc.get("structural", {})
        self.weight_suffixes = tuple(s.lower() for s in st.get("weight_suffixes", WEIGHT_SUFFIXES))
        self.max_binary_bytes = int(st.get("max_binary_bytes", 5 * 1024 * 1024))
        self.allow_paths = set(st.get("allow_paths", []))
        self.history_baseline = set(doc.get("history_baseline", []))
        self.baseline_commit_markers = set(doc.get("baseline_commit_markers", []))
        # Narrow working-tree acknowledgements: salted hash of "worktree:<path>:<marker>".
        # Only that marker in that exact path is acknowledged; the same marker in any
        # other file, or a different marker in that file, still fails.
        self.worktree_baseline = set(doc.get("worktree_baseline", []))

    @classmethod
    def load(cls, path: Path) -> Markers:
        try:
            return cls(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError) as exc:
            raise GateError(f"cannot load marker file: {exc}") from exc


def scan_text(text: str, mk: Markers) -> list[tuple[str, int]]:
    """Return (marker_id, token_index) hits for one text."""
    hits: list[tuple[str, int]] = []
    variants = [text]
    joined = join_split_literals(text)
    if joined != text:
        variants.append(joined)
    for variant in variants:
        toks = tokenize(variant)
        n_tok = len(toks)
        for i in range(n_tok):
            for n in range(1, mk.max_n + 1):
                if i + n > n_tok:
                    break
                gram = " ".join(toks[i : i + n])
                mid = mk.grams.get(digest(mk.salt, gram))
                if mid:
                    hits.append((mid, i))
                if mk.compact and n >= 1:
                    comp = "".join(toks[i : i + n]).replace(".", "")
                    mid = mk.compact.get(digest(mk.salt, comp))
                    if mid:
                        hits.append((mid, i))
    # de-duplicate
    return sorted(set(hits))


def is_pdf(path_name: str, data: bytes) -> bool:
    return path_name.lower().endswith(".pdf") or data[:5] == b"%PDF-"


def pdf_to_text(data: bytes) -> tuple[str, int]:
    exe = shutil.which("pdftotext")
    if not exe:
        raise GateError("pdftotext (poppler-utils) is required to scan PDFs")
    proc = subprocess.run(  # noqa: S603 - fixed executable resolved by shutil.which
        [exe, "-layout", "-", "-"], input=data, capture_output=True
    )
    if proc.returncode != 0:
        raise GateError("pdftotext failed on a PDF (fail closed)")
    images = len(_PDF_IMAGE_RE.findall(data))
    return proc.stdout.decode("utf-8", errors="replace"), images


def looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def baseline_key(salt: str, key: str) -> str:
    return hashlib.sha256((salt + "\x01baseline\x00" + key).encode("utf-8")).hexdigest()


def structural(path_name: str, size: int, mk: Markers) -> str | None:
    if path_name in mk.allow_paths:
        return None
    low = path_name.lower()
    if low.endswith(mk.weight_suffixes):
        return "model-weight-file"
    if size > mk.max_binary_bytes and not low.endswith(IMAGE_SUFFIXES + (".pdf",)):
        return "large-file"
    return None


def git_exe() -> str:
    exe = shutil.which("git")
    if not exe:
        raise GateError("git is required to scan history")
    return exe


def git(repo: Path, *args: str, binary: bool = False):
    proc = subprocess.run(  # noqa: S603 - fixed git executable, argument list only
        [git_exe(), "-C", str(repo), *args], capture_output=True
    )
    if proc.returncode != 0:
        raise GateError(
            "git " + " ".join(args[:2]) + " failed: " + proc.stderr.decode(errors="replace").strip()
        )
    return proc.stdout if binary else proc.stdout.decode("utf-8", errors="replace")


class Report:
    def __init__(self) -> None:
        self.findings: list[dict] = []
        self.stats: dict = {}
        self.manual_review: list[str] = []

    def add(
        self,
        surface: str,
        location: str,
        marker: str,
        kind: str = "marker",
        baselined: bool = False,
    ) -> None:
        self.findings.append(
            {
                "surface": surface,
                "location": location,
                "marker": marker,
                "kind": kind,
                "baselined": baselined,
            }
        )


def scan_blob(
    report: Report,
    mk: Markers,
    surface: str,
    location: str,
    name: str,
    data: bytes,
    baseline_oid: str | None = None,
) -> None:
    reason = structural(name, len(data), mk)
    if reason:
        based = (
            baseline_oid is not None
            and baseline_key(mk.salt, f"blob:{baseline_oid}:structural:{reason}")
            in mk.history_baseline
        )
        report.add(surface, location, reason, kind="structural", baselined=based)
    hits: list[tuple[str, int]] = []
    for mid, _ in scan_text(name, mk):
        hits.append((mid, -1))
    if is_pdf(name, data):
        text, images = pdf_to_text(data)
        hits += scan_text(text, mk)
        if images:
            report.manual_review.append(
                f"{surface}:{location} (PDF embeds {images} image(s); pixel review is manual)"
            )
    elif name.lower().endswith(IMAGE_SUFFIXES):
        report.manual_review.append(f"{surface}:{location} (image pixels; manual review)")
    elif not looks_binary(data) and len(data) <= MAX_TEXT_BYTES:
        hits += scan_text(data.decode("utf-8", errors="replace"), mk)
    for mid in sorted({m for m, _ in hits}):
        if baseline_oid is not None:
            # A historical version of a path whose current marker is acknowledged
            # by the narrow worktree baseline stays acknowledged for that same
            # path + marker only.
            based = (
                baseline_key(mk.salt, f"blob:{baseline_oid}:{mid}") in mk.history_baseline
                or baseline_key(mk.salt, f"worktree:{name}:{mid}") in mk.worktree_baseline
            )
        else:
            based = (
                surface == "worktree"
                and baseline_key(mk.salt, f"worktree:{name}:{mid}") in mk.worktree_baseline
            )
        report.add(surface, location, mid, baselined=based)


def scan_worktree(report: Report, mk: Markers, repo: Path) -> None:
    count = 0
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fn in files:
            p = Path(root) / fn
            rel = p.relative_to(repo).as_posix()
            if p.is_symlink():
                for mid, _ in scan_text(os.readlink(p), mk):
                    report.add("worktree", rel, mid)
                continue
            data = p.read_bytes()
            count += 1
            scan_blob(report, mk, "worktree", rel, rel, data)
    report.stats["worktree_files"] = count


def history_objects(repo: Path, all_refs: bool) -> tuple[list[tuple[str, str]], list[str]]:
    rev_args = ["--all"] if all_refs else ["HEAD"]
    out = git(repo, "rev-list", "--objects", *rev_args)
    objs: list[tuple[str, str]] = []
    commits: list[str] = []
    lines = out.splitlines()
    oids = [ln.split(" ", 1)[0] for ln in lines if ln.strip()]
    proc = subprocess.run(  # noqa: S603 - fixed git executable, argument list only
        [
            git_exe(),
            "-C",
            str(repo),
            "cat-file",
            "--batch-check=%(objectname) %(objecttype)",
        ],
        input="\n".join(oids).encode(),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise GateError("git cat-file failed")
    types = dict(ln.split(" ", 1) for ln in proc.stdout.decode().splitlines() if " " in ln)
    for ln in lines:
        if not ln.strip():
            continue
        oid, _, name = ln.partition(" ")
        t = types.get(oid)
        if t == "blob":
            objs.append((oid, name))
        elif t == "commit":
            commits.append(oid)
    return objs, commits


def scan_history(report: Report, mk: Markers, repo: Path, all_refs: bool) -> None:
    objs, commits = history_objects(repo, all_refs)
    head_paths = set(git(repo, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    seen_paths: set[str] = set()
    cache: dict[tuple[str, str], None] = {}
    for oid, name in objs:
        if name and name not in seen_paths:
            seen_paths.add(name)
            # A historical path still present at HEAD is covered by the worktree scan.
            # A path deleted from HEAD is acknowledged only via the hashed baseline key
            # "path:<name>:<marker>", so the public file never spells the path.
            if name not in head_paths:
                for mid, _ in sorted(set(scan_text(name, mk))):
                    based = baseline_key(mk.salt, f"path:{name}:{mid}") in mk.history_baseline
                    report.add("history-path", name, mid, baselined=based)
        key = (oid, name)
        if key in cache:
            continue
        cache[key] = None
        data = git(repo, "cat-file", "blob", oid, binary=True)
        scan_blob(
            report,
            mk,
            "history-blob",
            f"{name}@{oid[:10]}",
            name,
            data,
            baseline_oid=oid,
        )
    for cid in commits:
        msg = git(repo, "log", "-1", "--format=%B", cid)
        ident = git(repo, "log", "-1", "--format=%an%n%ae%n%cn%n%ce", cid)
        for mid, _ in sorted(set(scan_text(msg, mk))):
            based = baseline_key(mk.salt, f"commit:{cid}:{mid}") in mk.history_baseline
            report.add("history-commit", cid[:10], mid, baselined=based)
        for mid, _ in sorted(set(scan_text(ident, mk))):
            # Identity markers (a personal name used as git author) can be acknowledged
            # per marker id, because future local commits reuse the same identity.
            based = (
                mid in mk.baseline_commit_markers
                or baseline_key(mk.salt, f"commit:{cid}:{mid}") in mk.history_baseline
            )
            report.add("history-identity", cid[:10], mid, baselined=based)
    report.stats["history_blobs"] = len(cache)
    report.stats["history_paths"] = len(seen_paths)
    report.stats["history_commits"] = len(commits)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Hash-based clean-room publication gate.")
    ap.add_argument("--repo", default=".", type=Path)
    ap.add_argument("--markers", default=DEFAULT_MARKERS, type=Path)
    ap.add_argument("--history", action="store_true", help="also scan git history of HEAD")
    ap.add_argument(
        "--all-refs",
        action="store_true",
        help="scan git history of every ref (implies --history)",
    )
    ap.add_argument("--no-worktree", action="store_true")
    ap.add_argument("--json", type=Path, help="write the full report as JSON")
    ap.add_argument(
        "--strict-baseline",
        action="store_true",
        help="treat baselined history findings as failures too",
    )
    args = ap.parse_args(argv)
    try:
        mk = Markers.load(args.markers)
        repo = args.repo.resolve()
        report = Report()
        if not args.no_worktree:
            scan_worktree(report, mk, repo)
        if args.history or args.all_refs:
            scan_history(report, mk, repo, all_refs=args.all_refs)
    except GateError as exc:
        print(f"clean-room gate: ERROR: {exc}", file=sys.stderr)
        return 2

    blocking = [f for f in report.findings if args.strict_baseline or not f["baselined"]]
    baselined = [f for f in report.findings if f not in blocking]
    for f in blocking:
        print(f"FAIL {f['surface']} {f['location']} [{f['kind']} {f['marker']}]")
    for f in baselined:
        print(f"BASELINED {f['surface']} {f['location']} [{f['kind']} {f['marker']}]")
    status = "FAIL" if blocking else "PASS"
    print(
        f"clean-room gate: {status} ({len(blocking)} blocking, "
        f"{len(baselined)} baselined finding(s)); "
        + ", ".join(f"{k}={v}" for k, v in sorted(report.stats.items()))
    )
    if report.manual_review:
        print(
            f"manual review still required for {len(set(report.manual_review))} "
            "image/PDF-image item(s)"
        )
    if args.json:
        args.json.write_text(
            json.dumps(
                {
                    "status": status,
                    "stats": report.stats,
                    "findings": report.findings,
                    "manual_review": sorted(set(report.manual_review)),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
