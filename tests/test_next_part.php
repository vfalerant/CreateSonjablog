<?php
/**
 * tests/test_next_part.php
 *
 * A "következő rész" gomb WordPress-oldali logikájának tesztjei
 * (sonjablog-next-part.php mu-plugin).
 *
 * Futtatás a projekt gyökeréből:
 *
 *     C:\xampp\php\php.exe tests\test_next_part.php
 *
 * NINCS szükség WordPress-re: a felhasznált WP-függvényeket itt
 * egyszerű helyettesítők (stubok) pótolják, az éles oldalt a teszt
 * nem érinti.
 */

define('ABSPATH', __DIR__);
define('OBJECT', 'OBJECT'); // WP-konstans a get_page_by_path-hoz

// --- WordPress-helyettesítők --------------------------------------

$GLOBALS['hooks'] = [];
$GLOBALS['posts'] = [];      // slug -> (object) ID, post_status
$GLOBALS['current_id'] = 0;  // az éppen megjelenített poszt
$GLOBALS['purged'] = [];

function add_action($tag, $fn, $prio = 10, $args = 1) { $GLOBALS['hooks'][$tag][] = $fn; }
function add_filter($tag, $fn, $prio = 10, $args = 1) { $GLOBALS['hooks'][$tag][] = $fn; }
function do_action($tag, ...$args) { if ($tag === 'litespeed_purge_post') { $GLOBALS['purged'][] = $args[0]; } }
function wp_parse_url($url, $component = -1) { return parse_url($url, $component); }
function get_page_by_path($slug, $output, $type) { return $GLOBALS['posts'][$slug] ?? null; }
function get_the_ID() { return $GLOBALS['current_id']; }
function get_permalink($post) { return 'https://example.test/real/' . $post->ID . '/'; }
function esc_url($url) { return $url; }

require __DIR__ . '/../sonjablog-next-part.php';

// --- segédek -------------------------------------------------------

$failures = 0;
$count = 0;

function check($name, $condition)
{
    global $failures, $count;
    $count++;
    if (!$condition) {
        $failures++;
        echo "FAIL: $name\n";
    }
}

function post($id, $status)
{
    return (object) ['ID' => $id, 'post_status' => $status];
}

// pontosan az a szerkezet, amit a generátor (navigation.py) előállít
function marker($href)
{
    return "<div class=\"sonjablog-nav-item\">\n"
        . "<!-- SONJABLOG:NEXT_PART_PLACEHOLDER series=\"Emily naplója\" part=\"41\"\n"
        . "<a class=\"blog-button\" href=\"$href\">\n"
        . "<strong>Emily naplója<br>42. bejegyzés →</strong>\n"
        . "<br>\nFolytasd Emily történetét.\n</a>\n-->\n</div>";
}

function reveal($content, $current_id = 1)
{
    $GLOBALS['current_id'] = $current_id;
    return sonjablog_np_reveal($content);
}

$href = '/emily-naploja-42-bejegyzes/';
$slug = 'emily-naploja-42-bejegyzes';

// --- a gomb megjelenítése ------------------------------------------

$GLOBALS['posts'] = [$slug => post(2, 'publish')];
$out = reveal(marker($href));
check('publikált -> nincs komment', strpos($out, '<!--') === false);
check('publikált -> a tényleges permalink', strpos($out, 'href="https://example.test/real/2/"') !== false);
check('publikált -> a felirat megmarad', strpos($out, '42. bejegyzés →') !== false);
check('publikált -> a csomagoló div megmarad', strpos($out, 'sonjablog-nav-item') !== false);
check('kétszeri futás nem ront', reveal($out) === $out);

foreach (['future', 'draft', 'pending', 'private', 'trash'] as $status) {
    $GLOBALS['posts'] = [$slug => post(2, $status)];
    check("$status -> változatlan", reveal(marker($href)) === marker($href));
}

$GLOBALS['posts'] = [];
check('nincs ilyen poszt -> változatlan', reveal(marker($href)) === marker($href));

// --- védőkorlátok --------------------------------------------------

$GLOBALS['posts'] = [$slug => post(2, 'publish')];
check('önmagára mutató link -> változatlan', reveal(marker($href), 2) === marker($href));

$manual = '<a href="https://sonjablog.com/emily-naploja-42-bejegyzes/">kézi</a>' . marker($href);
check('kézzel már betett gomb -> nincs dupla', reveal($manual) === $manual);

$bare = '<!-- SONJABLOG:NEXT_PART_PLACEHOLDER series="A szalon" part="18" -->';
check('régi, gomb nélküli jelölő -> változatlan', reveal($bare) === $bare);

$other = '<p>szöveg</p><!-- más komment <a href="/' . $slug . '/">x</a> -->';
check('más komment -> változatlan', reveal($other) === $other);

// EN/ES: a nyelvi előtag (és a régi, előtag nélküli link) sem számít
$GLOBALS['posts'] = ['marks-notes-4' => post(5, 'publish')];
foreach (['/en/marks-notes-4/', '/marks-notes-4/'] as $h) {
    check("slug $h", strpos(reveal(marker($h)), 'real/5/') !== false);
}

// --- gyorsítótár-ürítés --------------------------------------------

class FakeWpdb
{
    public $posts = 'wp_posts';
    public $args = [];
    public function esc_like($s) { return addcslashes($s, '_%\\'); }
    public function prepare($sql, ...$args) { $this->args = $args; return $sql; }
    public function get_col($sql) { return ['11', '12']; }
}

$GLOBALS['wpdb'] = new FakeWpdb();
$transition = $GLOBALS['hooks']['transition_post_status'][0];
$published = (object) ['post_type' => 'post', 'post_name' => $slug];

$transition('publish', 'future', $published);
check('publikáláskor ürít', $GLOBALS['purged'] === [11, 12]);
check('a slugra keres', strpos($GLOBALS['wpdb']->args[1], '/' . $slug . '/"') !== false);

$GLOBALS['purged'] = [];
$transition('publish', 'publish', $published);
$transition('future', 'draft', $published);
$transition('publish', 'draft', (object) ['post_type' => 'page', 'post_name' => 'x']);
check('egyéb átmenetnél nem ürít', $GLOBALS['purged'] === []);

echo $failures === 0 ? "OK ($count ellenőrzés)\n" : "$failures / $count HIBA\n";
exit($failures === 0 ? 0 : 1);
