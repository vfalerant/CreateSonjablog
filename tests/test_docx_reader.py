"""
tests/test_docx_reader.py

A Word (.docx) beolvasó tesztjei (converter/docx_reader.py,
converter/document_reader.py — 2026.12.06, "Mark feljegyzései").

Futtatás a projekt gyökeréből:

    python -m unittest discover -s tests -t . -v

A tesztek SZINTETIKUS, a teszt futása közben, ideiglenes mappában
összerakott .docx fájlokat használnak (a .docx egy ZIP, benne a
word/document.xml és a word/styles.xml) — így nem függenek a
szerzőtől kapott, a Drive-on lévő mintafájloktól, és hálózati hívás
sincs.
"""

import os
import tempfile
import unittest
import zipfile

from converter.document_reader import READERS, read_document
from converter.docx_reader import read_docx_document
from converter.html_generator import generate_html
from converter.metadata_parser import parse_metadata

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


# ----------------------------------------------------------------
# SEGÉDFÜGGVÉNYEK a szintetikus dokumentum összerakásához
# ----------------------------------------------------------------

def esc(text):
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def run(text, bold=None, italic=None):
    """Egy szövegfutam. bold/italic: None (nincs megadva) / True / False."""

    props = ""

    if bold is not None:
        props += "<w:b/>" if bold else '<w:b w:val="false"/>'

    if italic is not None:
        props += "<w:i/>" if italic else '<w:i w:val="false"/>'

    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""

    return f'<w:r>{rpr}<w:t xml:space="preserve">{esc(text)}</w:t></w:r>'


def para(content="", style=None, num=False):
    """Bekezdés. content: kész futam-XML, vagy sima szöveg (->egy futam)."""

    if content and not content.startswith("<"):
        content = run(content)

    ppr = ""

    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'

    if num:
        ppr += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'

    ppr = f"<w:pPr>{ppr}</w:pPr>" if ppr else ""

    return f"<w:p>{ppr}{content}</w:p>"


def table(rows):
    xml = "<w:tbl>"

    for cells in rows:
        xml += "<w:tr>"

        for cell in cells:
            xml += f"<w:tc>{para(cell)}</w:tc>"

        xml += "</w:tr>"

    return xml + "</w:tbl>"


IMAGE_PARAGRAPH = (
    "<w:p><w:r><w:drawing><wp:inline "
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
    'wordprocessingDrawing"/></w:drawing></w:r></w:p>'
)

# a szerző SAJÁT táblázata — szándékosan van benne egy "Nyelv" sor,
# ami a mi FIELD_MAP-ünk egyik mezőneve is (lásd a docx_reader
# modul tetején: ezért kell legalább 3 egyező mezőnév)
AUTHOR_TABLE = table([
    ["Metaadat-típus", "Részletek / Beállítások"],
    ["Korszak", "01_Egyetem_"],
    ["Szerzői álnév", "P. K. Flint"],
    ["Nyelv", "HU (Master)"],
    ["Állapot", "Átírás"],
])

# a MI metaadat-táblázatunk
OUR_TABLE = table([
    ["Történet azonosító ", "Mark feljegyzései – 1. rész"],
    ["Nyelv", "hu"],
    ["Cím", "Mark feljegyzései – A szabályzat"],
    ["Publikálás dátuma", "2099.12.12 04:01"],
    ["Kategóriák", "Mark feljegyzései, Blog"],
    ["SEO kulcsszavak", "Mark feljegyzései, rövid történet"],
    ["Sorozat neve", "Mark feljegyzései"],
    ["Rész sorszáma", "1"],
])

STYLES_PANDOC = f"""<w:styles xmlns:w="{W}">
<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="BodyText"><w:name w:val="Body Text"/><w:basedOn w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="Heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="Heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="TOCHeading"><w:name w:val="TOC Heading"/><w:basedOn w:val="Heading1"/><w:pPr><w:outlineLvl w:val="9"/></w:pPr></w:style>
<w:style w:type="character" w:styleId="Strong"><w:name w:val="Strong"/><w:rPr><w:b/></w:rPr></w:style>
</w:styles>"""

# LibreOffice-ban mentett, MAGYAR stílusazonosítókkal (ugyanaz a
# "Heading 1", csak "Cmsor1" az azonosítója)
STYLES_LIBREOFFICE_HU = f"""<w:styles xmlns:w="{W}">
<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Cmsor1"><w:name w:val="Heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Szvegtrzs"><w:name w:val="Body Text"/><w:basedOn w:val="Normal"/></w:style>
</w:styles>"""


class DocxTestCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def build(self, body_xml, styles=STYLES_PANDOC, name="teszt.docx"):
        path = os.path.join(self._tmp.name, name)
        document = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="{W}"><w:body>{body_xml}</w:body>'
            f"</w:document>"
        )

        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", document)

            if styles is not None:
                z.writestr("word/styles.xml", styles)

        return path

    def read(self, body_xml, **kwargs):
        return read_docx_document(self.build(body_xml, **kwargs))


# ----------------------------------------------------------------
# A KÉT TÁBLÁZAT MEGKÜLÖNBÖZTETÉSE ÉS A "ELŐTTE LÉVŐ RÉSZ" KIHAGYÁSA
# ----------------------------------------------------------------

class MetadataTableTests(DocxTestCase):

    def test_szerzo_tablazata_kep_es_elotte_levo_resz_kimarad(self):
        rows, blocks = self.read(
            para("Munkablokk & Projektadatok", style="Heading2")
            + AUTHOR_TABLE
            + IMAGE_PARAGRAPH
            + para("")
            + OUR_TABLE
            + para("Mark feljegyzései – A szabályzat", style="Heading1")
            + para("Az egyetlen oka...", style="BodyText")
            + para("Cserébe el kell viselnem...", style="BodyText")
        )

        labels = [label for label, _ in rows]

        # a MI táblázatunk sorai, nem a szerzőé
        self.assertIn("Publikálás dátuma", labels)
        self.assertNotIn("Korszak", labels)
        self.assertEqual(len(rows), 8)

        # a szerző táblázata és a "Munkablokk" fejléc NEM kerül a törzsbe
        texts = [b["text"] for b in blocks]
        self.assertEqual(
            texts,
            [
                "Mark feljegyzései – A szabályzat",
                "Az egyetlen oka...",
                "Cserébe el kell viselnem...",
            ],
        )
        self.assertEqual(blocks[0]["type"], "h1")

    def test_metaadat_ertekek_a_mi_tablazatunkbol_jonnek(self):
        rows, _ = self.read(
            AUTHOR_TABLE + OUR_TABLE + para("Cím", style="Heading1")
            + para("Szöveg")
        )

        metadata, unrecognized = parse_metadata(rows)

        self.assertEqual(metadata["nyelv"], "hu")
        self.assertEqual(metadata["cim"], "Mark feljegyzései – A szabályzat")
        self.assertEqual(metadata["sorozat_nev"], "Mark feljegyzései")
        self.assertEqual(metadata["resz_szam"], 1)
        self.assertEqual(
            metadata["kategoriak"], ["Mark feljegyzései", "Blog"]
        )
        self.assertEqual(unrecognized, [])

    def test_csak_a_szerzo_tablazata_van_nincs_metaadat(self):
        # egyetlen egyező mezőnév ("Nyelv") NEM elég: nem találgatunk
        rows, blocks = self.read(
            AUTHOR_TABLE + para("Cím", style="Heading1") + para("Szöveg")
        )

        self.assertEqual(rows, [])
        self.assertEqual(blocks, [])

    def test_a_tablazat_elotti_szoveg_nem_kerul_a_torzsbe(self):
        _, blocks = self.read(
            para("Ez a szerző jegyzete, nem a történet.")
            + OUR_TABLE
            + para("A történet első sora")
        )

        self.assertEqual([b["text"] for b in blocks], ["A történet első sora"])

    def test_metaadat_cella_formazas_nelkul_kerul_ki(self):
        cim_cella = (
            f'<w:tc>{para(run("Mark ", bold=True) + run("cím", bold=True))}</w:tc>'
        )
        tabla = (
            "<w:tbl>"
            f"<w:tr><w:tc>{para('Cím')}</w:tc>{cim_cella}</w:tr>"
            f"<w:tr><w:tc>{para('Publikálás dátuma')}</w:tc>"
            f"<w:tc>{para('2099.01.01 09:00')}</w:tc></w:tr>"
            f"<w:tr><w:tc>{para('Kategóriák')}</w:tc>"
            f"<w:tc>{para('Blog')}</w:tc></w:tr>"
            "</w:tbl>"
        )

        rows, _ = self.read(tabla + para("Szöveg"))

        self.assertEqual(rows[0], ("Cím", "Mark cím"))


# ----------------------------------------------------------------
# STÍLUSOK, CÍMSOROK
# ----------------------------------------------------------------

