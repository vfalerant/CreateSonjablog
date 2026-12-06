"""
converter/document_reader.py

A bemeneti fájl FORMÁTUMA szerint (a kiterjesztés alapján) választ
beolvasót — a program többi része (GUI, validáció, HTML-generálás,
WordPress-küldés) innentől nem tud arról, hogy ODT vagy DOCX érkezett:
mindkét beolvasó UGYANAZT adja vissza,

    (metadata_rows, blocks)

lásd converter/odt_reader.py (LibreOffice .odt) és
converter/docx_reader.py (Word .docx, 2026.12.06-i bővítés — a
"Mark feljegyzései" sorozat vendégszerzője Word-ben ír).
"""

import os

from converter.docx_reader import read_docx_document
from converter.odt_reader import read_odt_document


# A támogatott kiterjesztések (kisbetűvel) -> beolvasó függvény.
# Új formátum felvételénél ITT kell bővíteni, és a GUI fájlválasztó
# szűrőjét is (ui/main_window.py, FILE_DIALOG_FILTER).
READERS = {
    ".odt": read_odt_document,
    ".docx": read_docx_document,
}


def read_document(filepath):
    """
    Beolvassa a megadott ODT vagy DOCX fájlt, és visszaad egy
    (metadata_rows, blocks) tuple-t.

    Más kiterjesztésre ValueError-t dob (nem próbálja kitalálni a
    formátumot) — pl. a régi, bináris .doc formátumot a program NEM
    tudja olvasni, azt előbb .docx-ként kell elmenteni.
    """

    extension = os.path.splitext(filepath)[1].lower()

    reader = READERS.get(extension)

    if reader is None:
        raise ValueError(
            f"Nem támogatott fájlformátum: '{extension}'. "
            f"Támogatott formátumok: {', '.join(READERS)} "
            f"(a régi .doc formátumot mentsd el előbb .docx-ként)."
        )

    return reader(filepath)
