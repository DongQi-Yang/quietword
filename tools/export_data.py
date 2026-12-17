#!/usr/bin/env python3
"""Export the Bible text and the app's chapter-audio list into data/<translation>.json.gz.

The source of truth is the catalog the app reads from its content host (catalog.v1.json). For every translation
it names a text database and, per voice, one small JSON per book listing the chapter audio files. We take the
default (free) voice, as the app does on first launch.

Files are taken from the bible-app pipeline output when present there with the same sha256 (read-only), and
downloaded from the content host otherwise. Nothing in bible-app is written.

    python3 tools/export_data.py                 # uses ~/Projects/bible-app/pipeline/work/catalog as local cache
    python3 tools/export_data.py --bible-app PATH --content-base URL

Standard library only.
"""
import argparse
import gzip
import hashlib
import json
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONTENT_BASE = "https://pub-973bd42ba0a044c5ab36ea9ec83e6e96.r2.dev/"   # bible-app ios/project.yml CONTENT_BASE_URL
DEFAULT_BIBLE_APP = Path.home() / "Projects" / "bible-app"
TIMEOUT_S = 60


class ExportError(RuntimeError):
    pass


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "quietword-site-export"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        if r.status != 200:
            raise ExportError(f"{url}: HTTP {r.status}")
        return r.read()


def get_file(rel: str, sha256: str, base: str, local_root: Path) -> bytes:
    """Local pipeline copy if its hash matches, else the content host. The hash is always checked."""
    local = local_root / rel
    if local.is_file():
        data = local.read_bytes()
        if hashlib.sha256(data).hexdigest() == sha256:
            return data
    data = fetch(base + rel)
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        raise ExportError(f"{rel}: sha256 {got} != catalog {sha256}")
    return data


def read_text_db(blob: bytes) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".sqlite") as f:
        f.write(blob)
        f.flush()
        con = sqlite3.connect(f"file:{f.name}?mode=ro", uri=True)
        try:
            meta = dict(con.execute("select key, value from meta"))
            books = [dict(zip(("id", "ordinal", "name", "shortName", "chapterCount"), r)) for r in
                     con.execute("select id, ordinal, name, short_name, chapters from books order by ordinal")]
            verses: dict = {}
            for b, c, v, text, poetry, para, merged in con.execute(
                    "select book, chapter, verse, text, poetry, paragraph_break, merged_into from verses "
                    "order by book, chapter, verse"):
                if merged is not None:
                    continue                      # text lives in the verse it was merged into
                verses.setdefault((b, c), []).append([v, text, int(poetry), int(para)])
            headings: dict = {}
            for b, c, before, text, kind in con.execute(
                    "select book, chapter, before_verse, text, kind from headings order by book, chapter, rowid"):
                headings.setdefault((b, c), []).append([before, text, kind])
        finally:
            con.close()
    return {"meta": meta, "books": books, "verses": verses, "headings": headings}


def export(content_base: str, bible_app: Path, out_dir: Path) -> list[Path]:
    local_root = bible_app / "pipeline" / "work" / "catalog"
    catalog = json.loads(fetch(content_base + "catalog.v1.json"))
    if catalog.get("schemaVersion") != 1:
        raise ExportError(f"unsupported catalog schemaVersion {catalog.get('schemaVersion')}")
    written = []
    for t in catalog["translations"]:
        db = read_text_db(get_file(t["text"]["path"], t["text"]["sha256"], content_base, local_root))
        voice = next((v for v in t["voices"] if v.get("default")), None)
        if voice is None or not voice.get("complete"):
            raise ExportError(f"{t['id']}: no complete default voice")
        books = []
        for b in db["books"]:
            ref = voice["books"].get(b["id"])
            if ref is None:
                raise ExportError(f"{t['id']} {b['id']}: no audio for default voice")
            audio = json.loads(get_file(ref["path"], ref["sha256"], content_base, local_root))
            by_ch = {c["chapter"]: c["audio"] for c in audio["chapters"]}
            chapters = []
            for n in range(1, b["chapterCount"] + 1):
                vs = db["verses"].get((b["id"], n))
                if not vs:
                    raise ExportError(f"{t['id']} {b['id']} {n}: no verses")
                a = by_ch.get(n)
                if a is None:
                    raise ExportError(f"{t['id']} {b['id']} {n}: no audio")
                chapters.append({"n": n, "verses": vs, "headings": db["headings"].get((b["id"], n), []),
                                 "audio": {"path": a["path"], "durationMs": a["durationMs"], "bytes": a["bytes"]}})
            books.append({"id": b["id"], "ordinal": b["ordinal"], "name": b["name"], "shortName": b["shortName"],
                          "chapters": chapters})
        doc = {"id": t["id"], "language": t["language"], "name": t["name"], "abbreviation": t["abbreviation"],
               "license": t["license"], "attribution": t["attribution"], "audioBase": content_base,
               "voice": {"id": voice["id"], "displayName": voice["displayName"]},
               "textSha256": t["text"]["sha256"], "books": books}
        out = out_dir / f"{t['id']}.json.gz"
        payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
        out.write_bytes(gzip.compress(payload, mtime=0))
        written.append(out)
        print(f"{t['id']}: {len(books)} books, {sum(len(b['chapters']) for b in books)} chapters -> {out}")
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--content-base", default=DEFAULT_CONTENT_BASE)
    ap.add_argument("--bible-app", type=Path, default=DEFAULT_BIBLE_APP)
    ap.add_argument("--out", type=Path, default=ROOT / "data")
    a = ap.parse_args(argv)
    base = a.content_base if a.content_base.endswith("/") else a.content_base + "/"
    a.out.mkdir(parents=True, exist_ok=True)
    try:
        export(base, a.bible_app, a.out)
    except (ExportError, OSError, ValueError, KeyError) as e:
        print(f"export failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
