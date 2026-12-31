<?php
// Posters, covers and subtitles of other servers while the media server is off. They come through here,
// so looking around does not show anyone where those are.
require dirname(__DIR__) . '/lib/library.php';

function pass_on($address, $picture, $token = '')
{
    $type = '';
    $body = '';
    $request = curl_init($address);
    curl_setopt_array($request, only_outside($address) + [
        CURLOPT_CONNECTTIMEOUT => 8,
        // subtitles inside a big file take a while the first time
        CURLOPT_TIMEOUT => $picture ? 20 : 60,
        CURLOPT_HTTPHEADER => $token ? ["Authorization: MediaBrowser Token=\"$token\""] : [],
        CURLOPT_WRITEFUNCTION => function ($request, $piece) use (&$body) {
            $body .= $piece;
            return strlen($body) > 8000000 ? 0 : strlen($piece);
        },
    ]);
    $ok = curl_exec($request) && curl_getinfo($request, CURLINFO_HTTP_CODE) === 200;
    $type = strtolower((string) curl_getinfo($request, CURLINFO_CONTENT_TYPE));
    if (!$ok || ($picture && !preg_match('#^image/(jpeg|png|webp|gif|avif)#', $type, $m))) {
        http_response_code(404);
        exit();
    }
    header('Content-Type: ' . ($picture ? $m[0] : 'text/plain; charset=utf-8'));
    header('Cache-Control: private, max-age=' . ($picture ? 86400 : 600));
    header('Content-Length: ' . strlen($body));
    echo $body;
    exit();
}

// the poster of a title that nobody has opened yet
function send_art($id, $title, $user)
{
    global $jellyfins;
    $server = isset($jellyfins[$id]) ? $jellyfins[$id] : null;
    if (!$server || !may_watch($server, $user) || $server['direct'] === 'off' || !preg_match('/^[\w-]{1,80}$/D', $title)) {
        http_response_code(404);
        exit();
    }
    pass_on("{$server['address']}/Items/$title/Images/Primary?maxWidth=500&quality=85", true);
}

function send_file($code, $what, $user)
{
    global $jellyfins;
    $song = in_array($what, ['song', 'cover'], true);
    $found = $song ? find_song($code, $user) : find_item($code, $user);
    if (!$found) {
        http_response_code(404);
        exit();
    }
    $item = $found[1];
    if ($what === 'song') {
        // too big to go through here
        header("Location: {$item['url']}", true, 302);
        exit();
    }
    if ($what === 'cover' || $what === 'poster') {
        pass_on($item[$what], true);
    }
    foreach ($item['subs'] as $sub) {
        if ((string) $sub['number'] === $what) {
            // only a Silo wants its key for them
            $server = $jellyfins[$found[0]];
            pass_on($sub['url'], false, isset($server['kind']) && $server['kind'] === 'silo' ? $server['token'] : '');
        }
    }
    http_response_code(404);
}

if (basename($_SERVER['SCRIPT_FILENAME']) === 'file.php') {
    $session = session();
    if (!$session) {
        http_response_code(401);
        exit();
    }
    $ask = array_map('strval', array_filter($_GET, 'is_scalar')) + ['id' => '', 'what' => 'poster', 'art' => ''];
    if ($ask['art']) {
        send_art($ask['id'], $ask['art'], $session['user']);
    }
    send_file($ask['id'], $ask['what'], $session['user']);
}
