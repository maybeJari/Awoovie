<?php
// Signs in to a Jellyfin and reads its library, for ones added while the media server is off.
// The app has the same in jellyfin.py.
require __DIR__ . '/library.php';
$names = require dirname(__DIR__) . '/private/names.php';

function clean_address($text)
{
    $text = rtrim(trim($text), '/');
    if (!preg_match('#^https?://#i', $text)) {
        $text = 'https://' . $text;
    }
    $parts = parse_url($text);
    if (!$parts || empty($parts['host']) || isset($parts['user'])) {
        throw new Problem('That does not look like a Jellyfin address');
    }
    // people often copy the address of the page they are on
    $path = rtrim(preg_replace('#/web(/.*)?$#', '', isset($parts['path']) ? $parts['path'] : ''), '/');
    $port = isset($parts['port']) ? ':' . $parts['port'] : '';
    return strtolower($parts['scheme']) . '://' . strtolower($parts['host']) . $port . $path;
}

function ask_jellyfin($address, $path, $token = '', $body = null)
{
    $login = 'MediaBrowser Client="Awoovie", Device="Awoovie", Version="1.0"';
    $login .= ', DeviceId="' . substr(sha1($address), 0, 16) . '"' . ($token ? ", Token=\"$token\"" : '');
    $request = curl_init($address . $path);
    curl_setopt_array($request, only_outside($address) + [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CONNECTTIMEOUT => 10,
        CURLOPT_TIMEOUT => 25,
        CURLOPT_ENCODING => '',
        CURLOPT_HTTPHEADER => ["Authorization: $login", 'Content-Type: application/json'],
    ]);
    if ($body !== null) {
        curl_setopt($request, CURLOPT_POSTFIELDS, json_encode($body));
    }
    $text = curl_exec($request);
    $code = curl_getinfo($request, CURLINFO_HTTP_CODE);
    if ($text === false) {
        $bad = curl_errno($request) === 60;
        throw new Problem(
            $bad ? 'This Jellyfin has no valid https certificate' : 'This Jellyfin is not answering this website',
        );
    }
    if ($code === 401) {
        throw new Problem('Wrong Jellyfin username or password');
    }
    if ($code >= 300 && $code < 400) {
        throw new Problem('This address sends visitors to another one. Use the final address.');
    }
    if ($code === 204) {
        return [];
    }
    $data = $code === 200 ? json_decode($text, true) : null;
    if (!is_array($data)) {
        throw new Problem('No Jellyfin found at this address');
    }
    return $data;
}

function get($data, $key, $other = null)
{
    return isset($data[$key]) ? $data[$key] : $other;
}

function lang_code($value)
{
    global $names;
    $value = strtolower((string) $value);
    if (isset($names['langs'][$value])) {
        return $names['langs'][$value];
    }
    return preg_match('/^[a-z]{2,3}$/D', $value) ? $value : 'und';
}

function resolution($w, $h)
{
    foreach ([['2160p', 3800, 2100], ['1440p', 2500, 1400], ['1080p', 1900, 1060], ['720p', 1260, 700]] as $size) {
        if ($w >= $size[1] || $h >= $size[2]) {
            return $size[0];
        }
    }
    return $h >= 570 ? '576p' : ($h >= 470 ? '480p' : $h . 'p');
}

