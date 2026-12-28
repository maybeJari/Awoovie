<?php
// The External tab while the media server is off. Asks one source at a time.
require dirname(__DIR__) . '/lib/auth.php';
require dirname(__DIR__) . '/lib/sources.php';
header('Content-Type: application/json');

function fetch_json($url, $params = [], $timeout = 12)
{
    foreach ($params as $i => $pair) {
        $params[$i] = urlencode($pair[0]) . '=' . urlencode($pair[1]);
    }
    $url .= $params ? '?' . implode('&', $params) : '';
    $folder = dirname(__DIR__) . '/private/cache';
    $file = $folder . '/' . hash('sha256', $url) . '.json';
    if (is_file($file) && filemtime($file) > time() - 3600) {
        return json_decode(file_get_contents($file), true);
    }
    $request = curl_init($url);
    curl_setopt_array($request, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_PROTOCOLS => CURLPROTO_HTTPS,
        CURLOPT_REDIR_PROTOCOLS => CURLPROTO_HTTPS,
        CURLOPT_MAXREDIRS => 4,
        CURLOPT_TIMEOUT => $timeout,
        CURLOPT_ENCODING => '',
        CURLOPT_USERAGENT => 'Awoovie (personal media library)',
        CURLOPT_HTTPHEADER => ['Accept: application/json'],
    ]);
    $text = curl_exec($request);
    $data = curl_getinfo($request, CURLINFO_HTTP_CODE) === 200 ? json_decode((string) $text, true) : null;
    if (!is_array($data)) {
        throw new RuntimeException('no answer');
    }
    if (!is_dir($folder)) {
        mkdir($folder, 0700);
    }
    foreach (glob($folder . '/*') as $old) {
        if (filemtime($old) < time() - 3600) {
            unlink($old);
        }
    }
    file_put_contents($file, $text, LOCK_EX);
    return $data;
}

function answer($code, $data)
{
    http_response_code($code);
    exit(json_encode($data));
}

if (!session()) {
    answer(401, ['error' => 'Sign in again']);
}
if (!$site['external']) {
    answer(404, ['error' => 'The external tab is turned off']);
}
$ask = array_map('strval', array_filter($_GET, 'is_scalar')) + ['source' => '', 'q' => '', 'kind' => ''];
if (!isset(sources()[$ask['source']])) {
    answer(404, ['error' => 'Unknown source']);
}
try {
    if (isset($ask['id'])) {
        answer(200, external_item($ask['source'], $ask['id']));
    }
    $cursor = isset($ask['next']) ? json_decode($ask['next'], true) : null;
    answer(200, external_search($ask['source'], mb_substr($ask['q'], 0, 60), $ask['kind'], $cursor));
} catch (InvalidArgumentException $error) {
    answer(404, ['error' => $error->getMessage()]);
} catch (Throwable $error) {
    answer(500, ['error' => 'This source is not answering right now. Try again in a moment.']);
}
