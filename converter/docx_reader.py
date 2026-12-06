"""
converter/docx_reader.py

A Word (.docx) bemeneti formátum beolvasója — az odt_reader.py PÁRJA,
UGYANAZZAL a kimeneti szerződéssel (lásd read_docx_document):

    (metadata_rows, blocks)

  metadata_rows: a metaadat-táblázat nyers (label, érték) sorai
  blocks:        a törzsszöveg blokkjai ({"type": "p"/"h2"/"list"/
                 "empty", "text": ...}) — a html_generator.py ezt
                 alakítja HTML-lé, pontosan úgy, mint az ODT-nél.

Ettől a ponttól fogva (metadata_parser, validators, html_generator,
navigation, wp_client) a két formátum KÖZÖS úton megy tovább, ezeken
semmit nem kellett módosítani.

MIÉRT KELLETT (2026.12.06, "Mark feljegyzései" sorozat): a sorozat
részeit a vendégszerző Word-fájlban küldi. A fájl elején a szerző
SAJÁT, belső "Munkablokk & Projektadatok" táblázata áll (korszak,
szerzői álnév, állapot, egyeztetés...), UTÁNA szúrjuk be a MI
metaadat-táblázatunkat, és csak az után következő rész a bejegyzés.

A KÉT TÁBLÁZAT MEGKÜLÖNBÖZTETÉSE — SZÁNDÉKOSAN A MEZŐNEVEK ALAPJÁN,
NEM POZÍCIÓ SZERINT (az ODT-nél "a dokumentum első táblázata" a
szabály, itt az nem működne: az első táblázat a szerzőé). A MI
táblázatunk az, amelyiknek legalább MIN_RECOGNIZED_LABELS darab
sorának a bal oldali cellája ismert metaadat-mezőnév (lásd
metadata_parser.FIELD_MAP: "Cím", "Publikálás dátuma", ...).
A küszöb azért 3 és nem 1, mert a szerző táblázatában is van egy
"Nyelv" nevű sor ("HU (Master)") — egyetlen egyező mezőnév alapján
tévesen azt választanánk. Minden, ami a mi táblázatunk ELŐTT van
(a szerző táblázata, a képek, üres bekezdések), figyelmen kívül
marad; a törzsszöveg a mi táblázatunk UTÁN kezdődik.

Ha egyetlen táblázat sem felel meg, a visszaadott metadata_rows ÜRES
(és a blocks is üres) — a validators.py ezt a megszokott módon
jelzi ("Nem található metaadat-táblázat..."), nem találgatunk.

Külső könyvtárat NEM használunk (nem python-docx): a .docx egy ZIP
archívum, a szöveg a word/document.xml-ben van, ugyanúgy, ahogy az
odt_reader az ODF content.xml-t olvassa közvetlenül. Így az .exe
csomagolás sem kap új függőséget.
"""

import re
import zipfile
import xml.etree.ElementTree as ET

from converter.metadata_parser import FIELD_MAP
from converter.odt_reader import apply_style, normalize_block_text


# A WordprocessingML névtere. Minden elem/attribútum ide tartozik
# (pl. a bekezdés valójában "{...main}p", nem csak "p").
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}

# Hány ismert metaadat-mezőnevet kell tartalmaznia egy táblázatnak
# ahhoz, hogy a MI metaadat-táblázatunknak tekintsük (lásd a modul
# tetején: miért 3 és nem 1).
MIN_RECOGNIZED_LABELS = 3

# Ezeknek az elemeknek a belsejét SZÁNDÉKOSAN nem olvassuk: rajzok,
# szövegdobozok, beágyazott objektumok (a w:t elemeik szöveg-
# dobozokból "kiszivárognának" a törzsszövegbe), valamint a lábjegyzet-
# /megjegyzés-hivatkozások és a törölt (követett módosítás) szöveg.
_SKIPPED_TAGS = {
    "pPr", "rPr",
    "drawing", "pict", "object", "AlternateContent",
    "footnoteReference", "endnoteReference", "commentReference",
    "del", "moveFrom",
    "instrText", "delText",
}

# A rajz-jellegű elemek: ha egy bekezdésben csak ilyen van (nincs
# szöveg), az NEM "szándékos üres sor" (nem lesz belőle "*"
# jelenetváltás), hanem egyszerűen kihagyjuk — a törzsszövegbe
# ágyazott képeket a program amúgy sem kezeli (lásd a specifikáció
# 12. pontját).
_DRAWING_TAGS = {"drawing", "pict", "object", "AlternateContent"}


