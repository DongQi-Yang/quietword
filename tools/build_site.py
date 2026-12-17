#!/usr/bin/env python3
"""Build the Quiet Word reading site: one page per language x book x chapter, plus book and language pages.

Input:  data/<translation>.json.gz (written by tools/export_data.py).
Output: <out>/{en,es,pt}/..., <out>/index.html, sitemap*.xml, robots.txt, .nojekyll.
        Only these are written or removed; hand-written pages (privacy.html) and store/ are left alone.

    python3 tools/build_site.py                         # builds into the repository root (served by GitHub Pages)
    python3 tools/build_site.py --out /tmp/site --site-url https://example.org

Pages are plain HTML with inline CSS: no scripts besides JSON-LD, no fonts, no analytics.
Standard library only.
"""
import argparse
import gzip
import html
import json
import os
import re
import shutil
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://dongqi-yang.github.io/quietword"
AUDIO_BASE = "https://pub-973bd42ba0a044c5ab36ea9ec83e6e96.r2.dev/"
APP_STORE_URL = "https://apps.apple.com/app/id6823473215"
HAND_WRITTEN = ("privacy.html",)               # holds the support contact; App Store support URL is the site root
LANG_ORDER = ("en", "es", "pt")
LANG_NAMES = {"en": "English", "es": "Español", "pt": "Português"}
SITEMAP_LIMIT = 50_000
OT_LAST_ORDINAL = 39

