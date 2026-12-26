<?php
// what the Jellyfin tab shows while the media server is off
require_once dirname(__DIR__) . '/lib/library.php';
header('Content-Type: application/json');

function file_link($code, $what)
{
    global $site;
    return "{$site['address']}/api/file.php?" . http_build_query(['id' => $code, 'what' => $what]);
}

$session = session();
if (!$session) {
    http_response_code(401);
    exit('{}');
}
if (isset($_GET['music'])) {
    $found = ['servers' => [], 'songs' => []];
    foreach ($jellyfins as $id => $server) {
        $songs = may_watch($server, $session['user']) ? songs($id) : [];
        if ($songs) {
            $found['servers'][] = ['id' => $id, 'name' => $server['name'], 'owner' => $server['owner']];
            foreach ($songs as $song) {
                $song['url'] = file_link($song['id'], 'song');
                $song['cover'] = $song['cover'] ? file_link($song['id'], 'cover') : null;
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
foreach ($jellyfins as $id => $server) {
    if (!may_watch($server, $session['user'])) {
        continue;
    }
    $items = items($id);
    $mine = $server['owner'] === $session['user'];
    $servers[] = [
        'id' => $id,
        'name' => $server['name'],
        'owner' => $server['owner'],
        'mine' => $mine,
        'error' => '',
        'convert' => $server['convert'],
        'count' => count($items),
        'direct' => $server['direct'],
        'waiting' => !empty($server['waiting']),
        'address' => $mine ? $server['address'] : '',
        'access' => $mine ? $server['access'] : '',
        'people' => $mine ? $server['people'] : [],
    ];
    foreach ($items as $item) {
        unset($item['remote']);
        $item['poster'] = file_link($item['url'], 'poster');
        foreach ($item['subs'] as $n => $sub) {
            $item['subs'][$n]['url'] = file_link($item['url'], $sub['number']);
        }
        $files[] = $item;
    }
}
$mark = md5(json_encode([$servers, $files]));
if (isset($_GET['have']) && $_GET['have'] === $mark) {
    http_response_code(204);
    exit();
}
echo json_encode(['servers' => $servers, 'items' => $files, 'mark' => $mark]);