class StyleTests(DocxTestCase):

    def test_cimsor_felismerese_a_stilus_neve_alapjan_nem_azonositoja(self):
        # "Heading1" (Pandoc) és "Cmsor1" (magyar LibreOffice) is h1
        _, blocks_a = self.read(
            OUR_TABLE + para("Cím", style="Heading1") + para("x"),
            styles=STYLES_PANDOC,
        )
        _, blocks_b = self.read(
            OUR_TABLE + para("Cím", style="Cmsor1") + para("x"),
            styles=STYLES_LIBREOFFICE_HU,
        )

        self.assertEqual(blocks_a[0]["type"], "h1")
        self.assertEqual(blocks_b[0]["type"], "h1")

    def test_toc_heading_nem_cimsor(self):
        _, blocks = self.read(
            OUR_TABLE + para("Tartalom", style="TOCHeading") + para("x")
        )

        self.assertEqual(blocks[0]["type"], "p")

    def test_cimsorban_nincs_felkover_tag(self):
        _, blocks = self.read(
            OUR_TABLE
            + para(run("Cím", bold=True), style="Heading1")
            + para("x")
        )

        self.assertEqual(blocks[0], {"type": "h1", "text": "Cím"})

    def test_hianyzo_stilusfajl(self):
        _, blocks = self.read(
            OUR_TABLE + para("Első") + para("Második"), styles=None
        )

        self.assertEqual([b["text"] for b in blocks], ["Első", "Második"])


# ----------------------------------------------------------------
# FÉLKÖVÉR / DŐLT, FUTAMOK
# ----------------------------------------------------------------

class FormattingTests(DocxTestCase):

    def test_szomszedos_azonos_formazasu_futamok_egybeolvadnak(self):
        # a Word egy félkövér kifejezést is több futamra darabol
        _, blocks = self.read(
            OUR_TABLE
            + para(
                run("Ez ", bold=False)
                + run("egy ", bold=True)
                + run("félkövér ", bold=True)
                + run("kifejezés", bold=True)
                + run(" vége.")
            )
        )

        self.assertEqual(
            blocks[0]["text"],
            "Ez <strong>egy félkövér kifejezés</strong> vége.",
        )

    def test_dolt_es_felkover_egyutt(self):
        _, blocks = self.read(
            OUR_TABLE + para(run("fontos", bold=True, italic=True))
        )

        self.assertEqual(
            blocks[0]["text"], "<strong><i>fontos</i></strong>"
        )

    def test_karakterstilus_strong(self):
        rpr_strong = '<w:r><w:rPr><w:rStyle w:val="Strong"/></w:rPr><w:t>erős</w:t></w:r>'

        _, blocks = self.read(
            OUR_TABLE + para(run("Egy ") + rpr_strong + run(" szó"))
        )

        self.assertEqual(blocks[0]["text"], "Egy <strong>erős</strong> szó")

    def test_kikapcsolt_felkover_nem_ad_tagot(self):
        _, blocks = self.read(
            OUR_TABLE + para(run("sima szöveg", bold=False))
        )

        self.assertEqual(blocks[0]["text"], "sima szöveg")

    def test_szokoz_a_tagen_kivul_marad(self):
        _, blocks = self.read(
            OUR_TABLE + para(run("a ") + run(" szó ", bold=True) + run("b"))
        )

        self.assertEqual(blocks[0]["text"], "a <strong>szó</strong> b")

    def test_ures_felkover_futam_nem_ad_ures_strong_taget(self):
        # ugyanaz a hiba, ami az "Emily_24_20260824_ENG.odt"-nál az
        # odt_readerben üres <h2></h2>-t okozott
        _, blocks = self.read(
            OUR_TABLE
            + para(run("", bold=True))
            + para(run("A valódi cím", bold=True))
            + para("Szöveg")
        )

        html = generate_html(blocks)

        self.assertNotIn("<strong></strong>", html)
        self.assertTrue(html.startswith("<h2>A valódi cím</h2>"), html)

    def test_sortores_kulon_blokk_es_a_tag_nem_nyulik_at(self):
        br = "<w:r><w:br/></w:r>"

        _, blocks = self.read(
            OUR_TABLE + para(run("egy", bold=True) + br + run("kettő", bold=True))
        )

        self.assertEqual(
            [b["text"] for b in blocks],
            ["<strong>egy</strong>", "<strong>kettő</strong>"],
        )

    def test_oldaltores_nem_sortores(self):
        page_break = '<w:r><w:br w:type="page"/></w:r>'

        _, blocks = self.read(
            OUR_TABLE + para(run("előtte") + page_break + run("utána"))
        )

        self.assertEqual([b["text"] for b in blocks], ["előtteutána"])


