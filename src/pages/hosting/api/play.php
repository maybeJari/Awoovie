<?php
// Sends a player to the server that has the video. Nothing is streamed through here.
require dirname(__DIR__) . '/lib/client.php';
require dirname(__DIR__) . '/lib/room.php';
header('Access-Control-Allow-Origin: *');
// a server that does not answer, or that can't play this
set_exception_handler(function () {
    http_response_code(502);
});
$parts = explode('.', isset($_GET['key']) ? (string) $_GET['key'] : '', 5);
$file = isset($_GET['file']) ? (string) $_GET['file'] : '';
if (count($parts) !== 5) {
    http_response_code(404);
    exit();
}
list($until, $signature, $id, $code, $tag) = $parts;
$user = user_of($tag);
$wanted = link_signature($until, $id, $code, $user);
$server = isset($jellyfins[$id]) ? $jellyfins[$id] : null;
if (!$wanted || !hash_equals($wanted, $signature) || $until < time() || !$server || !may_watch($server, $user)) {
    http_response_code(403);
    exit();
}
if ($file === 'song.mp3') {
    foreach (songs($id) as $song) {
        if ($song['id'] === $code) {
            header("Location: {$song['url']}", true, 302);
            exit();
        }
    }
}
$items = items($id);
if (!isset($items[$code])) {
    http_response_code(404);
    exit();
}
$item = $items[$code];
$remote = $item['remote'];
$silo = get($server, 'kind') === 'silo';
$video = $server['address'] . '/Videos/' . rawurlencode($remote['item']);
// the website says which of its pages plays it, and goes on to say so. Others are known by their address
$page = isset($_GET['page']) && preg_match('/^\w{1,20}$/D', (string) $_GET['page']) ? $_GET['page'] : '';
$player = $page ?: substr(sign('player.' . $_SERVER['REMOTE_ADDR']), 0, 16);
$take = function ($kind) use ($id, $server, $code, $player, $page, $item) {
    return take_room($server + ['id' => $id], $kind, $code, $player, $page, $item['length']);
};
if (preg_match('/^(\d{1,4})\.srt$/', $file, $m)) {
    $media = rawurlencode($remote['media']);
    $query = $silo ? '?' . http_build_query(['PlaySessionId' => silo_play($server, $remote, false)['PlaySessionId']]) : '';
    header("Location: $video/$media/Subtitles/{$m[1]}/0/Stream.srt$query", true, 302);
} elseif ($item['link'] === 'mp4' && ($file !== 'video.m3u8' || $server['direct'] !== 'all')) {
    // the app asks for a playlist when an mp4 has to get other audio or subtitles in the picture
    if (!$take('stream')) {
        http_response_code(503);
        exit();
    }
    $query = ['static' => 'true', 'mediaSourceId' => $remote['media']];
    if ($silo) {
        $query['PlaySessionId'] = silo_play($server, $remote, false)['PlaySessionId'];
    }
    header("Location: $video/stream.mp4?" . http_build_query($query), true, 302);
} else {
    $only = isset($_GET['only']) ? $_GET['only'] : '';
    $parts = isset($_GET['parts']) && $_GET['parts'] === 'mp4' ? 'mp4' : 'ts';
    // the host may not know a video that was opened here
    $who = converter($server, isset($item['here']) ? 'jellyfin' : $only, $take);
    if (!$who) {
        http_response_code(503);
        exit();
    }
    // the website shows subtitles by itself, other players can't
    $burn = $page ? null : get($remote, 'burn');
    $list = $who !== 'host' && $silo ? silo_playlist($server, $remote, $parts, $burn) : '';
    header('Content-Type: application/vnd.apple.mpegurl');
    if ($list) {
        exit($list);
    }
    echo "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8192000\n";
    echo $who === 'host' ? host_address($code, $user) : jellyfin_address($server, $video, $remote, $parts, $burn);
    echo "\n";
}

// the owner of the server chooses who converts, and who is tried first. Empty when nobody has room
function converter($server, $only, $take)
{
    global $site;
    $orders = [
        'host_first' => ['host', 'jellyfin'],
        'jellyfin_first' => ['jellyfin', 'host'],
        'jellyfin' => ['jellyfin'],
    ];
    $order = $orders[$server['convert']];
    if ($only && in_array($only, $order, true)) {
        $order = [$only];
    }
    foreach ($order as $n => $who) {
        $check = $who === 'host' ? "{$site['home']}/stream/ready" : "{$server['address']}/System/Info/Public";
        $last = $n === count($order) - 1;
        // the host counts what goes through it by itself
        if (($last || answers($check)) && ($who === 'host' || $take('transcode'))) {
            return $who;
        }
    }
    return '';
}

function host_address($code, $user)
{
    global $site;
    $until = time() + 7 * 86400;
    $signature = sign("stream.$until.$code." . account($user)['mark'] . ".$user");
    return "{$site['home']}/stream/$until.$signature." . tag($user) . "/$code/index.m3u8?only=host";
}

function jellyfin_address($server, $video, $remote, $parts, $burn = null)
{
    $play = bin2hex(random_bytes(16));
    // null leaves it out
    $query = http_build_query([
        'MediaSourceId' => $remote['media'],
        'DeviceId' => $play,
        'PlaySessionId' => $play,
        'VideoCodec' => 'h264',
        'AudioCodec' => 'aac',
        'VideoBitrate' => 8000000,
        'AudioBitrate' => 192000,
        'MaxWidth' => 1920,
        'TranscodingMaxAudioChannels' => 2,
        'SegmentContainer' => $parts,
        'h264-profile' => 'high,main,baseline',
        'h264-level' => 42,
        'h264-videobitdepth' => 8,
        'ApiKey' => $server['token'],
        'AudioStreamIndex' => get($remote, 'sound'),
        'SubtitleStreamIndex' => $burn,
        'SubtitleMethod' => $burn === null ? null : 'Encode',
    ]);
    return "$video/main.m3u8?$query";
}
