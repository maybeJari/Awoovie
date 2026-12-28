<?php
// Posters, covers and subtitles of a Jellyfin while the media server is off. They come through here,
// so looking around does not show anyone where that Jellyfin is.
require dirname(__DIR__) . '/lib/library.php';

function pass_on($address, $picture)
{
    $type = '';
    $body = '';
    $request = curl_init($address);
    curl_setopt_array($request, only_outside($address) + [
        CURLOPT_CONNECTTIMEOUT => 8,
        CURLOPT_TIMEOUT => 20,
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

function send_file($code, $what, $user)
{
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
            pass_on($sub['url'], false);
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
    $ask = array_map('strval', array_filter($_GET, 'is_scalar')) + ['id' => '', 'what' => 'poster'];
    send_file($ask['id'], $ask['what'], $session['user']);
}