function convert_item($server, $item)
{
    global $names;
    $source = get(get($item, 'MediaSources', []), 0);
    $streams = get($source, 'MediaStreams', []);
    $video = null;
    $sounds = [];
    $texts = [];
    foreach ($streams as $s) {
        $type = get($s, 'Type');
        if ($type === 'Video' && !$video) {
            $video = $s;
        } elseif ($type === 'Audio') {
            $sounds[] = $s;
        } elseif ($type === 'Subtitle' && get($s, 'IsTextSubtitleStream')) {
            $texts[] = $s;
        }
    }
    if (!$source || !$video || get($item, 'LocationType') === 'Virtual') {
        return null;
    }
    $audio = get($sounds, 0, []);
    foreach ($sounds as $s) {
        if (get($s, 'Index') === get($source, 'DefaultAudioStreamIndex', -1)) {
            $audio = $s;
        }
    }
    $sound = strtolower(get($audio, 'Codec', ''));
    $picture = strtolower(get($video, 'Codec', ''));
    $container = strtolower(get($source, 'Container', ''));
    $ending = strpos($container, 'mp4') !== false ? '.mp4' : '.' . explode(',', $container)[0];
    $ten = get($video, 'BitDepth', 8) > 8 || strpos(get($video, 'PixelFormat', ''), '10') !== false;
    $plain = $ending === '.mp4' && $picture === 'h264' && !$ten && in_array($sound, ['aac', 'mp3', ''], true);
    if (!$plain && $server['direct'] !== 'all') {
        return null;
    }
    $episode = $item['Type'] === 'Episode';
    $title = get($item, $episode ? 'SeriesName' : 'Name') ?: 'Untitled';
    $code = substr(sha1("{$server['id']}/{$item['Id']}"), 0, 16);
    $media = get($source, 'Id', $item['Id']);
    $image = $episode ? get($item, 'SeriesId', $item['Id']) : $item['Id'];
    $subs = [];
    $counts = [];
    foreach ($texts as $s) {
        $label = strtoupper(lang_code(get($s, 'Language'))) . (get($s, 'IsForced') ? ' forced' : '');
        $counts[$label] = get($counts, $label, 0) + 1;
        $subs[] = [
            'label' => $label . ($counts[$label] > 1 ? ' ' . $counts[$label] : ''),
            'number' => $s['Index'],
            'url' => "{$server['address']}/Videos/{$item['Id']}/$media/Subtitles/{$s['Index']}/0/Stream.srt",
        ];
    }
    $label = [resolution((int) get($video, 'Width'), (int) get($video, 'Height'))];
    foreach ([$picture, $sound] as $codec) {
        $label[] = get($names['codecs'], $codec, $codec);
    }
    $size = get($source, 'Size', 0);
    return [
        'title' => $title,
        'year' => $episode ? null : get($item, 'ProductionYear'),
        'season' => $episode ? get($item, 'ParentIndexNumber', 1) : null,
        'episode' => $episode ? get($item, 'IndexNumber') : null,
        'file' => "jellyfin/$code",
        'name' => get($item, 'Name') ?: $title,
        'url' => $code,
        'server' => $server['id'],
        'converted' => false,
        'anime' => false,
        'subs' => $subs,
        'burned' => false,
        'size' => $size,
        'length' => intdiv((int) (get($source, 'RunTimeTicks') ?: get($item, 'RunTimeTicks', 0)), 10000000),
        'added' => max(0, (int) strtotime(get($item, 'DateCreated', '1970-01-01'))),
        'download' => null,
        'poster' => "{$server['address']}/Items/$image/Images/Primary?maxWidth=500&quality=85",
        'key' => "{$server['id']}|" . ($episode ? (get($item, 'SeriesId') ?: $title) : $item['Id']),
        'source' => [
            'id' => $code,
            'url' => "web/jellyfin/file/$code",
            'type' => $ending,
            'video' => $picture,
            'tenbit' => $ten,
            'audio' => $sound,
            'label' => implode(' ', array_filter($label)),
            'bytes' => $size,
        ],
        'remote' => ['item' => $item['Id'], 'media' => $media, 'image' => $image],
        'link' => $plain ? 'mp4' : 'm3u8',
    ];
}

function read_items($server, $user, $kinds, $fields)
{
    $found = [];
    for ($start = 0; ; $start += 500) {
        $query = http_build_query([
            'userId' => $user,
            'recursive' => 'true',
            'includeItemTypes' => $kinds,
            'fields' => $fields,
            'startIndex' => $start,
            'limit' => 500,
        ]);
        $page = get(ask_jellyfin($server['address'], "/Items?$query", $server['token']), 'Items', []);
        $found = array_merge($found, $page);
        if (count($page) < 500 || $start >= 100000) {
            return $found;
        }
    }
}

