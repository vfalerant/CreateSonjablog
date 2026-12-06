"""
tests/test_cta_template.py

A SOROZATONKÉNTI CTA-doboz (Elementor sablon) ID tesztjei
(2026.12.06-i bővítés: "Mark feljegyzései" saját CTA-dobozt kap).

Futtatás a projekt gyökeréből:

    python -m unittest discover -s tests -t . -v

SEMMILYEN hálózati hívás nincs: a WordPressClient-et __new__-val,
__init__ NÉLKÜL példányosítjuk (az __init__ a secrets fájlt és a
WP-kapcsolatot igényelné), és csak a CTA-rövidkódot felépítő, tiszta
függvényeket hívjuk. A live-WP-t ez a teszt nem érinti.
"""

import unittest

from converter.navigation import get_cta_template_id, load_series_config
from wordpress.wp_client import WordPressClient, build_elementor_data


# a secrets fájlbeli (általános, Sonja Blonde) alapértelmezések
DEFAULT_IDS = {"hu": 11589, "en": 11612, "es": 11700}


def make_client():
    """__init__ nélküli kliens, csak a CTA-ID szótárral."""
    client = WordPressClient.__new__(WordPressClient)
    client._cta_shortcode_ids = dict(DEFAULT_IDS)
    return client


class SeriesCtaConfigTest(unittest.TestCase):
    """A valódi config/sorozatok.json tartalmát ellenőrzi."""

    @classmethod
    def setUpClass(cls):
        cls.config = load_series_config()

    def test_mark_series_has_own_cta_per_language(self):
        expected = {"hu": 12988, "en": 13001, "es": 13005}

        for nyelv, template_id in expected.items():
            metadata = {"sorozat_nev": "Mark feljegyzései", "nyelv": nyelv}

            self.assertEqual(
                get_cta_template_id(metadata, self.config),
                template_id,
                f"Mark feljegyzései / {nyelv}"
            )

    def test_other_series_have_sonja_blonde_cta(self):
        # 2026.12.06: A szalon és Emily naplója is explicit
        # "cta_sablon_id"-t kapott a configban (a Sonja Blonde
        # dobozok ID-ja, ugyanaz, mint a secrets-beli alapérték).
        expected = {"hu": 11589, "en": 11612, "es": 11622}

        for series in ("A szalon", "Emily naplója"):
            for nyelv, template_id in expected.items():
                metadata = {"sorozat_nev": series, "nyelv": nyelv}

                self.assertEqual(
                    get_cta_template_id(metadata, self.config),
                    template_id,
                    f"{series} / {nyelv}"
                )

    def test_every_series_language_has_cta(self):
        # védőháló: ha új sorozat kerül a configba, ne maradjon
        # véletlenül CTA-azonosító nélkül egy nyelve sem
        for series, langs in self.config.items():
            if not isinstance(langs, dict):
                continue
            for nyelv in ("hu", "en", "es"):
                self.assertTrue(
                    langs[nyelv].get("cta_sablon_id"),
                    f"{series} / {nyelv}: hiányzik a cta_sablon_id"
                )


class GetCtaTemplateIdTest(unittest.TestCase):
    """Defenzív viselkedés: soha nem dob kivételt."""

    def test_missing_series_name(self):
        self.assertIsNone(get_cta_template_id({"nyelv": "hu"}, {}))
        self.assertIsNone(
            get_cta_template_id({"sorozat_nev": "", "nyelv": "hu"}, {})
        )

    def test_unknown_series(self):
        self.assertIsNone(get_cta_template_id(
            {"sorozat_nev": "Nincs ilyen", "nyelv": "hu"},
            {"X": {"hu": {"cta_sablon_id": 1}}}
        ))

    def test_unknown_language(self):
        self.assertIsNone(get_cta_template_id(
            {"sorozat_nev": "X", "nyelv": "es"},
            {"X": {"hu": {"cta_sablon_id": 1}}}
        ))

    def test_empty_value_is_none(self):
        self.assertIsNone(get_cta_template_id(
            {"sorozat_nev": "X", "nyelv": "hu"},
            {"X": {"hu": {"cta_sablon_id": ""}}}
        ))

    def test_non_dict_language_block(self):
        # pl. a "_megjegyzes" jellegű string-kulcs nem okozhat hibát
        self.assertIsNone(get_cta_template_id(
            {"sorozat_nev": "X", "nyelv": "hu"},
            {"X": {"hu": "szöveg"}}
        ))


class BuildCtaShortcodeTest(unittest.TestCase):

    def test_default_from_secrets(self):
        client = make_client()

        self.assertEqual(
            client._build_cta_shortcode("hu"),
            "[INSERT_ELEMENTOR id=11589]"
        )

    def test_override_wins_over_secrets(self):
        client = make_client()

        self.assertEqual(
            client._build_cta_shortcode("en", 13001),
            "[INSERT_ELEMENTOR id=13001]"
        )

    def test_override_works_without_secrets_default(self):
        client = make_client()
        client._cta_shortcode_ids = {"hu": None, "en": None, "es": None}

        self.assertEqual(
            client._build_cta_shortcode("es", 13005),
            "[INSERT_ELEMENTOR id=13005]"
        )

    def test_no_default_no_override_is_none(self):
        client = make_client()
        client._cta_shortcode_ids = {}

        self.assertIsNone(client._build_cta_shortcode("hu"))

    def test_shortcode_ends_up_in_elementor_data(self):
        client = make_client()
        shortcode = client._build_cta_shortcode("hu", 12988)
        data = build_elementor_data("<p>x</p>", shortcode)

        widgets = data[0]["elements"][0]["elements"]
        self.assertEqual(widgets[1]["widgetType"], "shortcode")
        self.assertEqual(
            widgets[1]["settings"]["shortcode"],
            "[INSERT_ELEMENTOR id=12988]"
        )


if __name__ == "__main__":
    unittest.main()
