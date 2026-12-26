# CreateSonjaBlog

**From a LibreOffice document to a scheduled, multilingual WordPress post in one click.**

A Windows desktop app (Python + PySide6) that publishes posts to [sonjablog.com](https://sonjablog.com). The author writes each post in LibreOffice Writer (`.odt`) or Word (`.docx`) as a single file: a metadata table at the top, the story below it. CreateSonjaBlog reads the file, validates it, generates clean HTML and creates or schedules the post through the WordPress REST API, with no copy-pasting into Elementor.

![screenshot](documentation/screenshot.png)

## What it does

- **Reads `.odt` and `.docx` files.** The metadata table (title, publish date, categories, teaser, SEO snippet and keywords, featured image ID, language, series name and part number) is followed by the post body. In `.odt` it is the first table; in `.docx` it is found by its field labels, and anything before it (e.g. an author's own table or notes) is ignored.
- **Validates before anything is sent.** Missing title, invalid date, unknown categories and empty body are listed in plain language, and the *Create post* button stays disabled until the list is empty.
- **Generates the HTML.** Headings, emphasis, scene breaks and lists are mapped to clean HTML. The first paragraph becomes the story's `<h2>` subtitle under the WordPress post title.
- **Shows a preview.** The parsed metadata and a live, editable HTML preview appear before anything is published.
- **Publishes through the REST API.** It creates the post as scheduled (`status: future`), sets the language, resolves category IDs, fills the RankMath SEO fields (title and description, with an optional per-series description sentence) and sets the featured image. Each post gets an author CTA box (an Elementor template), which can be set per series and language.
- **Handles three languages (hu / en / es) with free Polylang.** The free Polylang plugin has no REST support, so a small piece of WordPress-side PHP adds the endpoints for setting a post's language and linking its translations. The app tracks translation groups locally, so the Hungarian, English and Spanish versions of a story end up linked automatically.
- **Builds series navigation.** For multi-part stories it appends previous/next navigation with the correct language prefix (`/`, `/en/`, `/es/`), driven by `config/sorozatok.json`. The "next part" button is generated commented out and a small must-use plugin shows it once that part is actually published. The same file holds per-series button texts, the RankMath description sentence and the CTA template ID (`cta_sablon_id`). Series configured so far: A szalon, Emily naplója, Mark feljegyzései.
- **Ships as a single `.exe`.** `build_exe.bat` packages the app with PyInstaller, so the author can run it without installing Python.

## Built spec-first

The project was built with a spec-driven workflow. The full specification, written before and alongside the code and including decisions, edge cases and post-mortems of real bugs, is in [`documentation/CreateSonjaBlog_specifikacio.md`](documentation/CreateSonjaBlog_specifikacio.md) (in Hungarian). It was implemented with Claude Code against that spec.

## Project structure

```
main.py                 # entry point (GUI)
paths.py                # resolves config/state paths relative to the .exe
converter/              # pure logic, no network calls
  document_reader.py    # picks the ODT or DOCX reader by file extension
  odt_reader.py         # ODT parsing, metadata table detection
  docx_reader.py        # DOCX parsing (stdlib only), metadata table detection by labels
  metadata_parser.py    # metadata table → structured dict
  validators.py         # all pre-publish validation rules
  html_generator.py     # body → HTML
  navigation.py         # per-language series navigation
wordpress/
  wp_client.py          # REST API calls (post, language, categories, translations)
  config.py             # loads credentials from .env/secrets
  translations.py       # translation-group state
ui/main_window.py       # PySide6 window: metadata preview, error list, HTML editor
config/sorozatok.json   # series configuration (hand-maintained)
tests/                  # unit tests (no network)
wordpress_functions_php_kiegeszites.php  # site-side PHP for the generator (child theme include)
sonjablog-next-part.php                  # must-use plugin: "next part" button
```

The processing logic (`converter/`, `wordpress/`) is kept separate from the UI (`ui/`), so a web front end could be added later without rewriting it.

## Getting started

Requirements: Windows, Python 3.10+, and a WordPress site with an Application Password.

**WordPress side (one-time setup):** copy [`wordpress_functions_php_kiegeszites.php`](wordpress_functions_php_kiegeszites.php) to `includes/createsonjablog.php` in your child theme and load it from the theme's `functions.php`:

```php
require_once get_stylesheet_directory() . '/includes/createsonjablog.php';
```

It exposes the RankMath SEO fields to the REST API, adds three authenticated endpoints under `sonjablog/v1` (`set-language`, `link-translations`, `category-id`, all requiring `edit_posts`) so the app can drive free Polylang. See section 4 of the spec for details.

Separately, copy [`sonjablog-next-part.php`](sonjablog-next-part.php) to `wp-content/mu-plugins/`. It reveals the "next part" button of a series post once the next part is published (purging the previous part's LiteSpeed cache). It is a separate must-use plugin on purpose: published posts need it even after the generator is retired or the theme is changed.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py          # run from the project root
```

Credentials go in `.env/secrets`. That folder is git-ignored and is never committed.

**Run the tests:**

```bash
python -m unittest discover -s tests -t . -v
php tests/test_next_part.php        # WordPress-side next-part logic (no WordPress needed)
```

**Build the Windows executable:**

```bash
build_exe.bat           # output: dist/
```

Copy `.env/` and `config/` next to the generated `.exe`. The app creates `state/` itself.

## Tech

Python · PySide6 (Qt) · WordPress REST API · Polylang · RankMath · PyInstaller · unittest

## Out of scope (for now)

Creating new categories, uploading images, inline body images, and editing existing posts.