function read_library($server, $user)
{
    $items = [];
    $anime = anime_ids($server, $user);
    foreach (read_items($server, $user, 'Movie,Episode', 'MediaSources,DateCreated') as $raw) {
        $item = convert_item($server, $raw);
        if ($item) {
            $item['anime'] = isset($anime[$item['remote']['image']]);
            $items[$item['url']] = $item;
        }
    }
    return $items;
}

function read_songs($server, $user)
{
    $songs = [];
    foreach (read_items($server, $user, 'Audio', 'Container') as $raw) {
        $kinds = explode(',', strtolower((string) get($raw, 'Container', '')));
        $plain = array_intersect($kinds, ['mp3', 'm4a', 'mp4', 'aac', 'flac', 'ogg', 'opus', 'wav']);
        $artists = get($raw, 'Artists', []);
        $album = get($raw, 'AlbumId', '');
        $how = $plain ? 'stream?static=true' : 'stream.mp3?audioCodec=mp3&audioBitRate=192000';
        $songs[] = [
            'id' => substr(sha1("{$server['id']}/{$raw['Id']}"), 0, 16),
            'server' => $server['id'],
            'title' => get($raw, 'Name') ?: 'Untitled',
            'artist' => implode(', ', $artists),
            'band' => get($raw, 'AlbumArtist') ?: ($artists ? $artists[0] : 'Unknown Artist'),
            'album' => get($raw, 'Album') ?: 'Unknown Album',
            'track' => get($raw, 'IndexNumber') ?: 0,
            'disc' => get($raw, 'ParentIndexNumber') ?: 1,
            'year' => get($raw, 'ProductionYear') ?: 0,
            'length' => intdiv(get($raw, 'RunTimeTicks', 0), 10000000),
            'url' => "{$server['address']}/Audio/" . rawurlencode($raw['Id']) . "/$how",
            'cover' => $album ? "{$server['address']}/Items/$album/Images/Primary?maxWidth=420" : null,
        ];
    }
    return $songs;
}

// ids of the movies and series it knows as anime, by genre, tag or the name of the library
function anime_ids($server, $user)
{
    $found = [];
    try {
        $wanted = [['genres' => 'Anime'], ['tags' => 'anime']];
        foreach (get(ask_jellyfin($server['address'], "/Users/$user/Views", $server['token']), 'Items', []) as $view) {
            if (stripos(get($view, 'Name', ''), 'anime') !== false) {
                $wanted[] = ['parentId' => $view['Id']];
            }
        }
        foreach ($wanted as $query) {
            $query += ['userId' => $user, 'recursive' => 'true', 'includeItemTypes' => 'Movie,Series'];
            $path = '/Items?' . http_build_query($query);
            $page = get(ask_jellyfin($server['address'], $path, $server['token']), 'Items', []);
            $found += array_flip(array_column($page, 'Id'));
        }
    } catch (Problem $error) {
        // they show up as normal movies and series then
    }
    return $found;
}

function who_can_watch($owner, $access, $people)
{
    if (!in_array($access, ['me', 'all', 'some'], true)) {
        throw new Problem('Choose who can watch');
    }
    $list = array_filter(preg_split('/[\s,;]+/', strtolower($people)));
    $list = array_values(array_unique(array_diff($list, [$owner])));
    if ($access !== 'some') {
        return ['access' => $access, 'people' => []];
    }
    if (!$list) {
        throw new Problem('Type at least one username');
    }
    foreach ($list as $name) {
        if (!account($name)) {
            throw new Problem("There is no account called $name");
        }
    }
    sort($list);
    return ['access' => $access, 'people' => $list];
}

function forget_added($id)
{
    foreach (["added-$id", "items-$id", "items-$id-songs"] as $name) {
        @unlink(dirname(__DIR__) . "/private/$name.php");
    }
}
