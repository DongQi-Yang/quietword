"""Checks the generated reading site: one page per language x book x chapter, every page findable and linked.

Builds the site from data/ into a temporary directory once, then checks the output as a crawler would see it.
A last test checks that the copy committed at the repository root is the same as a fresh build.

Run: python3 -m unittest discover -s tests -v
"""
import gzip
import json
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_site  # noqa: E402

APP_STORE = "https://apps.apple.com/app/id6823473215"
LANGS = ("en", "es", "pt")
CHAPTERS_IN_BIBLE = 1189
BOOKS_IN_BIBLE = 66
SITEMAP_LIMIT = 50_000
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

OUT: Path
SITE_URL = build_site.SITE_URL
DATA: dict


def setUpModule():
    global OUT, DATA
    OUT = Path(tempfile.mkdtemp(prefix="qw-site-"))
    for name in build_site.HAND_WRITTEN:           # pages kept by hand at the site root
        shutil.copy(ROOT / name, OUT / name)
    build_site.build(ROOT / "data", OUT)
    DATA = {t["language"]: t for t in build_site.load_translations(ROOT / "data")}


def tearDownModule():
    shutil.rmtree(OUT, ignore_errors=True)


class Page(HTMLParser):
    """What a crawler reads from one page."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.title, self.lang = "", None
        self.metas, self.links, self.hrefs, self.srcs, self.scripts = {}, [], [], [], []
        self.jsonld, self.audio, self.verses, self.h1 = [], [], [], ""
        self._in, self._buf = None, []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "meta" and "name" in a:
            self.metas[a["name"]] = a.get("content", "")
        elif tag == "link":
            self.links.append(a)
        elif tag == "a" and "href" in a:
            self.hrefs.append(a["href"])
        elif tag == "audio":
            self.audio.append(a)
        elif tag == "script":
            self.scripts.append(a)
        elif tag == "p" and "data-v" in a:
            self.verses.append(int(a["data-v"]))
        if "src" in a:
            self.srcs.append(a["src"])
        if tag in ("title", "h1") or (tag == "script" and a.get("type") == "application/ld+json"):
            self._in, self._buf = tag, []

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == self._in:
            text = "".join(self._buf)
            if tag == "title":
                self.title = text.strip()
            elif tag == "h1":
                self.h1 = text.strip()
            else:
                self.jsonld.append(json.loads(text))
            self._in = None

    def rel(self, name):
        return [l for l in self.links if l.get("rel") == name]


_cache: dict = {}


def page(path: Path) -> Page:
    if path not in _cache:
        _cache[path] = Page(path.read_text(encoding="utf-8"))
    return _cache[path]


def url_of(path: Path) -> str:
    rel = path.relative_to(OUT).as_posix()
    rel = rel[: -len("index.html")] if rel.endswith("index.html") else rel
    return f"{SITE_URL}/{rel}"


def file_of(url: str) -> Path:
    assert url.startswith(SITE_URL + "/"), url
    rel = url[len(SITE_URL) + 1:]
    p = OUT / rel
    return p / "index.html" if rel == "" or rel.endswith("/") else p


def chapter_pages(lang):
    return sorted((OUT / lang).glob("*/*/index.html"))


def book_pages(lang):
    return sorted((OUT / lang).glob("*/index.html"))


def all_html():
    return sorted(OUT.rglob("*.html"))


class TestPageCounts(unittest.TestCase):
    def test_data_has_whole_bible_in_three_languages(self):
        self.assertEqual(sorted(DATA), sorted(LANGS))
        for lang, t in DATA.items():
            self.assertEqual(len(t["books"]), BOOKS_IN_BIBLE, lang)
            self.assertEqual(sum(len(b["chapters"]) for b in t["books"]), CHAPTERS_IN_BIBLE, lang)

    def test_one_page_per_chapter_per_language(self):
        for lang in LANGS:
            self.assertEqual(len(chapter_pages(lang)), CHAPTERS_IN_BIBLE, lang)

    def test_one_contents_page_per_book_per_language(self):
        for lang in LANGS:
            self.assertEqual(len(book_pages(lang)), BOOKS_IN_BIBLE, lang)

    def test_language_home_pages_and_root(self):
        for lang in LANGS:
            self.assertTrue((OUT / lang / "index.html").is_file(), lang)
        self.assertTrue((OUT / "index.html").is_file())
        self.assertTrue((OUT / ".nojekyll").is_file())


class TestEveryPage(unittest.TestCase):
    """Title, description, canonical, hreflang, download link: on every generated page."""

    def generated(self, with_root=True):
        for lang in LANGS:
            yield from [OUT / lang / "index.html", *book_pages(lang), *chapter_pages(lang)]
        if with_root:
            yield OUT / "index.html"   # language chooser: no hreflang of its own

    def test_title_and_description(self):
        for p in self.generated():
            pg = page(p)
            self.assertTrue(pg.title, p)
            d = pg.metas.get("description", "")
            self.assertTrue(20 <= len(d) <= 170, f"{p}: {len(d)} {d!r}")
            self.assertEqual(pg.metas.get("viewport"), "width=device-width, initial-scale=1", p)

    def test_canonical_is_own_absolute_url(self):
        for p in self.generated():
            can = page(p).rel("canonical")
            self.assertEqual(len(can), 1, p)
            self.assertEqual(can[0]["href"], url_of(p))

    def test_hreflang_links_the_same_page_in_three_languages(self):
        for p in self.generated(with_root=False):
            alts = {l["hreflang"]: l["href"] for l in page(p).rel("alternate") if "hreflang" in l}
            self.assertEqual(set(alts), {"en", "es", "pt", "x-default"}, p)
            self.assertEqual(alts["x-default"], alts["en"], p)
            self.assertIn(url_of(p), alts.values(), p)
            for href in alts.values():
                self.assertTrue(file_of(href).is_file(), f"{p} -> {href}")
                # reciprocal: the other page points back at this one
                back = {l["href"] for l in page(file_of(href)).rel("alternate") if "hreflang" in l}
                self.assertIn(url_of(p), back, f"{href} does not link back to {p}")

    def test_download_button(self):
        for p in self.generated():
            self.assertIn(APP_STORE, page(p).hrefs, p)

    def test_html_lang_matches_folder(self):
        for lang in LANGS:
            for p in [OUT / lang / "index.html", *book_pages(lang), *chapter_pages(lang)]:
                self.assertEqual(page(p).lang, lang, p)

    def test_light_no_third_party_scripts(self):
        for p in all_html():
            for s in page(p).scripts:
                self.assertNotIn("src", s, f"{p}: external script")
                self.assertEqual(s.get("type"), "application/ld+json", p)
            for l in page(p).links:
                if l.get("rel") == "stylesheet":
                    self.fail(f"{p}: external stylesheet {l}")


class TestChapterPages(unittest.TestCase):
    def test_every_verse_is_on_the_page(self):
        for lang, t in DATA.items():
            for b in t["books"]:
                for ch in b["chapters"]:
                    p = OUT / build_site.chapter_path(t, b, ch["n"]) / "index.html"
                    want = [v[0] for v in ch["verses"]]
                    self.assertEqual(page(p).verses, want, p)

    def test_audio_player_points_at_app_audio(self):
        for lang, t in DATA.items():
            for b in t["books"]:
                for ch in b["chapters"]:
                    p = OUT / build_site.chapter_path(t, b, ch["n"]) / "index.html"
                    audio = page(p).audio
                    self.assertEqual(len(audio), 1, p)
                    self.assertIn("controls", audio[0], p)
                    self.assertEqual(audio[0].get("preload"), "none", p)
                    want = t["audioBase"] + ch["audio"]["path"]
                    self.assertIn(want, page(p).srcs, p)
                    self.assertTrue(want.startswith("https://"), want)

    def test_structured_data(self):
        for lang in LANGS:
            for p in chapter_pages(lang):
                ld = page(p).jsonld
                self.assertEqual(len(ld), 1, p)
                d = ld[0]
                self.assertEqual(d["@context"], "https://schema.org")
                self.assertEqual(d["@type"], "Chapter")
                self.assertEqual(d["url"], url_of(p))
                self.assertEqual(d["inLanguage"], lang)
                self.assertEqual(d["isPartOf"]["@type"], "Book")
                self.assertTrue(d["license"].startswith("https://"), p)
                self.assertEqual(d["audio"]["@type"], "AudioObject")
            for p in book_pages(lang):
                self.assertEqual(page(p).jsonld[0]["@type"], "Book", p)

    def test_known_titles(self):
        cases = {
            "en/psalms/23/index.html": "Psalm 23 (WEB) — read and listen free",
            "es/salmos/91/index.html": "Salmo 91 (Reina-Valera 1909) — leer y escuchar gratis",
            "pt/salmos/23/index.html": "Salmo 23 (Bíblia Livre) — ler e ouvir grátis",
            "en/john/3/index.html": "John 3 (WEB) — read and listen free",
            "es/juan/3/index.html": "Juan 3 (Reina-Valera 1909) — leer y escuchar gratis",
            "pt/joao/3/index.html": "João 3 (Bíblia Livre) — ler e ouvir grátis",
        }
        for rel, title in cases.items():
            self.assertEqual(page(OUT / rel).title, title, rel)

    def test_descriptions_are_unique_per_language(self):
        for lang in LANGS:
            ds = [page(p).metas["description"] for p in chapter_pages(lang)]
            self.assertEqual(len(ds), len(set(ds)), lang)

    def test_attribution_and_license(self):
        need = {
            "en": ["World English Bible", "Public Domain"],
            "es": ["Reina-Valera 1909", "Dominio público"],
            "pt": ["Bíblia Livre", "Diego Santos, Mario Sérgio, e Marco Teles", "creativecommons.org/licenses/by/4.0",
                   "CC BY 4.0"],
        }
        for lang, words in need.items():
            for p in [chapter_pages(lang)[0], chapter_pages(lang)[-1], book_pages(lang)[0], OUT / lang / "index.html"]:
                text = p.read_text(encoding="utf-8")
                for w in words:
                    self.assertIn(w, text, f"{p}: missing {w!r}")


class TestLinks(unittest.TestCase):
    def test_no_broken_internal_links(self):
        broken = []
        for p in all_html():
            base = url_of(p)
            for ref in page(p).hrefs + [l["href"] for l in page(p).links if "href" in l] + page(p).srcs:
                absu = urljoin(base, ref)
                if not absu.startswith(SITE_URL + "/"):
                    continue
                target = file_of(absu.split("#")[0])
                if not target.is_file():
                    broken.append(f"{p.relative_to(OUT)} -> {ref}")
        self.assertEqual(broken, [], broken[:20])

    def test_only_expected_external_hosts(self):
        allowed = {urlparse(SITE_URL).netloc, "apps.apple.com", urlparse(build_site.AUDIO_BASE).netloc,
                   "ebible.org", "creativecommons.org", "sites.google.com", "www.apple.com"}
        for p in all_html():
            for ref in page(p).hrefs + page(p).srcs:
                host = urlparse(urljoin(url_of(p), ref)).netloc
                if host and not ref.startswith("mailto:"):
                    self.assertIn(host, allowed, f"{p}: {ref}")

    def test_chapter_nav_reaches_every_chapter(self):
        """Starting at Genesis 1 and following "next", a crawler visits every chapter once."""
        for lang in LANGS:
            p, seen = OUT / lang / build_site.first_chapter_rel(DATA[lang]) / "index.html", []
            while p is not None:
                seen.append(p)
                nx = re.search(r'<a rel="next" href="([^"]+)"', p.read_text(encoding="utf-8"))
                p = file_of(urljoin(url_of(p), nx.group(1))) if nx else None
            self.assertEqual(len(seen), CHAPTERS_IN_BIBLE, lang)
            self.assertEqual(len(set(seen)), CHAPTERS_IN_BIBLE, lang)


class TestSitemapAndRobots(unittest.TestCase):
    def test_sitemap_covers_every_page_and_respects_limit(self):
        index = ET.parse(OUT / "sitemap.xml").getroot()
        self.assertEqual(index.tag, "{%s}sitemapindex" % NS["sm"])
        listed = []
        for loc in index.findall("sm:sitemap/sm:loc", NS):
            shard = file_of(loc.text)
            self.assertTrue(shard.is_file(), loc.text)
            urls = [u.text for u in ET.parse(shard).getroot().findall("sm:url/sm:loc", NS)]
            self.assertLessEqual(len(urls), SITEMAP_LIMIT, loc.text)
            self.assertLess(shard.stat().st_size, 50 * 1024 * 1024)
            listed += urls
        self.assertEqual(len(listed), len(set(listed)), "duplicate sitemap entries")
        pages = {url_of(p) for p in all_html()}
        self.assertEqual(set(listed), pages)

    def test_sitemap_shards_split_at_limit(self):
        urls = [f"{SITE_URL}/x/{i}/" for i in range(SITEMAP_LIMIT * 2 + 1)]
        shards = build_site.shard(urls, SITEMAP_LIMIT)
        self.assertEqual([len(s) for s in shards], [SITEMAP_LIMIT, SITEMAP_LIMIT, 1])

    def test_robots(self):
        text = (OUT / "robots.txt").read_text()
        self.assertIn("User-agent: *", text)
        self.assertIn(f"Sitemap: {SITE_URL}/sitemap.xml", text)
        self.assertNotIn("Disallow: /\n", text)


class TestCopy(unittest.TestCase):
    """Site words come only from the app's allowed claims (~/Projects/app-promo-video/claims/quietword.yaml)."""

    BANNED = ["#1", "number one", "best", "guarantee", "ai", "artificial intelligence", "more voices", "extra voices",
              "human recording", "librivox", "care mode", "coming soon", "someone read", "someone to read",
              "no reminders", "no pop-ups", "no badges", "always works offline", "real voice", "voz real",
              "narrador", "narrator", "locutor"]

    def test_interface_text_avoids_banned_words(self):
        for lang, strings in build_site.I18N.items():
            for key, s in strings.items():
                low = s.lower()
                for b in self.BANNED:
                    pat = r"(?<![\w-])" + re.escape(b) + r"(?![\w-])"
                    self.assertIsNone(re.search(pat, low), f"{lang}.{key}: {b!r} in {s!r}")

    def test_root_page_keeps_support_contact_and_privacy(self):
        text = (OUT / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="privacy.html"', text)       # App Store support URL is the root; contact is on privacy.html
        self.assertIn("Support", text)


class TestCommittedCopyIsFresh(unittest.TestCase):
    def test_repo_root_matches_fresh_build(self):
        stale = []
        for f in OUT.rglob("*"):
            if f.is_file():
                committed = ROOT / f.relative_to(OUT)
                if not committed.is_file() or committed.read_bytes() != f.read_bytes():
                    stale.append(str(f.relative_to(OUT)))
        for lang in LANGS:
            for f in (ROOT / lang).rglob("*"):
                if f.is_file() and not (OUT / f.relative_to(ROOT)).is_file():
                    stale.append(f"extra: {f.relative_to(ROOT)}")
        self.assertEqual(stale, [], f"{len(stale)} stale files; run python3 tools/build_site.py: {stale[:10]}")


if __name__ == "__main__":
    unittest.main()