# Interface text. Product claims come only from ~/Projects/app-promo-video/claims/quietword.yaml
# (listen-free, verse-follow, resume-position, no-ads, no-account); wording follows the store descriptions.
I18N = {
    "en": {
        "tr": "WEB",
        "tr_full": "World English Bible",
        "psalm": "Psalm",
        "title_chapter": "{ref} ({tr}) — read and listen free",
        "desc_chapter": "Read {ref} in the World English Bible (WEB) and listen to the chapter read aloud, free.",
        "title_book": "{book} ({tr}) — read and listen free",
        "desc_book": "Read and listen to all {n} chapters of {book} in the World English Bible (WEB), free. "
                     "Every chapter read aloud.",
        "desc_book_one": "Read and listen to {book} in the World English Bible (WEB), free. The chapter is read aloud.",
        "title_home": "The Bible ({tr}) — read and listen free",
        "desc_home": "Read the whole Bible free in the World English Bible (WEB): all 66 books, every chapter "
                     "read aloud. Choose a book and a chapter.",
        "h1_home": "The Bible — World English Bible",
        "listen": "Listen to {ref}",
        "audio_note": "Read aloud with the open Kokoro speech model.",
        "no_audio": "Your browser cannot play this audio.",
        "cta": "Listen to the whole Bible in the app",
        "cta_sub": "Quiet Word for iPhone: every chapter read aloud, with the verse highlighted as it is read. "
                   "Resume where you stopped. No ads, ever. No account needed.",
        "cta_store": "Free on the App Store",
        "chapters": "Chapters",
        "ot": "Old Testament", "nt": "New Testament",
        "home": "Bible", "privacy": "Privacy", "support": "Support",
        "languages": "Also in",
        "attribution": 'Scripture: World English Bible (WEB), <a href="https://ebible.org/web/">eBible.org</a>. '
                       'Public Domain. “World English Bible” is a trademark of eBible.org.',
    },
    "es": {
        "tr": "Reina-Valera 1909",
        "tr_full": "Reina-Valera 1909",
        "psalm": "Salmo",
        "title_chapter": "{ref} ({tr}) — leer y escuchar gratis",
        "desc_chapter": "Lee {ref} en la Reina-Valera 1909 y escucha el capítulo leído en voz alta, gratis.",
        "title_book": "{book} ({tr}) — leer y escuchar gratis",
        "desc_book": "Lee y escucha los {n} capítulos de {book} en la Reina-Valera 1909, gratis. "
                     "Cada capítulo leído en voz alta.",
        "desc_book_one": "Lee y escucha {book} en la Reina-Valera 1909, gratis. El capítulo leído en voz alta.",
        "title_home": "La Biblia ({tr}) — leer y escuchar gratis",
        "desc_home": "Lee la Biblia completa gratis en la Reina-Valera 1909: los 66 libros, cada capítulo leído "
                     "en voz alta. Elige un libro y un capítulo.",
        "h1_home": "La Biblia — Reina-Valera 1909",
        "listen": "Escucha {ref}",
        "audio_note": "Lectura generada con el modelo de voz abierto Kokoro.",
        "no_audio": "Tu navegador no puede reproducir este audio.",
        "cta": "Escucha toda la Biblia en la app",
        "cta_sub": "Quiet Word para iPhone: cada capítulo leído en voz alta, con el versículo resaltado mientras "
                   "se lee. Retoma donde lo dejaste. Sin anuncios, nunca. No hace falta cuenta.",
        "cta_store": "Gratis en el App Store",
        "chapters": "Capítulos",
        "ot": "Antiguo Testamento", "nt": "Nuevo Testamento",
        "home": "Biblia", "privacy": "Privacidad", "support": "Soporte",
        "languages": "También en",
        "attribution": 'Texto bíblico: Reina-Valera 1909, <a href="https://ebible.org/spaRV1909/">eBible.org</a>. '
                       'Dominio público.',
    },
    "pt": {
        "tr": "Bíblia Livre",
        "tr_full": "Bíblia Livre",
        "psalm": "Salmo",
        "title_chapter": "{ref} ({tr}) — ler e ouvir grátis",
        "desc_chapter": "Leia {ref} na Bíblia Livre e ouça o capítulo lido em voz alta, de graça.",
        "title_book": "{book} ({tr}) — ler e ouvir grátis",
        "desc_book": "Leia e ouça os {n} capítulos de {book} na Bíblia Livre, de graça. "
                     "Cada capítulo lido em voz alta.",
        "desc_book_one": "Leia e ouça {book} na Bíblia Livre, de graça. O capítulo lido em voz alta.",
        "title_home": "A Bíblia ({tr}) — ler e ouvir grátis",
        "desc_home": "Leia a Bíblia inteira de graça na Bíblia Livre: os 66 livros, cada capítulo lido em voz "
                     "alta. Escolha um livro e um capítulo.",
        "h1_home": "A Bíblia — Bíblia Livre",
        "listen": "Ouça {ref}",
        "audio_note": "Leitura gerada com o modelo de voz aberto Kokoro.",
        "no_audio": "Seu navegador não consegue reproduzir este áudio.",
        "cta": "Ouça a Bíblia inteira no app",
        "cta_sub": "Quiet Word para iPhone: cada capítulo lido em voz alta, com o versículo destacado enquanto "
                   "é lido. Continue de onde parou. Sem anúncios, nunca. Não é preciso conta.",
        "cta_store": "Grátis na App Store",
        "chapters": "Capítulos",
        "ot": "Antigo Testamento", "nt": "Novo Testamento",
        "home": "Bíblia", "privacy": "Privacidade", "support": "Suporte",
        "languages": "Também em",
        # CC BY 4.0 credit as the translators ask (copr.htm in the eBible source), plus the change notice.
        "attribution": 'Texto bíblico: Bíblia Livre (BLIVRE), Copyright © 2018 Diego Santos, Mario Sérgio, '
                       'e Marco Teles, <a href="https://sites.google.com/site/biblialivre/">'
                       'sites.google.com/site/biblialivre</a>; edição de '
                       '<a href="https://ebible.org/porbr2018/">eBible.org</a> de 8 de março de 2022. '
                       'Licença <a href="https://creativecommons.org/licenses/by/4.0/br/">Creative Commons '
                       'Atribuição 4.0 Brasil (CC BY 4.0)</a>. Alterações do Quiet Word: um espaço que faltava em '
                       'Mateus 10:3 e as letras acrósticas dos Salmos mostradas como títulos; não implicam endosso '
                       'dos autores.',
    },
}
LICENSE_URL = {"en": "https://creativecommons.org/publicdomain/mark/1.0/",
               "es": "https://creativecommons.org/publicdomain/mark/1.0/",
               "pt": "https://creativecommons.org/licenses/by/4.0/"}

