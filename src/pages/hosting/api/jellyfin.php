<?php
// what the tab with other servers shows while the media server is off
require_once dirname(__DIR__) . '/lib/library.php';
require_once dirname(__DIR__) . '/lib/room.php';
header('Content-Type: application/json');

function file_link($code, $what)
{
    global $site;
    return "{$site['address']}/api/file.php?" . http_build_query(['id' => $code, 'what' => $what]);
}

// whether browsers may get posters and covers from the server by themselves, its owner decides that
function straight_pictures($server)
{
    return $server['direct'] !== 'off' && strpos($server['address'], 'https:') === 0;
}

$session = session();
if (!$session) {
    http_response_code(401);
    exit('{}');
}
foreach (['stay', 'room'] as $do) {
    // a page that still plays a video, or that wants to know why it can't
    $found = isset($_GET[$do]) ? find_item((string) $_GET[$do], $session['user']) : null;
    if ($found && $do === 'stay') {
        stay_in_room($found[0], $found[1]['url'], (string) ($_GET['page'] ?? ''));
    }
    if (isset($_GET[$do])) {
        exit(json_encode(['full' => $found && $do === 'room' && room_is_full($jellyfins[$found[0]], $found[0])]));
    }
}
// what a visitor gets to see of an item
function plain_item($item)
{
    unset($item['remote'], $item['here']);
    $item['poster'] = file_link($item['url'], 'poster');
    foreach ($item['subs'] as $n => $sub) {
        $item['subs'][$n]['url'] = file_link($item['url'], $sub['number']);
    }
    return $item;
}

// a title of a big library: its server, and its own id there
function asked_title($text, $user)
{
    global $jellyfins;
    list($id, $title) = explode('/', $text, 2) + ['', ''];
    $server = isset($jellyfins[$id]) ? $jellyfins[$id] : null;
    $fits = $server && may_watch($server, $user) && preg_match('/^[\w-]{0,80}$/D', $title);
    return $fits && $server['direct'] !== 'off' ? [$id, $title] : null;
}