def _q(tag):
    return f"{{{W_NS}}}{tag}"


def _local(tag):
    """Egy "{névtér}elem" címke névtér nélküli, rövid neve."""

    return tag.rsplit("}", 1)[-1]


# ----------------------------------------------------------------
# STÍLUSOK
# ----------------------------------------------------------------
#
# FONTOS: a stílusok AZONOSÍTÓJA (styleId) NEM megbízható. Ugyanaz a
# "Heading 1" stílus a Pandoc által készített fájlban "Heading1", a
# LibreOffice-ban mentett magyar fájlban "Cmsor1" az azonosítója (lásd
# a "01_Egyetem_01_A_szabalyzat" két verzióját) — a stílus
# VALÓDI jelentését a w:name (kanonikus angol név) és az
# outlineLvl (szerkezeti szint) mondja meg, ezért azokból dolgozunk.

def _toggle(rpr, tag):
    """
    Egy be/ki kapcsoló jellegű run-tulajdonság (félkövér, dőlt)
    értéke:
      None  — a tulajdonság NINCS megadva (örökölni kell),
      True  — be van kapcsolva (<w:b/> vagy <w:b w:val="1|true|on"/>),
      False — KI van kapcsolva (<w:b w:val="0|false|off"/>).

    A Word explicit "false" értékkel is írja a kikapcsolást (főleg a
    LibreOffice-ban mentett táblázatcellákban), ezért nem elég azt
    nézni, hogy az elem létezik-e.
    """

    if rpr is None:
        return None

    element = rpr.find(f"w:{tag}", NS)

    if element is None:
        return None

    value = element.get(_q("val"))

    if value is None:
        return True

    return value.strip().lower() not in ("0", "false", "off")


def load_style_map(styles_root):
    """
    A styles.xml bekezdés- és karakterstílusaiból szótárat épít:

        styleId -> {"name": ..., "outline": int|None,
                    "bold": True/False/None, "italic": True/False/None}

    A "basedOn" (melyik stílusra épül) láncot végigköveti, így pl. egy
    "First Paragraph" (ami a "Body Text"-re épül) megörökli annak
    tulajdonságait; a gyerek stílus saját, kifejezett értéke mindig
    felülírja a szülőét. Körkörös hivatkozás ellen védett.

    Ha nincs styles.xml (styles_root=None), üres szótárat ad —
    ilyenkor minden bekezdés sima szövegnek számít, a címsorokat
    pedig nem ismerjük fel.
    """

    if styles_root is None:
        return {}

    raw = {}

    for style in styles_root.findall("w:style", NS):

        if style.get(_q("type")) not in ("paragraph", "character"):
            continue

        style_id = style.get(_q("styleId"))

        if not style_id:
            continue

        name_el = style.find("w:name", NS)
        based_el = style.find("w:basedOn", NS)
        outline_el = style.find("w:pPr/w:outlineLvl", NS)
        rpr = style.find("w:rPr", NS)

        outline = None

        if outline_el is not None:
            try:
                outline = int(outline_el.get(_q("val")))
            except (TypeError, ValueError):
                outline = None

        raw[style_id] = {
            "name": name_el.get(_q("val"), "") if name_el is not None else "",
            "based_on": (
                based_el.get(_q("val")) if based_el is not None else None
            ),
            "outline": outline,
            "bold": _toggle(rpr, "b"),
            "italic": _toggle(rpr, "i"),
        }

    resolved = {}
    empty = {"name": "", "outline": None, "bold": None, "italic": None}

    def resolve(style_id, trail=()):

        if style_id in resolved:
            return resolved[style_id]

        info = raw.get(style_id)

        # ismeretlen stílus vagy körkörös "basedOn" lánc
        if info is None or style_id in trail:
            return empty

        parent = (
            resolve(info["based_on"], trail + (style_id,))
            if info["based_on"]
            else empty
        )

        merged = {"name": info["name"]}

        for key in ("outline", "bold", "italic"):
            merged[key] = (
                info[key] if info[key] is not None else parent[key]
            )

        resolved[style_id] = merged

        return merged

    for style_id in raw:
        resolve(style_id)

    return resolved