CSS = """:root{--bg:#fbf8f2;--text:#2a2623;--faint:#6b665e;--accent:#8c6b33;--card:#f1ebdf}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--text:#e0dbd1;--faint:#9e9991;--accent:#c7a873;--card:#1e1d20}}
*{box-sizing:border-box}body{background:var(--bg);color:var(--text);font:18px/1.65 Georgia,"New York",serif;margin:0;padding:20px 16px 48px}
main,header,footer{max-width:680px;margin:0 auto}a{color:var(--accent)}
header{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;font-size:15px;color:var(--faint)}
header a{text-decoration:none}.brand{font-weight:bold}
.crumbs{font-size:15px;color:var(--faint);margin:20px 0 4px}h1{font-size:30px;line-height:1.2;margin:0 0 4px}
.sub{color:var(--faint);margin:0 0 16px;font-size:16px}
.player{background:var(--card);border-radius:12px;padding:14px;margin:16px 0}.player audio{width:100%}
.player p{margin:6px 0 0;font-size:14px;color:var(--faint)}
.cta{display:block;background:var(--accent);color:var(--bg);text-align:center;text-decoration:none;border-radius:12px;padding:14px 16px;margin:16px 0 8px;font-weight:bold;font-size:19px}
.cta small{display:block;font-weight:normal;font-size:14px;opacity:.9}.pitch{font-size:15px;color:var(--faint);margin:0 0 20px}
.v{margin:0 0 6px}.v.pb{margin-top:14px}.v.q{padding-left:1.2em}.v sup{color:var(--faint);font-size:12px;margin-right:4px}
.d,.sp{font-style:italic;color:var(--faint)}h2{font-size:20px;color:var(--accent);margin:28px 0 8px}h3.qa{font-size:17px;margin:18px 0 4px}
.pn{display:flex;justify-content:space-between;gap:12px;margin:28px 0;font-size:16px}
.grid{display:flex;flex-wrap:wrap;gap:8px;padding:0;list-style:none}.grid a{display:block;min-width:48px;text-align:center;padding:10px;background:var(--card);border-radius:8px;text-decoration:none}
.books{columns:2;padding-left:0;list-style:none}.books li{margin:0 0 6px}.one{columns:1}
footer{margin-top:40px;font-size:14px;color:var(--faint);border-top:1px solid rgba(128,128,128,.3);padding-top:16px}"""


# ---------- data ----------

def load_translations(data_dir: Path) -> list[dict]:
    out = []
    for f in sorted(data_dir.glob("*.json.gz")):
        t = json.loads(gzip.decompress(f.read_bytes()))
        if t.get("language") not in I18N:
            raise ValueError(f"{f.name}: no interface text for language {t.get('language')!r}")
        out.append(t)
    langs = [t["language"] for t in out]
    if sorted(langs) != sorted(LANG_ORDER):
        raise ValueError(f"expected one translation per language {LANG_ORDER}, got {langs}")
    ids = [[b["id"] for b in t["books"]] for t in out]
    if any(i != ids[0] for i in ids):
        raise ValueError("translations disagree on the book list; hreflang needs the same books in each")
    for t in out:
        if not t["audioBase"].startswith("https://") or not t["audioBase"].endswith("/"):
            raise ValueError(f"{t['id']}: audioBase must be an https URL ending in /")
        for b in t["books"]:
            ns = [c["n"] for c in b["chapters"]]
            if ns != list(range(1, len(ns) + 1)):
                raise ValueError(f"{t['id']} {b['id']}: chapters not 1..n")
            for c in b["chapters"]:
                if not c["verses"]:
                    raise ValueError(f"{t['id']} {b['id']} {c['n']}: no verses")
    counts = [[len(b["chapters"]) for b in t["books"]] for t in out]
    if any(c != counts[0] for c in counts):
        raise ValueError("translations disagree on chapter counts; hreflang needs the same chapters in each")
    return sorted(out, key=lambda t: LANG_ORDER.index(t["language"]))


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        raise ValueError("empty slug")
    return s


def book_slug(b: dict) -> str:
    return slugify(b["shortName"])


def chapter_path(t: dict, b: dict, n: int) -> str:
    return f"{t['language']}/{book_slug(b)}/{n}"


def first_chapter_rel(t: dict) -> str:
    return f"{book_slug(t['books'][0])}/1"


def chapter_label(t: dict, b: dict) -> str:
    return I18N[t["language"]]["psalm"] if b["id"] == "PSA" else b["shortName"]


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def shard(items: list, limit: int) -> list[list]:
    if limit < 1:
        raise ValueError("limit must be positive")
    return [items[i:i + limit] for i in range(0, len(items), limit)] or [[]]


def snippet(text: str, room: int) -> str:
    """The verse in quotes, cut at a word so the whole thing fits in `room` characters."""
    text = " ".join(text.split())
    if len(text) + 2 <= room:
        return f"“{text}”"
    cut = text[: max(room - 3, 0)].rsplit(" ", 1)[0].rstrip(",;:.")
    return f"“{cut}…”" if cut else ""


def fmt_duration(ms: int) -> str:
    s = round(ms / 1000)
    return f"{s // 60}:{s % 60:02d}"


