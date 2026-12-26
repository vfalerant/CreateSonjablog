<?php
/**
 * Plugin Name: SonjaBlog – Következő rész gomb
 * Description: A sorozat-posztok alján megjeleníti a "következő rész" gombot, amint a következő rész publikálva van. A posztok megjelenítéséhez szükséges — NE töröld, amíg sorozat-posztok vannak az oldalon.
 * Version:     1.0.0
 * Author:      SonjaBlog
 */

/**
 * HOVA KERÜL:  wp-content/mu-plugins/sonjablog-next-part.php
 * (közvetlenül a mu-plugins mappába, NEM almappába — az almappákban
 * lévő fájlokat a WordPress nem tölti be magától).
 *
 * MIÉRT KÜLÖN FÁJL, ÉS MIÉRT MU-PLUGIN (2026.12.26)? Az élettartama
 * eltér a generátorétól: a createsonjablog.php (REST végpontok,
 * RankMath mezők) csak addig kell, amíg új posztot generálunk, ez
 * viszont addig, amíg a régi posztok léteznek. Mu-pluginként nem függ
 * a témától (témaváltás nem érinti), és a WP adminban nem lehet
 * véletlenül kikapcsolni.
 *
 * Csak WordPress-alapfüggvényeket használ: nem kell hozzá sem
 * generátor, sem Elementor, sem Polylang. A LiteSpeed Cache-ürítés
 * LiteSpeed nélkül egyszerűen hatástalan.
 *
 * A gombok KINÉZETE részben a ".blog-button" globális CSS-ből jön
 * (Testreszabó -> "Additional CSS"), ami TÉMÁNKÉNT tárolódik:
 * témaváltáskor azt át kell másolni.
 *
 * A függvénynevek "sonjablog_np_" előtagúak, hogy a korábbi, a
 * createsonjablog.php-ba épített változattal EGYSZERRE betöltve se
 * legyen "Cannot redeclare" végzetes hiba (az átállás így leállás
 * nélkül elvégezhető).
 */

if (!defined('ABSPATH')) {
    exit; // közvetlen elérés tiltva
}


// ============================================================
// 1. "Következő rész" gomb — automatikus megjelenítés
// ============================================================
//
// A generátor minden sorozat-poszt aljára egy KIKOMMENTEZETT gombot
// tesz (converter/navigation.py build_next_part_marker):
//
//   <!-- SONJABLOG:NEXT_PART_PLACEHOLDER series="..." part="41"
//   <a class="blog-button" href="/emily-naploja-42-bejegyzes/">...</a>
//   -->
//
// Ez a blokk a poszt MEGJELENÍTÉSEKOR megnézi, hogy a gombban
// hivatkozott poszt publikált-e, és ha igen, a gombot komment nélkül
// adja ki. A tárolt posztot NEM módosítja.
//
// MIÉRT NEM IDŐZÍTÉS (pl. "a következő rész dátuma + 1 perc")? A sima
// HTML nem tud időzíteni (JavaScript kellene, a látogató órájával), a
// WP-Cron késve is publikálhat (-> 404-es gomb), és az átütemezést sem
// követné. A poszt tényleges állapota mindezt magától megoldja.
//
// DEFENZÍV ELV: ha bármi nem stimmel (nincs gomb a jelölőben, nincs
// ilyen slugú publikált poszt, a link önmagára mutat, vagy a gombot már
// kézzel betették), a tartalom VÁLTOZATLAN marad.

/**
 * A gomb href-jéből kiveszi a slugot (az útvonal utolsó szakaszát).
 * Az /en/ és /es/ előtag így nem számít, és a korábban, előtag nélkül
 * generált linkek is működnek.
 */
function sonjablog_np_slug_from_url($url)
{
    $path = trim((string) wp_parse_url($url, PHP_URL_PATH), '/');

    return $path === '' ? '' : basename($path);
}

function sonjablog_np_reveal($content)
{
    if (strpos($content, 'SONJABLOG:NEXT_PART_PLACEHOLDER') === false) {
        return $content;
    }

    // a látható (kommenteken KÍVÜLI) tartalom — ebben keressük, hogy a
    // gomb nincs-e már kézzel betéve (ne jelenjen meg kétszer)
    $visible = preg_replace('/<!--.*?-->/s', '', $content);

    $result = preg_replace_callback(
        '/<!--\s*SONJABLOG:NEXT_PART_PLACEHOLDER\b(.*?)-->/s',
        function ($marker) use ($visible) {

            if (!preg_match(
                '/<a\s[^>]*href="([^"]+)"[^>]*>.*?<\/a>/s',
                $marker[1],
                $button
            )) {
                return $marker[0]; // régi, gomb nélküli jelölő
            }

            $slug = sonjablog_np_slug_from_url($button[1]);

            if ($slug === '') {
                return $marker[0];
            }

            // közvetlen slug-keresés: nem szűri a Polylang aktuális
            // nyelve, és MINDEN státuszt visszaad -> külön ellenőrizzük
            $target = get_page_by_path($slug, OBJECT, 'post');

            if (!$target || $target->post_status !== 'publish') {
                return $marker[0];
            }

            // önmagára mutató link (elírt "Rész sorszáma" a
            // dokumentumban) -> inkább ne jelenjen meg gomb
            if ((int) $target->ID === (int) get_the_ID()) {
                return $marker[0];
            }

            $already = '#href="[^"]*/' . preg_quote($slug, '#') . '/?"#';

            if (preg_match($already, $visible)) {
                return $marker[0];
            }

            // a várt útvonal helyett a poszt TÉNYLEGES linkje
            return str_replace(
                'href="' . $button[1] . '"',
                'href="' . esc_url(get_permalink($target)) . '"',
                $button[0]
            );
        },
        $content
    );

    // preg-hiba esetén (null) az eredeti tartalmat adjuk vissza
    return $result === null ? $content : $result;
}

// a 20-as prioritás az Elementor (9) UTÁN fut, tehát már a kész,
// felépített tartalmat kapjuk — minden oldalletöltéskor, az Elementor
// elem-gyorsítótárától függetlenül
add_filter('the_content', 'sonjablog_np_reveal', 20);


// --- 2. Az előző rész gyorsítótárának ürítése publikáláskor ---
//
// Az oldalon LiteSpeed Cache fut: enélkül az előző rész a gomb NÉLKÜLI,
// elmentett változatát mutatná tovább. Amikor egy poszt publikálttá
// válik (ütemezett is), megkeressük azokat a posztokat, amelyek
// jelölője erre a slugra mutat, és csak azok cache-ét ürítjük. Ha a
// LiteSpeed nincs bekapcsolva, a do_action hatástalan.

add_action('transition_post_status', function ($new_status, $old_status, $post) {

    if (
        $new_status !== 'publish'
        || $old_status === 'publish'
        || $post->post_type !== 'post'
        || $post->post_name === ''
    ) {
        return;
    }

    global $wpdb;

    $ids = $wpdb->get_col($wpdb->prepare(
        "SELECT ID FROM {$wpdb->posts}
         WHERE post_type = 'post' AND post_status = 'publish'
           AND post_content LIKE %s AND post_content LIKE %s",
        '%' . $wpdb->esc_like('SONJABLOG:NEXT_PART_PLACEHOLDER') . '%',
        '%' . $wpdb->esc_like('/' . $post->post_name . '/"') . '%'
    ));

    foreach ($ids as $id) {
        do_action('litespeed_purge_post', (int) $id);
    }
}, 10, 3);
