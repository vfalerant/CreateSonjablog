# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

CreateSonjaBlog is a Windows desktop app (Python + PySide6) that turns an `.odt` / `.docx` post into a scheduled, multilingual (hu/en/es) WordPress post via the REST API (Elementor + RankMath + free Polylang). `README.md` is the English overview; the full decision log is the Hungarian spec `documentation/CreateSonjaBlog_specifikacio.md`.

## Commands

```powershell
python main.py                                                   # run the GUI (from the project root)
python -m unittest discover -s tests -t . -v                     # all tests (offline, no network)
python -m unittest tests.test_cta_template.BuildCtaShortcodeTest # one class / one test method
build_exe.bat                                                    # PyInstaller onefile build -> dist\CreateSonjaBlog.exe
C:\xampp\php\php.exe tests\test_next_part.php                     # tests of the WordPress-side next-part logic
python -m ruff check .                                           # lint (pip install ruff; dev-only, not in requirements.txt)
```

Ruff is configured in `pyproject.toml` with only the error-type rules (`F`, `E9`); style rules are deliberately off because the long Hungarian comments would trigger line-length noise.

## Architecture

Pipeline (wired together in `ui/main_window.py`): `read_document()` -> `parse_metadata()` -> `validate()` -> `generate_html()` -> navigation HTML appended -> `WordPressClient.create_post()` -> Polylang language + translation linking.

- `converter/` is pure logic with no network access. `odt_reader.py` and `docx_reader.py` both return `(metadata_rows, blocks)`; `document_reader.py` picks one by file extension. DOCX uses only stdlib (`zipfile` + `ElementTree`) and finds our metadata table by field labels (>= 3 recognised labels), ignoring anything before it. Everything after the readers is shared.
- `wordpress/wp_client.py` does all network I/O. It must not read `config/sorozatok.json`: series-dependent values (RankMath description suffix, CTA template ID) are computed in `ui/main_window.py` via `converter/navigation.py` and passed in as arguments.
- Free Polylang has no REST support, so the app depends on site-side PHP (`wordpress_functions_php_kiegeszites.php`, installed by hand as `wp-content/themes/oceanwp-child/includes/createsonjablog.php`, required from the child theme's `functions.php`; not a mu-plugin) exposing `sonjablog/v1` endpoints `set-language`, `link-translations`, `category-id`. Post creation order matters: create post -> set language -> then assign categories (otherwise Polylang silently drops non-default-language categories).
- Translation linking: the three language versions of a story share a `csoport_azonosito` (the "Történet azonosító" field verbatim if filled, else "Sorozat neve – Rész sorszáma"); `wordpress/translations.py` keeps group -> post-ID state in `state/forditasi_csoportok.json`.
- `config/sorozatok.json` (hand-maintained) is keyed by the internal Hungarian series name, which must match the document's "Sorozat neve" exactly in all three languages. Per language it holds the first-part URL/title, the `{resz}` URL template and optional button texts, `meta_description_sablon` and `cta_sablon_id`. URLs are stored without the `/en/` `/es/` prefix; `navigation.build_post_path` adds it.
- A series part N also emits a commented-out "next part" button (`<!-- SONJABLOG:NEXT_PART_PLACEHOLDER ... <a href>...</a> -->`). The must-use plugin `sonjablog-next-part.php` (installed as `wp-content/mu-plugins/sonjablog-next-part.php`, deliberately separate from the generator PHP so old posts keep working without the generator or the theme) uncomments it at render time once the post behind that slug is published, and purges part N's LiteSpeed cache on publish. Stored posts are never rewritten. The marker format is a contract between `navigation.py` and that plugin.
- `paths.get_project_root()` resolves `.env/secrets`, `config/` and `state/` relative to the script, or to the `.exe` when frozen (`sys.frozen`).

## Things that bite

- The shipped `.exe` reads `dist\config\sorozatok.json`, not `config\`. After editing the series config, copy it to `dist\config\`; after any code change, rebuild with `build_exe.bat`.
- Secrets (`.env/secrets`) and the `WordPressClient` are loaded once at startup. `CTA_SHORTCODE_ID_*` there are fallbacks; `cta_sablon_id` in `sorozatok.json` overrides them per series and language.
- `.env/` is git-ignored and must never be committed; `dist/` and `state/` are not tracked either.
- English category names are matched character-exactly (case-insensitive) per language, e.g. WordPress has `Mark's notes` with a straight apostrophe, while titles and keywords use the curly `’`.
- RankMath description = SEO snippet + series suffix; displayed length is only ~155-160 characters, so authors keep snippets short.

## Conventions

- Code comments are in Hungarian and very detailed, explaining WHY (especially when replacing a flawed approach). Match that style.
- Every code change must come with an update to **both** `README.md` and the spec (`documentation/CreateSonjaBlog_specifikacio.md`), as part of the same task and the same commit. README is in English, the spec in Hungarian.
- `wordpress/` is tested with mocks only. Never change anything on the live WordPress site as part of development or tests.
- Commit and push only when explicitly asked.
- Tooling quirks: the Edit tool can write literal `\u00xx` escapes into Hungarian text (grep for `u00[0-9a-f][0-9a-f]` afterwards); the Windows console is cp1252, so write non-ASCII script output to a UTF-8 file.