def iso_duration(ms: int) -> str:
    s = round(ms / 1000)
    return f"PT{s // 60}M{s % 60}S"


def jsonld(obj: dict) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


# ---------- page shell ----------

def shell(lang: str, title: str, desc: str, canonical: str, alternates: dict | None, depth: int, header: str,
          body: str, ld: dict | None = None, footer_attr: str | None = None) -> str:
    up = "../" * depth
    alt = ""
    if alternates:
        alt = "".join(f'<link rel="alternate" hreflang="{l}" href="{esc(u)}">' for l, u in alternates.items())
        alt += f'<link rel="alternate" hreflang="x-default" href="{esc(alternates["en"])}">'
    s = I18N[lang]
    attr = footer_attr if footer_attr is not None else f'<p>{s["attribution"]}</p>'
    home = f'{up}{lang}/' if depth else f'{lang}/'
    footer = (f'<footer>{attr}<p><a href="{home}">{esc(s["home"])}</a> · '
              f'<a href="{up}privacy.html">{esc(s["privacy"])}</a> · '
              f'<a href="{up}privacy.html">{esc(s["support"])}</a> · Quiet Word</p></footer>')
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">'
            f'<link rel="canonical" href="{esc(canonical)}">{alt}'
            f'<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">'
            f'<meta property="og:url" content="{esc(canonical)}"><meta property="og:type" content="website">'
            f'<meta name="apple-itunes-app" content="app-id=6823473215">'
            f'<style>{CSS}</style>{jsonld(ld) if ld else ""}</head><body>'
            f'<header><a class="brand" href="{home}">Quiet Word</a>{header}</header>'
            f'<main>{body}</main>{footer}</body></html>\n')


def lang_switch(lang: str, rel_by_lang: dict, depth: int) -> str:
    up = "../" * depth
    links = " · ".join(f'<a hreflang="{l}" lang="{l}" href="{up}{p}">{LANG_NAMES[l]}</a>'
                       for l, p in rel_by_lang.items() if l != lang)
    return f'<span>{esc(I18N[lang]["languages"])}: {links}</span>'


def cta(lang: str) -> str:
    s = I18N[lang]
    return (f'<a class="cta" href="{APP_STORE_URL}">{esc(s["cta"])}<small>{esc(s["cta_store"])}</small></a>'
            f'<p class="pitch">{esc(s["cta_sub"])}</p>')


# ---------- pages ----------

