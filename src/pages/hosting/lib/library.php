<?php
// other servers that may be watched without the media server
require_once __DIR__ . '/auth.php';

function uploaded()
{
    return require dirname(__DIR__) . '/private/jellyfin.php';
}

// added here while the media server was off, it takes them over later
function added()
{
    $found = [];
    foreach (glob(dirname(__DIR__) . '/private/added-*.php') as $file) {
        $server = require $file;
        if (account($server['owner'])) {
            $found[$server['id']] = $server + ['waiting' => true, 'change' => $server['id']];
        }
    }
    return $found;
}

// a change made here counts until the media server has taken it over
function current_jellyfins()
{
    return array_filter(added() + uploaded(), function ($server) {
        return empty($server['removed']) && account($server['owner']);
    });
}

$jellyfins = current_jellyfins();

function may_watch($server, $user)
{
    return $server['owner'] === $user ||
        $server['access'] === 'all' ||
        ($server['access'] === 'some' && in_array($user, $server['people'], true));
}

function items($id)
{
    global $jellyfins;
    $name = empty($jellyfins[$id]['waiting']) ? 'jellyfin' : 'items';
    $file = dirname(__DIR__) . "/private/$name-$id.php";
    return (is_file($file) ? require $file : []) + opened($id);
}

// the videos of titles that were opened here, only a big library has them
function opened($id)
{
    $file = dirname(__DIR__) . "/private/opened-$id.php";
    return is_file($file) ? require $file : [];
}

// all titles of a library that is too big to have every file here, see big.py of Other Servers
function titles_file($id)
{
    global $jellyfins;
    $name = empty($jellyfins[$id]['waiting']) ? 'jellyfin' : 'items';
    return dirname(__DIR__) . "/private/$name-$id-titles.php";
}

function songs($id)
{
    global $jellyfins;
    $name = empty($jellyfins[$id]['waiting']) ? "jellyfin-$id-songs" : "items-$id-songs";
    $file = dirname(__DIR__) . "/private/$name.php";
    return is_file($file) ? require $file : [];
}

function find_item($code, $user)
{
    global $jellyfins;
    foreach ($jellyfins as $id => $server) {
        if (may_watch($server, $user)) {
            $items = items($id);
            if (isset($items[$code])) {
                return [$id, $items[$code]];
            }
        }
    }
    return null;
}

function find_song($code, $user)
{
    global $jellyfins;
    foreach ($jellyfins as $id => $server) {
        foreach (may_watch($server, $user) ? songs($id) : [] as $song) {
            if ($song['id'] === $code) {
                return [$id, $song];
            }
        }
    }
    return null;
}

function get($data, $key, $other = null)
{
    return isset($data[$key]) ? $data[$key] : $other;
}

class Problem extends Exception
{
}

function public_ip($host)
{
    // nobody gets to look around inside the hosting's own network
    $flags = FILTER_FLAG_IPV4 | FILTER_FLAG_NO_PRIV_RANGE | FILTER_FLAG_NO_RES_RANGE;
    $ip = gethostbyname($host);
    if (!filter_var($ip, FILTER_VALIDATE_IP)) {
        throw new Problem('This server was not found. Check the address.');
    }
    if (!filter_var($ip, FILTER_VALIDATE_IP, $flags) || preg_match('/^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./', $ip)) {
        throw new Problem('Use an address that works from outside, not a home network address');
    }
    return $ip;
}

function only_outside($address)
{
    $parts = parse_url($address);
    $port = isset($parts['port']) ? $parts['port'] : ($parts['scheme'] === 'https' ? 443 : 80);
    return [
        CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        CURLOPT_RESOLVE => ["{$parts['host']}:$port:" . public_ip($parts['host'])],
    ];
}

// asks which servers are there, and remembers the answers for a moment
function who_answers($urls)
{
    $folder = dirname(__DIR__) . '/private/cache';
    if (!is_dir($folder)) {
        mkdir($folder, 0700);
    }
    $found = [];
    $asked = [];
    $all = curl_multi_init();
    foreach (array_unique($urls) as $url) {
        $file = $folder . '/up-' . hash('sha256', $url);
        if (is_file($file) && filemtime($file) > time() - 20) {
            $found[$url] = file_get_contents($file) === '1';
            continue;
        }
        try {
            $options = only_outside($url);
        } catch (Problem $error) {
            $found[$url] = false;
            continue;
        }
        $asked[$url] = curl_init($url);
        curl_setopt_array($asked[$url], $options + [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 4]);
        curl_multi_add_handle($all, $asked[$url]);
    }
    do {
        curl_multi_exec($all, $running);
        curl_multi_select($all, 0.2);
    } while ($running);
    foreach ($asked as $url => $request) {
        $code = curl_getinfo($request, CURLINFO_HTTP_CODE);
        $found[$url] = $code >= 200 && $code < 300;
        file_put_contents($folder . '/up-' . hash('sha256', $url), $found[$url] ? '1' : '0', LOCK_EX);
    }
    return $found;
}

function answers($url)
{
    return who_answers([$url])[$url];
}

function play_link($id, $item, $user)
{
    $until = time() + 7 * 86400;
    $song = isset($item['artist']);
    $code = $song ? $item['id'] : $item['url'];
    $signature = link_signature($until, $id, $code, $user);
    return "/play/$until.$signature.$id.$code." . tag($user) . ($song ? '/song.mp3' : "/video.{$item['link']}");
}

function link_signature($until, $id, $code, $user)
{
    $account = account($user);
    return $account ? substr(sign("play.$until.$id.$code.{$account['mark']}.$user"), 0, 32) : '';
}
