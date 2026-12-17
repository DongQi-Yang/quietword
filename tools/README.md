# Reading site generator

    python3 tools/export_data.py     # app content-host catalog (local bible-app copies reused when sha256 matches) -> data/*.json.gz
    python3 tools/build_site.py      # data/ -> en/ es/ pt/ index.html sitemap*.xml robots.txt .nojekyll
    python3 -m unittest discover -s tests -v

Standard library only (Python 3.10+). `build_site.py` rewrites only what it owns; `privacy.html`, `store/`
and `schema/` are hand-maintained. The last test fails if the committed pages differ from a fresh build.
Site URL, audio host and App Store link are constants at the top of `build_site.py` (`--site-url` overrides).
