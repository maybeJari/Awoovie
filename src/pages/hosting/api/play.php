<?php
// Sends a player to the Jellyfin that has the video. Nothing is streamed through here.
require dirname(__DIR__) . '/lib/library.php';
header('Access-Control-Allow-Origin: *');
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
$remote = $items[$code]['remote'];
$video = $server['address'] . '/Videos/' . rawurlencode($remote['item']);
if (preg_match('/^(\d{1,4})\.srt$/', $file, $m)) {
    $media = rawurlencode($remote['media']);
    header("Location: $video/$media/Subtitles/{$m[1]}/0/Stream.srt", true, 302);
} elseif ($items[$code]['link'] === 'mp4') {
    $query = http_build_query(['static' => 'true', 'mediaSourceId' => $remote['media']]);
    header("Location: $video/stream.mp4?$query", true, 302);
} else {
    $only = isset($_GET['only']) ? $_GET['only'] : '';
    $parts = isset($_GET['parts']) && $_GET['parts'] === 'mp4' ? 'mp4' : 'ts';
    header('Content-Type: application/vnd.apple.mpegurl');
    echo "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8192000\n";
    echo converter($server, $only, $code, $user) === 'host'
        ? host_address($code, $user)
        : jellyfin_address($server, $video, $remote, $parts);
    echo "\n";
}

// the owner of the Jellyfin chooses who converts, and who is tried first
function converter($server, $only, $code, $user)
{
    global $site;
    $orders = [
        'host_first' => ['host', 'jellyfin'],
        'jellyfin_first' => ['jellyfin', 'host'],
        'jellyfin' => ['jellyfin'],
    ];
    $order = $orders[$server['convert']];
    if ($only && in_array($only, $order, true)) {
        return $only;
    }
    if (count($order) === 1) {
        return $order[0];
    }
    $check = $order[0] === 'host' ? "{$site['home']}/stream/ready" : "{$server['address']}/System/Info/Public";
    return answers($check) ? $order[0] : $order[1];
}

function host_address($code, $user)
{
    global $site;
    $until = time() + 7 * 86400;
    $signature = sign("stream.$until.$code." . account($user)['mark'] . ".$user");
    return "{$site['home']}/stream/$until.$signature." . tag($user) . "/$code/index.m3u8?only=host";
}

function jellyfin_address($server, $video, $remote, $parts)
{
    $play = bin2hex(random_bytes(16));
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
    ]);
    return "$video/main.m3u8?$query";
}