if (isset($_GET['all'])) {
    $asked = asked_title((string) $_GET['all'], $session['user']);
    $file = $asked ? titles_file($asked[0]) : '';
    header('Content-Type: text/plain; charset=utf-8');
    if (!$file || !is_file($file)) {
        http_response_code(404);
        exit();
    }
    // its address has the version in it, so browsers can keep it
    header('Cache-Control: private, max-age=604800');
    if (extension_loaded('zlib') && !ini_get('zlib.output_compression')) {
        ob_start('ob_gzhandler', 1 << 16);
    }
    $list = fopen($file, 'rb');
    fgets($list);
    fpassthru($list);
    exit();
}
if (isset($_GET['title'])) {
    require_once dirname(__DIR__) . '/lib/client.php';
    $asked = asked_title((string) $_GET['title'], $session['user']);
    try {
        $found = $asked && $asked[1] ? open_title($asked[0], $asked[1], !empty($_GET['tv'])) : [];
        exit(json_encode(['items' => array_map('plain_item', $found)]));
    } catch (Problem $error) {
        http_response_code(502);
        exit('{}');
    }
}
if (isset($_GET['opened'])) {
    // for Continue Watching and links, which only know the code of a video
    preg_match_all('/[0-9a-f]{16}/', (string) $_GET['opened'], $codes);
    $found = [];
    foreach ($jellyfins as $id => $server) {
        if (empty($server['big']) || !may_watch($server, $session['user'])) {
            continue;
        }
        $items = items($id);
        $keys = array_column(array_intersect_key($items, array_flip($codes[0])), 'key', 'key');
        foreach ($items as $item) {
            if (isset($keys[$item['key']])) {
                $found[] = plain_item($item);
            }
        }
    }
    exit(json_encode(['items' => $found]));
}
if (isset($_GET['about'])) {
    require_once dirname(__DIR__) . '/lib/client.php';
    $asked = strpos($_GET['about'], '/') ? asked_title((string) $_GET['about'], $session['user']) : null;
    $found = $asked ? [$asked[0], ['remote' => ['image' => $asked[1]]]] : find_item((string) $_GET['about'], $session['user']);
    $server = $found ? $jellyfins[$found[0]] : [];
    // the key is only here when the hosting needs it to play
    if (empty($server['token']) || empty($server['user'])) {
        exit('{}');
    }
    try {
        $path = "/Users/{$server['user']}/Items/" . rawurlencode($found[1]['remote']['image']);
        $raw = ask_jellyfin($server['address'], $path, $server['token']);
        exit(json_encode(about_item($raw, isset($server['kind']) ? $server['kind'] : 'jellyfin')));
    } catch (Problem $error) {
        exit('{}'); // the window opens without it
    }
}
if (isset($_GET['music'])) {
    $found = ['servers' => [], 'songs' => []];
    foreach ($jellyfins as $id => $server) {
        $songs = may_watch($server, $session['user']) ? songs($id) : [];
        if ($songs) {
            $found['servers'][] = ['id' => $id, 'name' => $server['name'], 'owner' => $server['owner']];
            foreach ($songs as $song) {
                $song['url'] = file_link($song['id'], 'song');
                // the stored one is at the server itself
                if ($song['cover'] && !straight_pictures($server)) {
                    $song['cover'] = file_link($song['id'], 'cover');
                }
                $found['songs'][] = $song;
            }
        }
    }
    $mark = md5(json_encode($found));
    if (isset($_GET['have']) && $_GET['have'] === $mark) {
        http_response_code(204);
        exit();
    }
    exit(json_encode($found + ['mark' => $mark]));
}
$servers = [];
$files = [];
if (array_filter($jellyfins, function ($s) { return !empty($s['waiting']) && !empty($s['big']); })) {
    require_once dirname(__DIR__) . '/lib/client.php';
}
foreach ($jellyfins as $id => $server) {
    if (!may_watch($server, $session['user'])) {
        continue;
    }
    $big = !empty($server['big']);
    $reading = null;
    if ($big && !empty($server['waiting'])) {
        // adding one should not take longer because of it
        if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
            read_more($server);
        }
        $reading = still_reading($id);
        $server['big'] = get(get(added(), $id, []), 'big', 1);
    }
    $list = $big ? titles_file($id) : '';
    clearstatcache();
    $version = $list && is_file($list) ? filemtime($list) . '-' . filesize($list) : '';
    $items = $big ? [] : items($id);
    $mine = $server['owner'] === $session['user'];
    $servers[] = [
        'id' => $id,
        'kind' => isset($server['kind']) ? $server['kind'] : 'jellyfin',
        'name' => $server['name'],
        'owner' => $server['owner'],
        'mine' => $mine,
        'error' => '',
        'convert' => $server['convert'],
        'count' => $reading ? $reading['start'] : ($big ? $server['big'] : count($items)),
        'big' => $reading ? 'r' . $reading['shown'] : $version,
        'reading' => (bool) $reading,
        'direct' => $server['direct'],
        // browsers get posters there by themselves
        'pictures' => straight_pictures($server) ? $server['address'] : '',
        'waiting' => !empty($server['waiting']),
        'address' => $mine ? $server['address'] : '',
        'access' => $mine ? $server['access'] : '',
        'people' => $mine ? $server['people'] : [],
        'streams' => $mine && isset($server['streams']) ? $server['streams'] : 0,
        'transcodes' => $mine && isset($server['transcodes']) ? $server['transcodes'] : 0,
    ];
    foreach ($items as $item) {
        $files[] = plain_item($item);
    }
}
$mark = md5(json_encode([$servers, $files]));
if (isset($_GET['have']) && $_GET['have'] === $mark) {
    http_response_code(204);
    exit();
}
echo json_encode(['servers' => $servers, 'items' => $files, 'mark' => $mark]);