def _heading_level(style):
    """
    A stílus címsor-szintje (1..9), vagy None, ha nem címsor.

    A szerkezeti szint (outlineLvl 0..8) az elsődleges jel; a
    "heading N" név csak tartalék arra az esetre, ha egy sablon nem
    adná meg a szintet. Az outlineLvl=9 a Wordben "nem címsor"
    (pl. "TOC Heading") — az nem ide tartozik.
    """

    outline = style.get("outline")

    if outline is not None:

        if 0 <= outline <= 8:
            return outline + 1

        return None

    match = re.match(r"^heading\s*([1-9])$", style.get("name", "").lower())

    if match:
        return int(match.group(1))

    return None


# ----------------------------------------------------------------
# SZÖVEG KINYERÉSE EGY BEKEZDÉSBŐL
# ----------------------------------------------------------------

def _paragraph_style(paragraph, style_map):
    """A bekezdés (feloldott) stílusa; ha nincs, üres stílus."""

    pstyle = paragraph.find("w:pPr/w:pStyle", NS)

    if pstyle is None:
        return {"name": "", "outline": None, "bold": None, "italic": None}

    return style_map.get(
        pstyle.get(_q("val")),
        {"name": "", "outline": None, "bold": None, "italic": None},
    )


def _run_format(run, base_bold, base_italic, style_map):
    """
    Egy szövegfutam (w:r) tényleges félkövér/dőlt állapota, a Word
    öröklési sorrendje szerint: bekezdésstílus (base) -> karakterstílus
    (rStyle) -> közvetlen formázás (a run saját rPr-je). Mindegyik
    réteg csak akkor ír felül, ha KIFEJEZETTEN megad értéket.
    """

    bold, italic = base_bold, base_italic

    rpr = run.find("w:rPr", NS)

    if rpr is None:
        return bold, italic

    rstyle = rpr.find("w:rStyle", NS)

    if rstyle is not None:

        char_style = style_map.get(rstyle.get(_q("val")))

        if char_style is not None:

            if char_style["bold"] is not None:
                bold = char_style["bold"]

            if char_style["italic"] is not None:
                italic = char_style["italic"]

    direct_bold = _toggle(rpr, "b")
    direct_italic = _toggle(rpr, "i")

    if direct_bold is not None:
        bold = direct_bold

    if direct_italic is not None:
        italic = direct_italic

    return bold, italic


def _collect_lines(paragraph, style_map, base_bold, base_italic, use_format):
    """
    Egy bekezdés szövegét SOROKRA bontva adja vissza (a kézi sortörés,
    Shift+Enter = <w:br/> új sort jelent), minden sor
    [szöveg, félkövér, dőlt] darabok listája.

    Visszatérési érték: (lines, has_drawing).

    A szomszédos, AZONOS formázású szövegfutamokat egyetlen darabbá
    olvasztjuk össze. Ez azért kell, mert a Word egyetlen
    félkövér kifejezést is gyakran több futamra darabol (helyesírás-
    ellenőrzés, módosítási azonosítók, szerkesztési előzmények miatt),
    és enélkül "<strong>a</strong><strong>b</strong>" jellegű, tördelt
    HTML keletkezne.

    A formázás SOR SZINTEN van felbontva, a tag-pár nem nyúlhat át egy
    soron: egy "<strong>a\\nb</strong>" sortöréses szétvágása
    "<strong>a" és "b</strong>" HIBÁS HTML-t adna.

    use_format=False esetén (címsorok, táblázatcellák) minden szöveg sima.
    """

    lines = [[]]
    state = {"has_drawing": False}

    def add_text(text, bold, italic):

        if not text:
            return

        if not use_format:
            bold, italic = False, False

        line = lines[-1]

        if line and line[-1][1] == bold and line[-1][2] == italic:
            line[-1][0] += text
        else:
            line.append([text, bold, italic])

    def handle_run(run):

        bold, italic = _run_format(run, base_bold, base_italic, style_map)

        for child in run:

            tag = _local(child.tag)

            if tag in _DRAWING_TAGS:
                state["has_drawing"] = True

            elif tag in _SKIPPED_TAGS:
                continue

            elif tag == "t":
                add_text(child.text or "", bold, italic)

            elif tag == "tab":
                add_text(" ", bold, italic)

            elif tag == "noBreakHyphen":
                add_text("-", bold, italic)

            elif tag == "cr":
                lines.append([])

            elif tag == "br":

                # oldal-/oszloptörés NEM sortörés a szövegben
                if child.get(_q("type")) in ("page", "column"):
                    continue

                lines.append([])

    def walk(element):

        for child in element:

            tag = _local(child.tag)

            if tag in _DRAWING_TAGS:
                state["has_drawing"] = True
                continue

            if tag in _SKIPPED_TAGS:
                continue

            if tag == "r":
                handle_run(child)
                continue

            # hivatkozás (hyperlink), elfogadott módosítás (ins),
            # tartalomvezérlő (sdt), mező (fldSimple), stb.: a
            # belsejükben lévő futamokat szintén olvassuk
            walk(child)

    walk(paragraph)

    return lines, state["has_drawing"]