class Site:
    def __init__(self, translations: list[dict], site_url: str):
        self.ts = translations
        self.url = site_url.rstrip("/")
        for t in translations:
            slugs = [book_slug(b) for b in t["books"]]
            if len(set(slugs)) != len(slugs):
                raise ValueError(f"{t['id']}: duplicate book slugs")

    def abs(self, rel: str) -> str:
        return f"{self.url}/{rel}"

    def alternates(self, rels: dict) -> dict:
        return {l: self.abs(r) for l, r in rels.items()}

    def chapter(self, t: dict, i: int, n: int) -> tuple[str, str]:
        lang, s, b = t["language"], I18N[t["language"]], t["books"][i]
        ch = b["chapters"][n - 1]
        ref = f"{chapter_label(t, b)} {n}"
        rels = {x["language"]: chapter_path(x, x["books"][i], n) + "/" for x in self.ts}
        title = s["title_chapter"].format(ref=ref, tr=s["tr"])
        head = s["desc_chapter"].format(ref=ref)
        desc = f'{head} {snippet(ch["verses"][0][1], 158 - len(head) - 1)}'.strip()
        audio_url = t["audioBase"] + ch["audio"]["path"]
        canonical = self.abs(rels[lang])

        heads: dict = {}
        for before, text, kind in ch["headings"]:
            heads.setdefault(before, []).append((text, kind))

        def heading_html(v):
            out = []
            for text, kind in heads.get(v, []):
                if kind in ("d", "sp"):
                    out.append(f'<p class="{kind}">{esc(text)}</p>')
                elif kind == "qa":
                    out.append(f'<h3 class="qa">{esc(text)}</h3>')
                else:
                    out.append(f'<h2>{esc(text)}</h2>')
            return "".join(out)

        first_v = ch["verses"][0][0]
        verses = [heading_html(0)]
        for v, text, poetry, para in ch["verses"]:
            cls = "v" + (" q" if poetry else "") + (" pb" if para and v != first_v else "")
            verses.append(heading_html(v))
            verses.append(f'<p class="{cls}" id="v{v}" data-v="{v}"><sup>{v}</sup>{esc(text)}</p>')
        shown = {v[0] for v in ch["verses"]} | {0}
        verses += [heading_html(k) for k in sorted(heads) if k not in shown]

        prev, nxt = self.neighbour(t, i, n, -1), self.neighbour(t, i, n, +1)
        nav = (f'<a rel="prev" href="{prev[0]}">‹ {esc(prev[1])}</a>' if prev else "<span></span>") + \
              (f'<a rel="next" href="{nxt[0]}">{esc(nxt[1])} ›</a>' if nxt else "<span></span>")

        body = (f'<p class="crumbs"><a href="../../">{esc(s["home"])}</a> › <a href="../">{esc(b["shortName"])}</a>'
                f' › {n}</p><h1>{esc(ref)}</h1><p class="sub">{esc(s["tr_full"])}</p>'
                f'<div class="player"><audio controls preload="none" src="{esc(audio_url)}">'
                f'<a href="{esc(audio_url)}">{esc(s["no_audio"])}</a></audio>'
                f'<p>{esc(s["listen"].format(ref=ref))} · {fmt_duration(ch["audio"]["durationMs"])} · '
                f'{esc(s["audio_note"])}</p></div>'
                f'{cta(lang)}<article>{"".join(verses)}</article>'
                f'<nav class="pn">{nav}</nav>{cta(lang)}')
        ld = {"@context": "https://schema.org", "@type": "Chapter", "name": f"{ref} ({s['tr_full']})",
              "url": canonical, "inLanguage": lang, "position": n, "isAccessibleForFree": True,
              "license": LICENSE_URL[lang],
              "isPartOf": {"@type": "Book", "name": b["shortName"], "url": self.abs(f"{lang}/{book_slug(b)}/"),
                           "inLanguage": lang},
              "audio": {"@type": "AudioObject", "contentUrl": audio_url, "encodingFormat": "audio/mp4",
                        "duration": iso_duration(ch["audio"]["durationMs"]), "name": ref}}
        return rels[lang], shell(lang, title, desc, canonical, self.alternates(rels), 3,
                                 lang_switch(lang, rels, 3), body, ld)

    @staticmethod
    def neighbour(t: dict, i: int, n: int, step: int):
        books = t["books"]
        if step < 0:
            if n > 1:
                j, m = i, n - 1
            elif i > 0:
                j, m = i - 1, len(books[i - 1]["chapters"])
            else:
                return None
        else:
            if n < len(books[i]["chapters"]):
                j, m = i, n + 1
            elif i + 1 < len(books):
                j, m = i + 1, 1
            else:
                return None
        href = f"../{m}/" if j == i else f"../../{book_slug(books[j])}/{m}/"
        return href, f"{chapter_label(t, books[j])} {m}"

    def book(self, t: dict, i: int) -> tuple[str, str]:
        lang, s, b = t["language"], I18N[t["language"]], t["books"][i]
        rels = {x["language"]: f'{x["language"]}/{book_slug(x["books"][i])}/' for x in self.ts}
        n = len(b["chapters"])
        title = s["title_book"].format(book=b["shortName"], tr=s["tr"])
        desc = (s["desc_book_one"] if n == 1 else s["desc_book"]).format(book=b["shortName"], n=n)
        grid = "".join(f'<li><a href="{c["n"]}/">{c["n"]}</a></li>' for c in b["chapters"])
        body = (f'<p class="crumbs"><a href="../">{esc(s["home"])}</a> › {esc(b["shortName"])}</p>'
                f'<h1>{esc(b["shortName"])}</h1><p class="sub">{esc(b["name"])} · {esc(s["tr_full"])}</p>'
                f'{cta(lang)}<h2>{esc(s["chapters"])}</h2><ul class="grid">{grid}</ul>')
        canonical = self.abs(rels[lang])
        ld = {"@context": "https://schema.org", "@type": "Book", "name": b["shortName"], "alternateName": b["name"],
              "url": canonical, "inLanguage": lang, "license": LICENSE_URL[lang], "isAccessibleForFree": True,
              "hasPart": [{"@type": "Chapter", "position": c["n"], "url": f'{canonical}{c["n"]}/'}
                          for c in b["chapters"]]}
        return rels[lang], shell(lang, title, desc, canonical, self.alternates(rels), 2,
                                 lang_switch(lang, rels, 2), body, ld)

    def home(self, t: dict) -> tuple[str, str]:
        lang, s = t["language"], I18N[t["language"]]
        rels = {x["language"]: f'{x["language"]}/' for x in self.ts}

        def books(sel):
            return "".join(f'<li><a href="{book_slug(b)}/">{esc(b["shortName"])}</a></li>'
                           for b in t["books"] if sel(b["ordinal"]))
        body = (f'<h1>{esc(s["h1_home"])}</h1>{cta(lang)}'
                f'<h2>{esc(s["ot"])}</h2><ul class="books">{books(lambda o: o <= OT_LAST_ORDINAL)}</ul>'
                f'<h2>{esc(s["nt"])}</h2><ul class="books">{books(lambda o: o > OT_LAST_ORDINAL)}</ul>')
        ld = {"@context": "https://schema.org", "@type": "Book", "name": s["tr_full"], "url": self.abs(rels[lang]),
              "inLanguage": lang, "license": LICENSE_URL[lang], "isAccessibleForFree": True}
        return rels[lang], shell(lang, s["title_home"].format(tr=s["tr"]), s["desc_home"], self.abs(rels[lang]),
                                 self.alternates(rels), 1, lang_switch(lang, rels, 1), body, ld)

    def root(self) -> tuple[str, str]:
        items = "".join(f'<li><a hreflang="{t["language"]}" lang="{t["language"]}" href="{t["language"]}/">'
                        f'{esc(I18N[t["language"]]["h1_home"])}</a></li>' for t in self.ts)
        body = (f'<h1>Quiet Word</h1><p class="sub">Read and listen to the Bible · Lee y escucha la Biblia · '
                f'Leia e ouça a Bíblia</p><ul class="books one">{items}</ul>{cta("en")}'
                f'<h2>Support · Soporte · Suporte</h2><p><a href="privacy.html">Contact and privacy policy · '
                f'Contacto y política de privacidad · Contato e política de privacidade</a></p>')
        attributions = "".join(f'<p>{I18N[l]["attribution"]}</p>' for l in LANG_ORDER)
        return "", shell("en", "Quiet Word — read and listen to the Bible free",
                         "Read the whole Bible free in English, Spanish and Portuguese, with every chapter read "
                         "aloud. Quiet Word for iPhone.", self.abs(""), None, 0, "", body, None, attributions)

    def pages(self):
        """Yield (relative directory, html); directories end in '/' ('' is the site root)."""
        yield self.root()
        for t in self.ts:
            yield self.home(t)
            for i, b in enumerate(t["books"]):
                yield self.book(t, i)
                for c in b["chapters"]:
                    yield self.chapter(t, i, c["n"])


