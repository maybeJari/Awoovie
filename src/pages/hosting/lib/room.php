<?php
// How much may play from a server at the same time, for owners who set a limit. The media server counts
// everything while it is on, see room.py of Other Servers. This counts while it is off.
const PAGE_STAYS = 75;

function take_room($server, $kind, $code, $player, $page, $length)
{
    if (!get($server, 'streams') && !get($server, 'transcodes')) {
        return true;
    }
    $answer = host_room($server['id'], $code, $kind, $player, $page);
    if ($answer !== null) {
        return $answer;
    }
    $lasts = $page ? PAGE_STAYS : ($length ?: 10800) + 60;
    return change_room($server['id'], function (&$playing) use ($server, $kind, $code, $player, $page, $lasts) {
        // the same player doesn't count twice, not even when it goes on to another video
        unset($playing[$player]);
        $converting = array_filter($playing, function ($one) {
            return $one['kind'] === 'transcode';
        });
        $full = get($server, 'streams') && count($playing) >= $server['streams'];
        $busy = $kind === 'transcode' && get($server, 'transcodes') && count($converting) >= $server['transcodes'];
        if ($full || $busy) {
            return false;
        }
        $playing[$player] = ['kind' => $kind, 'code' => $code, 'page' => (bool) $page, 'until' => time() + $lasts];
        return true;
    });
}

function stay_in_room($id, $code, $page)
{
    change_room($id, function (&$playing) use ($code, $page) {
        if (isset($playing[$page]) && $playing[$page]['page'] && $playing[$page]['code'] === $code) {
            $playing[$page]['until'] = time() + PAGE_STAYS;
        }
    });
}

function room_is_full($server, $id)
{
    return change_room($id, function (&$playing) use ($server) {
        $converting = array_filter($playing, function ($one) {
            return $one['kind'] === 'transcode';
        });
        return (get($server, 'streams') && count($playing) >= $server['streams']) ||
            ($server['convert'] === 'jellyfin' &&
                get($server, 'transcodes') &&
                count($converting) >= $server['transcodes']);
    });
}

// one at a time, two players can ask at the same moment
function change_room($id, $change)
{
    $folder = dirname(__DIR__) . '/private/cache';
    if (!is_dir($folder)) {
        @mkdir($folder, 0700);
    }
    $file = fopen("$folder/room-$id.json", 'c+');
    flock($file, LOCK_EX);
    $playing = array_filter(json_decode(stream_get_contents($file), true) ?: [], function ($one) {
        return $one['until'] >= time();
    });
    $answer = $change($playing);
    ftruncate($file, 0);
    rewind($file);
    fwrite($file, json_encode($playing));
    fclose($file);
    return $answer;
}

// null when the media server is off
function host_room($id, $code, $kind, $player, $page)
{
    global $site;
    $values = [
        'server' => $id,
        'code' => $code,
        'kind' => $kind,
        'player' => $player,
        'page' => $page,
        'until' => (string) (time() + 60),
    ];
    $values['key'] = sign('room.' . implode('.', $values));
    $request = curl_init("{$site['home']}/other-servers/room?" . http_build_query($values));
    curl_setopt_array($request, [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 4]);
    $answer = json_decode((string) curl_exec($request), true);
    return curl_getinfo($request, CURLINFO_HTTP_CODE) === 200 && isset($answer['room']) ? $answer['room'] : null;
}