def _render_segment(text, bold, italic):
    """
    Egy azonos formázású szövegdarab HTML-je. Csak akkor csomagoljuk
    <strong>/<i> tagbe, ha a darabban TÉNYLEGESEN van szöveg (az
    odt_reader.py-ban egyszer már okozott hibát az üres, de félkövérre
    állított darab: "<strong></strong>" lett belőle, ami szövegként
    már nem üres, és üres <h2>-t eredményezett). A darab szélén lévő
    szóközök a tagen KÍVÜL maradnak, hogy ne legyen "<strong>szó </strong>".
    """

    if not (bold or italic) or not text.strip():
        return text

    stripped = text.strip()
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]

    return lead + apply_style(stripped, bold, italic) + trail


def _render_line(segments):
    return "".join(
        _render_segment(text, bold, italic)
        for text, bold, italic in segments
    )


def _plain_text(paragraph, style_map):
    """Egy bekezdés szövege formázás nélkül, egyetlen sorban."""

    lines, _ = _collect_lines(paragraph, style_map, False, False, False)

    return normalize_block_text(
        " ".join(_render_line(line) for line in lines)
    )


# ----------------------------------------------------------------
# BEKEZDÉS -> BLOKKOK
# ----------------------------------------------------------------

def _append_empty(blocks):
    """
    "Szándékos üres sor" blokk (a html_generator "*" elválasztót
    csinál belőle) — de PEREMKÜLÖNBSÉG az ODT-hez képest: az egymás
    utáni üres bekezdéseket EGYBE vonjuk. Wordben gyakori, hogy a
    szerző többször is Entert üt a térköz kedvéért, abból nem
    szeretnénk egymás utáni "* * *" jelenetváltásokat.
    """

    if blocks and blocks[-1]["type"] == "empty":
        return

    blocks.append({"type": "empty", "text": ""})


def process_paragraph(paragraph, blocks, style_map):
    """
    Egy w:p elemet dolgoz fel, és 0, 1 vagy több blokkot ad a blocks
    listához (több akkor, ha a bekezdésben kézi sortörés van — ugyanúgy,
    ahogy az odt_reader.py is külön blokkokra bontja a Shift+Enter-t).

    Típusok: "h1".."h9" (címsor-stílus), "list" (automatikus számozás
    vagy felsorolás), "p" (minden más), "empty" (üres bekezdés).
    """

    style = _paragraph_style(paragraph, style_map)
    level = _heading_level(style)

    numpr = paragraph.find("w:pPr/w:numPr", NS)
    num_id = numpr.find("w:numId", NS) if numpr is not None else None
    is_list = (
        numpr is not None
        and not (num_id is not None and num_id.get(_q("val")) == "0")
    )

    # címsorban nincs értelme külön félkövér/dőlt formázásnak (a címsor
    # maga a kiemelés, és a html_generator úgyis lehúzza a tageket)
    use_format = level is None

    lines, has_drawing = _collect_lines(
        paragraph,
        style_map,
        bool(style["bold"]) if use_format else False,
        bool(style["italic"]) if use_format else False,
        use_format,
    )

    rendered = [normalize_block_text(_render_line(line)) for line in lines]

    if level is not None:

        # a címsor egyetlen blokk, a sortöréseket szóközre cseréljük
        # (ugyanúgy, mint az odt_reader.process_heading)
        text = normalize_block_text(" ".join(r for r in rendered if r))

        if text:
            blocks.append({"type": f"h{level}", "text": text})

        return

    # a bekezdés végén lévő üres sorok (pl. egy véletlen záró
    # sortörés) nem jelentenek jelenetváltást
    while len(rendered) > 1 and not rendered[-1]:
        rendered.pop()

    if not any(rendered):

        # csak kép/rajz van benne -> nem üres sor, kihagyjuk
        if has_drawing:
            return

        _append_empty(blocks)
        return

    for text in rendered:

        if not text:
            _append_empty(blocks)
            continue

        blocks.append({"type": "list" if is_list else "p", "text": text})