# ---------- output ----------

def sitemap_xml(urls: list[str]) -> str:
    body = "".join(f"<url><loc>{esc(u)}</loc></url>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')


def sitemap_index(urls: list[str]) -> str:
    body = "".join(f"<sitemap><loc>{esc(u)}</loc></sitemap>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</sitemapindex>\n')


def clean(out: Path) -> None:
    for lang in LANG_ORDER:
        shutil.rmtree(out / lang, ignore_errors=True)
    for f in out.glob("sitemap*.xml"):
        f.unlink()


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def build(data_dir: Path, out: Path, site_url: str = SITE_URL, limit: int = SITEMAP_LIMIT) -> int:
    site = Site(load_translations(data_dir), site_url)      # validate everything before touching the output
    pages = list(site.pages())
    out.mkdir(parents=True, exist_ok=True)
    clean(out)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda p: write(out / p[0] / "index.html", p[1]), pages))

    groups: dict = {g: [] for g in ("root", *LANG_ORDER)}
    for rel, _ in pages:
        groups[rel.split("/", 1)[0] if rel else "root"].append(site.abs(rel))
    groups["root"] += [site.abs(name) for name in HAND_WRITTEN if (out / name).is_file()]
    shard_urls = []
    for group, urls in groups.items():
        for k, part in enumerate(shard(urls, limit), 1):
            name = f"sitemap-{group}-{k}.xml"
            write(out / name, sitemap_xml(part))
            shard_urls.append(site.abs(name))
    write(out / "sitemap.xml", sitemap_index(shard_urls))
    write(out / "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {site.abs('sitemap.xml')}\n")
    write(out / ".nojekyll", "")
    return len(pages)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--out", type=Path, default=ROOT)
    ap.add_argument("--site-url", default=SITE_URL)
    a = ap.parse_args(argv)
    try:
        n = build(a.data, a.out, a.site_url)
    except (OSError, ValueError, KeyError) as e:
        print(f"build failed: {e}", file=sys.stderr)
        return 1
    print(f"wrote {n} pages to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