# ----------------------------------------------------------------
# ÜRES BEKEZDÉSEK, KÉPEK, LISTÁK, KÖVETETT MÓDOSÍTÁSOK
# ----------------------------------------------------------------

class StructureTests(DocxTestCase):

    def test_ures_bekezdesek_egybevonva_es_elejerol_vegerol_levagva(self):
        _, blocks = self.read(
            OUR_TABLE
            + para("")
            + para("egy")
            + para("")
            + para("")
            + para("")
            + para("kettő")
            + para("")
        )

        self.assertEqual(
            [b["type"] for b in blocks], ["p", "empty", "p"]
        )

    def test_kep_bekezdes_nem_jelenetvaltas(self):
        _, blocks = self.read(
            OUR_TABLE + para("egy") + IMAGE_PARAGRAPH + para("kettő")
        )

        self.assertEqual([b["type"] for b in blocks], ["p", "p"])

    def test_szovegdoboz_szovege_nem_szivarog_a_torzsbe(self):
        textbox = (
            "<w:r><w:pict><w:txbxContent>"
            f"{para('doboz szöveg')}"
            "</w:txbxContent></w:pict></w:r>"
        )

        _, blocks = self.read(
            OUR_TABLE + para(run("látható") + textbox)
        )

        self.assertEqual([b["text"] for b in blocks], ["látható"])

    def test_lista_elem(self):
        _, blocks = self.read(
            OUR_TABLE + para("első pont", num=True) + para("sima")
        )

        self.assertEqual([b["type"] for b in blocks], ["list", "p"])

    def test_kovetett_modositas_beszurt_szoveg_bent_torolt_kint(self):
        tracked = (
            "<w:ins><w:r><w:t>új </w:t></w:r></w:ins>"
            "<w:del><w:r><w:delText>régi </w:delText></w:r></w:del>"
            + run("szöveg")
        )

        _, blocks = self.read(OUR_TABLE + para(tracked))

        self.assertEqual(blocks[0]["text"], "új szöveg")

    def test_hiperhivatkozas_szovege_bent_van(self):
        link = (
            '<w:hyperlink w:anchor="x">'
            + run("link szöveg")
            + "</w:hyperlink>"
        )

        _, blocks = self.read(OUR_TABLE + para(run("Lásd: ") + link))

        self.assertEqual(blocks[0]["text"], "Lásd: link szöveg")

    def test_tab_szokozze_alakul(self):
        tab = "<w:r><w:tab/></w:r>"

        _, blocks = self.read(
            OUR_TABLE + para(run("a") + tab + run("b"))
        )

        self.assertEqual(blocks[0]["text"], "a b")


# ----------------------------------------------------------------
# TELJES LÁNC ÉS A FORMÁTUM-VÁLASZTÓ
# ----------------------------------------------------------------

class PipelineTests(DocxTestCase):

    def test_elso_bekezdes_h2_lesz_a_html_ben(self):
        _, blocks = self.read(
            AUTHOR_TABLE
            + OUR_TABLE
            + para("Mark feljegyzései – A szabályzat", style="Heading1")
            + para("Az egyetlen oka...", style="BodyText")
        )

        html = generate_html(blocks)

        self.assertTrue(
            html.startswith("<h2>Mark feljegyzései – A szabályzat</h2>")
        )
        self.assertIn('<p style="text-align:justify;">Az egyetlen oka...</p>', html)

    def test_read_document_docx_es_odt_kiterjesztes(self):
        self.assertEqual(set(READERS), {".odt", ".docx"})

        path = self.build(OUR_TABLE + para("Szöveg"), name="TESZT.DOCX")

        # a kiterjesztés kis-/nagybetű-független
        rows, blocks = read_document(path)

        self.assertEqual(len(rows), 8)
        self.assertEqual(blocks[0]["text"], "Szöveg")

    def test_ismeretlen_kiterjesztes(self):
        with self.assertRaises(ValueError):
            read_document("regi_dokumentum.doc")

    def test_serult_docx(self):
        path = os.path.join(self._tmp.name, "serult.docx")

        with open(path, "wb") as f:
            f.write(b"ez nem egy zip")

        with self.assertRaises(zipfile.BadZipFile):
            read_document(path)


if __name__ == "__main__":
    unittest.main()