def walk_body(elements, blocks, style_map):
    """
    A metaadat-táblázat UTÁNI elemeket járja be, sorrendben. A
    bekezdéseket feldolgozza; minden más (a szakasz-beállítás, a
    könyvjelzők, egy esetleges további táblázat vagy tartalomvezérlő)
    belsejében keresi tovább a bekezdéseket — ugyanaz az elv, mint az
    odt_reader.walk_content-nél.
    """

    for element in elements:

        tag = _local(element.tag)

        if tag == "p":
            process_paragraph(element, blocks, style_map)

        elif tag in ("sectPr", "bookmarkStart", "bookmarkEnd"):
            continue

        else:
            walk_body(list(element), blocks, style_map)


# ----------------------------------------------------------------
# METAADAT-TÁBLÁZAT
# ----------------------------------------------------------------

def _table_rows(table, style_map):
    """
    A táblázat soraiból (label, érték) párokat készít — a sor első két
    cellája, formázás nélküli szöveggel (a metaadat-mezők MINDIG sima
    szövegek, ugyanaz az elv, mint az odt_reader.extract_cell_text-nél:
    ha a szerző véletlenül félkövérre állította a címet, az ne kerüljön
    HTML-tagként a WordPress posztcímbe). A 2-nél kevesebb cellás sorokat
    kihagyja.
    """

    rows = []

    for row in table.findall("w:tr", NS):

        cells = row.findall("w:tc", NS)

        cell_texts = []

        for cell in cells:

            texts = [
                _plain_text(p, style_map)
                for p in cell.findall("w:p", NS)
            ]

            cell_texts.append(" ".join(t for t in texts if t))

        if len(cell_texts) >= 2:
            rows.append((cell_texts[0], cell_texts[1]))

    return rows


def _recognized_label_count(rows):
    """Hány sor bal oldali cellája ismert metaadat-mezőnév."""

    return sum(
        1
        for label, _ in rows
        if label.strip().lower() in FIELD_MAP
    )


# ----------------------------------------------------------------
# FŐ BELÉPÉSI PONT
# ----------------------------------------------------------------

def read_docx_document(filepath):
    """
    A modul FŐ belépési pontja — a read_odt_document() megfelelője,
    ugyanazzal a visszatérési szerződéssel: (metadata_rows, blocks).

    Lásd a modul tetején, hogyan találjuk meg a MI metaadat-
    táblázatunkat (mezőnevek alapján), és miért marad figyelmen kívül
    minden, ami előtte van.

    Hibás/sérült fájlra (nem ZIP, hiányzó word/document.xml)
    kivételt dob — a GUI ezt hibaüzenetként jeleníti meg.
    """

    with zipfile.ZipFile(filepath) as z:

        document_xml = z.read("word/document.xml")

        styles_xml = (
            z.read("word/styles.xml")
            if "word/styles.xml" in z.namelist()
            else None
        )

    document_root = ET.fromstring(document_xml)

    styles_root = (
        ET.fromstring(styles_xml) if styles_xml is not None else None
    )

    style_map = load_style_map(styles_root)

    body = document_root.find("w:body", NS)

    children = list(body)

    # 1. lépés: a MI metaadat-táblázatunk megkeresése (az első olyan,
    # amelyik elég ismert mezőnevet tartalmaz)
    metadata_index = None
    metadata_rows = []

    for index, child in enumerate(children):

        if _local(child.tag) != "tbl":
            continue

        rows = _table_rows(child, style_map)

        if _recognized_label_count(rows) >= MIN_RECOGNIZED_LABELS:
            metadata_index = index
            metadata_rows = rows
            break

    # nincs metaadat-táblázat -> a validators.py jelzi; a törzsszöveget
    # SZÁNDÉKOSAN nem találgatjuk (nem tudnánk, honnan kezdődik)
    if metadata_index is None:
        return [], []

    # 2. lépés: a törzsszöveg = a metaadat-táblázat UTÁNI minden
    blocks = []

    walk_body(children[metadata_index + 1:], blocks, style_map)

    # az elejéről/végéről levágjuk a felesleges üres blokkokat — ugyanaz,
    # mint az odt_reader.read_odt_document végén (a táblázat és a szöveg
    # közti elválasztó üres bekezdés nem jelenetváltás)
    while blocks and blocks[-1]["type"] == "empty":
        blocks.pop()

    while blocks and blocks[0]["type"] == "empty":
        blocks.pop(0)

    return metadata_rows, blocks
