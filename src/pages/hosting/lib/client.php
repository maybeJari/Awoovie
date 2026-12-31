<?php
// Signs in to a Jellyfin or Silo and reads its library, for ones added while the media server is off.
// The app has the same in plugin.py of Other Servers.
require_once __DIR__ . '/library.php';
$names = require dirname(__DIR__) . '/private/names.php';

class WrongLogin extends Problem
{
}

function clean_address($text)
{
    $text = rtrim(trim($text), '/');
    if (!preg_match('#^https?://#i', $text)) {
        $text = 'https://' . $text;
    }
    $parts = parse_url($text);
    if (!$parts || empty($parts['host']) || isset($parts['user'])) {
        throw new Problem('That does not look like the address of a server');
    }
    // people often copy the address of the page they are on
    $path = rtrim(preg_replace('#/web(/.*)?$#', '', isset($parts['path']) ? $parts['path'] : ''), '/');
    $port = isset($parts['port']) ? ':' . $parts['port'] : '';
    return strtolower($parts['scheme']) . '://' . strtolower($parts['host']) . $port . $path;
}

// a token that starts with Bearer is one for the own side of a Silo
function ask_jellyfin($address, $path, $token = '', $body = null)
{
    $login = 'MediaBrowser Client="Awoovie", Device="Awoovie", Version="1.0"';
    $login .= ', DeviceId="' . substr(sha1($address), 0, 16) . '"' . ($token ? ", Token=\"$token\"" : '');
    if (strpos($token, 'Bearer ') === 0) {
        $login = $token;
    }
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
            $bad ? 'This server has no valid https certificate' : 'This server is not answering this website',
        );
    }
    if ($code === 401) {
        throw new WrongLogin('Wrong username or password');
    }
    if ($code === 403) {
        throw new Problem('This server refused the account. Sign in there once to see why.');
    }
    if ($code === 429) {
        throw new Problem('This server got too many tries. Wait a few minutes.');
    }
    if ($code >= 300 && $code < 400) {
        throw new Problem('This address sends visitors to another one. Use the final address.');
    }
    if ($code === 204) {
        return [];
    }
    $data = $code === 200 ? json_decode($text, true) : null;
    if (!is_array($data)) {
        throw new Problem('No Jellyfin or Silo found at this address');
    }
    return $data;
}

// the address to talk to, and what the server says about itself
function look_at($address, $name, $password)
{
    try {
        return [$address, ask_jellyfin($address, '/System/Info/Public')];
    } catch (Problem $problem) {
        try {
            $silo = ask_jellyfin($address, '/api/v1/health');
        } catch (Problem $error) {
            throw $problem;
        }
        if (!isset($silo['server_name'])) {
            throw $problem;
        }
    }
    return jellyfin_side($address, $silo, $name, $password);
}

// A Silo talks like a Jellyfin only at a second address, and tells which one to people who sign in.
// Only the part before the # is the account, a profile and its pin come after it.
function jellyfin_side($address, $silo, $name, $password)
{
    $before = function ($text) {
        $end = strrpos($text, '#');
        return $end ? substr($text, 0, $end) : $text;
    };
    $login = function ($password) use ($address, $name, $before) {
        $body = ['username' => trim($before($name)), 'password' => $password];
        return ask_jellyfin($address, '/api/v2/auth/login', '', $body)['access_token'];
    };
    try {
        $key = 'Bearer ' . $login($password);
    } catch (WrongLogin $problem) {
        if ($before($password) === $password) {
            throw $problem;
        }
        $key = 'Bearer ' . $login($before($password));
    }
    try {
        $side = ask_jellyfin($address, '/api/v2/compat/connect-info', $key)['jellyfin'];
    } finally {
        try {
            ask_jellyfin($address, '/api/v2/auth/logout', $key, new stdClass());
        } catch (Problem $error) {
            // this sign-in ends by itself too
        }
    }
    if (!$side['enabled']) {
        throw new Problem('The part for Jellyfin apps is turned off on this Silo, and Awoovie needs it');
    }
    if (!trim($side['public_url'])) {
        throw new Problem(
            'This Silo does not say what its address for Jellyfin apps is. Ask its owner and use that one.',
        );
    }
    $other = clean_address($side['public_url']);
    if (strpos($address, 'https:') === 0 && strpos($other, 'https:') !== 0) {
        throw new Problem(
            "The address of this Silo for Jellyfin apps has no https. To use it anyway, type $other",
        );
    }
    try {
        $info = ask_jellyfin($other, '/System/Info/Public');
    } catch (Problem $problem) {
        throw new Problem("This Silo sends Jellyfin apps to $other, but: " . $problem->getMessage());
    }
    if (isset($silo['server_id']) && $silo['server_id'] !== get($info, 'Id')) {
        throw new Problem("This Silo sends Jellyfin apps to $other, but that is another server");
    }
    return [$other, $info];
}

// Asks a Silo for a video. What it hands out works for this one video and for a day, and has no key in it.
function silo_play($server, $remote, $convert, $parts = 'ts', $burn = null)
{
    $most = $parts === 'mp4' ? 40000000 : 8000000; // browsers do better with a copy of the video
    $limit = function ($property, $value) {
        return [
            'Condition' => 'LessThanEqual',
            'Property' => $property,
            'Value' => (string) $value,
            'IsRequired' => false,
        ];
    };
    $direct = ['Type' => 'Video', 'Container' => 'mp4,m4v,mov', 'VideoCodec' => 'h264', 'AudioCodec' => 'aac,mp3'];
    $video = ['Type' => 'Video', 'VideoCodec' => 'h264', 'AudioCodec' => 'aac', 'Protocol' => 'hls'];
    $kinds = [];
    foreach ($parts === 'mp4' ? ['mp4', 'ts'] : ['ts'] as $kind) {
        $kinds[] = $video + ['Container' => $kind, 'MaxAudioChannels' => '2'];
    }
    $limits = [$limit('VideoBitDepth', 8), $limit('VideoLevel', 42), $limit('Width', 1920)];
    $answer = ask_jellyfin(
        $server['address'],
        '/Items/' . rawurlencode($remote['item']) . '/PlaybackInfo',
        $server['token'],
        [
            'MediaSourceId' => $remote['media'],
            'SubtitleStreamIndex' => $burn === null ? -1 : $burn,
            'AlwaysBurnInSubtitleWhenTranscoding' => $burn !== null,
            'MaxStreamingBitrate' => $most,
            'MaxAudioChannels' => 2,
            'EnableDirectPlay' => !$convert,
            'DeviceProfile' => [
                'Name' => 'Awoovie',
                'MaxStreamingBitrate' => $most,
                'DirectPlayProfiles' => $convert ? [] : [$direct],
                'TranscodingProfiles' => $kinds,
                'CodecProfiles' => [['Type' => 'Video', 'Codec' => 'h264', 'Conditions' => $limits]],
                'SubtitleProfiles' => [['Format' => 'srt', 'Method' => 'External']],
            ],
        ] + ($convert && isset($remote['sound']) ? ['AudioStreamIndex' => $remote['sound']] : []),
    );
    // without one when it can't get the subtitles in the picture, silo_playlist tries again without them
    if (!get($answer, 'PlaySessionId') && $burn === null) {
        throw new Problem('This Silo can\'t play this video');
    }
    return $answer;
}

function silo_playlist($server, $remote, $parts, $burn = null)
{
    $source = get(get(silo_play($server, $remote, true, $parts, $burn), 'MediaSources', []), 0, []);
    $path = get($source, 'TranscodingUrl');
    if (!$path && $burn !== null) {
        // not every video can get subtitles in the picture there, it plays without them then
        return silo_playlist($server, $remote, $parts);
    }
    if (!$path) {
        throw new Problem('This Silo can\'t convert this video');
    }
    $request = curl_init($server['address'] . $path);
    curl_setopt_array($request, only_outside($server['address']) + [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CONNECTTIMEOUT => 10,
        CURLOPT_TIMEOUT => 60,
        CURLOPT_ENCODING => '',
    ]);
    $text = curl_exec($request);
    if (curl_getinfo($request, CURLINFO_HTTP_CODE) !== 200) {
        throw new Problem('This Silo could not convert this video');
    }
    // the addresses in it begin at the server
    $whole = function ($found) use ($server) {
        return preg_match('#^https?://#', $found) ? $found : $server['address'] . '/' . ltrim($found, '/');
    };
    $lines = array_map(function ($line) use ($whole) {
        if ($line !== '' && $line[0] !== '#') {
            return $whole($line);
        }
        return preg_replace_callback('/URI="([^"]+)"/', function ($m) use ($whole) {
            return 'URI="' . $whole($m[1]) . '"';
        }, $line);
    }, preg_split('/\r?\n/', rtrim($text)));
    return implode("\n", $lines) . "\n";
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
    // their numbers and languages, and whether the subtitles are text
    $numbers = function ($s) {
        return [get($s, 'Index'), lang_code(get($s, 'Language')), (bool) get($s, 'IsTextSubtitleStream')];
    };
    $full = array_filter($streams, function ($s) {
        return get($s, 'Type') === 'Subtitle' && !get($s, 'IsForced');
    });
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
        'korean' => is_korean($item),
        'genres' => get($item, 'Genres') ?: [],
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
        'remote' => [
            'item' => $item['Id'],
            'media' => $media,
            'image' => $image,
            'sounds' => array_map($numbers, $sounds),
            'usual' => get($source, 'DefaultAudioStreamIndex'),
            'texts' => array_values(array_map($numbers, $full)),
        ],
        'link' => $plain ? 'mp4' : 'm3u8',
    ];
}

// the audio and subtitles that the settings of the app choose, the same as look_of in plugin.py
function with_look($server, $item)
{
    global $names;
    $kind = $item['anime'] ? 'anime' : ($item['korean'] ? 'korean' : 'other');
    $wanted = get(get($names, 'languages', []), $kind, ['audio' => '', 'subtitles' => '']);
    $remote = $item['remote'];
    $at = null;
    $usual = get($remote['sounds'], 0, [null, 'und']);
    foreach ($remote['sounds'] as $n => $sound) {
        if ($at === null && $sound[1] === $wanted['audio']) {
            $at = $n;
        }
        if ($sound[0] === $remote['usual']) {
            $usual = $sound;
        }
    }
    $spoken = $at === null ? $usual[1] : $wanted['audio'];
    $text = null;
    if ($wanted['subtitles'] && $wanted['subtitles'] !== $spoken) {
        $fits = array_filter($remote['texts'], function ($t) use ($wanted) {
            return in_array($t[1], [$wanted['subtitles'], 'und'], true);
        });
        usort($fits, function ($a, $b) {
            return [$a[1] === 'und', !$a[2], $a[0]] <=> [$b[1] === 'und', !$b[2], $b[0]];
        });
        $text = get($fits, 0);
    }
    $item['spoken'] = $spoken;
    $item['drawn'] = $text ? $wanted['subtitles'] : '';
    $item['source']['other'] = (bool) $at;
    $item['remote']['sound'] = $at === null ? null : $remote['sounds'][$at][0];
    $item['remote']['burn'] = $text ? $text[0] : null;
    if ($at && $server['direct'] === 'all') {
        $item['link'] = 'm3u8';
    }
    return $item;
}

// a title of a big library as it is in its list, by its id there
function title_row($id, $title)
{
    $file = titles_file($id);
    $list = is_file($file) ? fopen($file, 'r') : null;
    $start = '[' . json_encode($title) . ',';
    while ($list && ($line = fgets($list)) !== false) {
        if (strpos($line, $start) === 0) {
            return json_decode($line, true) ?: [];
        }
    }
    return [];
}

// what the window with details shows, from a movie or series
function about_item($raw, $kind)
{
    $series = get($raw, 'Type') === 'Series';
    $rating = get($raw, 'CommunityRating', 0);
    $critics = get($raw, 'CriticRating', 0);
    $ratings = $rating ? [[$kind === 'silo' ? 'IMDb' : 'Rating', number_format($rating, 1)]] : [];
    $text = preg_replace('/<(p|br)\b[^>]*>/i', ' ', get($raw, 'Overview', ''));
    $text = html_entity_decode(strip_tags($text), ENT_QUOTES, 'UTF-8');
    return [
        'text' => trim(preg_replace('/\s+/u', ' ', $text)),
        'tagline' => get(get($raw, 'Taglines', []), 0, ''),
        'from' => (string) get($raw, 'ProductionYear', ''),
        'to' => $series && get($raw, 'Status') === 'Ended' ? substr(get($raw, 'EndDate', ''), 0, 4) : '',
        'going' => get($raw, 'Status') === 'Continuing',
        'age' => get($raw, 'OfficialRating', ''),
        'network' => $series ? get(get(get($raw, 'Studios', []), 0, []), 'Name', '') : '',
        'ratings' => array_merge($ratings, $critics ? [['RT', round($critics) . '%']] : []),
        'genres' => get($raw, 'Genres', []),
    ];
}

// every page of a list. Some servers give less at once than they were asked for
function read_pages($server, $path, $query, $size)
{
    $found = [];
    do {
        $asked = http_build_query($query + ['startIndex' => count($found), 'limit' => $size]);
        $answer = ask_jellyfin($server['address'], "$path?$asked", $server['token']);
        $page = get($answer, 'Items', []);
        $total = get($answer, 'TotalRecordCount', 0);
        $found = array_merge($found, $page);
    } while ($page && ($total ? count($found) < $total : count($page) >= $size) && count($found) < 100000);
    return $found;
}

function read_items($server, $user, $kinds, $fields)
{
    $query = ['userId' => $user, 'recursive' => 'true', 'includeItemTypes' => $kinds, 'fields' => $fields];
    return read_pages($server, '/Items', $query, 500);
}

// ---- libraries that are too big to read every file of. Only the titles are here, and the videos of a title
// once someone opens it. The app has the same in big.py of Other Servers.
const BIG = 8000;
const NOTHING_HERE = "<?php http_response_code(404); exit(); ?>\n";
const MOST_OPENED = 1500;

function is_big($server)
{
    $query = ['userId' => $server['user'], 'recursive' => 'true', 'includeItemTypes' => 'Movie,Episode', 'limit' => 1];
    $path = '/Items?' . http_build_query($query + ['enableTotalRecordCount' => 'true']);
    return get(ask_jellyfin($server['address'], $path, $server['token']), 'TotalRecordCount', 0) > BIG;
}

function start_titles($id)
{
    file_put_contents(dirname(__DIR__) . "/private/items-$id-titles.php", NOTHING_HERE);
    save_php("items-$id-reading.php", ['start' => 0, 'shown' => 0, 'when' => time()]);
}

// Reads the next titles, one on every line. A request here may not take long, so each one that asks for the
// list reads some more.
function read_more($server)
{
    $file = dirname(__DIR__) . "/private/items-{$server['id']}-reading.php";
    $lock = fopen("$file.lock", 'c');
    if (!is_file($file) || !flock($lock, LOCK_EX | LOCK_NB)) {
        return;
    }
    $at = require $file;
    $query = [
        'userId' => $server['user'],
        'recursive' => 'true',
        'includeItemTypes' => 'Movie,Series',
        'sortBy' => 'DateCreated',
        'sortOrder' => 'Descending',
        'enableTotalRecordCount' => 'true',
    ];
    $page = function ($size, $fields) use ($server, $query, &$at) {
        $asked = http_build_query($query + ['startIndex' => $at['start'], 'limit' => $size, 'fields' => $fields]);
        return ask_jellyfin($server['address'], "/Items?$asked", $server['token']);
    };
    $until = time() + 6;
    try {
        do {
            $answer = $page(1000, 'Genres,RecursiveItemCount,ChildCount,ProductionLocations');
            $rows = get($answer, 'Items', []);
            // only files know when they were added, so the first ones of a page tell it for all
            // A Silo only knows it together with the files. The newest one, an old file can be in between
            $dates = [0];
            foreach ($rows ? get($page(20, 'DateCreated,MediaSources'), 'Items', []) : [] as $raw) {
                $dates[] = (int) strtotime(get($raw, 'DateCreated', ''));
            }
            $at['when'] = min($at['when'], max($dates) ?: $at['when']);
            $lines = '';
            foreach ($rows as $n => $raw) {
                $series = $raw['Type'] === 'Series';
                $genres = get($raw, 'Genres') ?: [];
                $seasons = get($raw, 'SeasonCount', 0) ?: get($raw, 'ChildCount', 0);
                $episodes = get($raw, 'RecursiveItemCount', 0);
                if (get($raw, 'SeasonCount')) {
                    // A Silo has the seasons there as well, but it says how many episodes this account has not
                    // seen. The app adds the others when it is back.
                    $episodes = get(get($raw, 'UserData', []), 'UnplayedItemCount', 0);
                }
                $row = [
                    $raw['Id'],
                    get($raw, 'Name') ?: 'Untitled',
                    get($raw, 'ProductionYear', 0),
                    $series ? 1 : 0,
                    $genres,
                    in_array('Anime', $genres, true) ? 1 : 0,
                    max(0, $at['when'] - $n),
                    $series ? $episodes : 1,
                    $series ? $seasons : 0,
                    is_korean($raw) ? 1 : 0,
                ];
                $lines .= json_encode($row, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . "\n";
            }
            file_put_contents(titles_file($server['id']), $lines, FILE_APPEND);
            $at['start'] += count($rows);
            $at['when'] -= count($rows);
            // the page asks for the list again when this changes
            $at['shown'] = $at['start'] >= 2 * $at['shown'] ? $at['start'] : $at['shown'];
            $done = !$rows || $at['start'] >= get($answer, 'TotalRecordCount', 0);
        } while (!$done && time() < $until);
        if ($done) {
            save_php("added-{$server['id']}.php", ['big' => $at['start']] + (require dirname($file) . "/added-{$server['id']}.php"));
            unlink($file);
        } else {
            save_php(basename($file), $at);
        }
    } catch (Problem $error) {
        // the next request tries again
    }
    flock($lock, LOCK_UN);
}

// how far it is, null when all titles are here
function still_reading($id)
{
    $file = dirname(__DIR__) . "/private/items-$id-reading.php";
    return is_file($file) ? require $file : null;
}

// some servers know the language it was made in, others only the countries
function is_korean($raw)
{
    $language = strtolower(get($raw, 'OriginalLanguage', ''));
    if ($language) {
        return in_array($language, ['ko', 'kor'], true);
    }
    $place = get(get($raw, 'ProductionLocations') ?: [''], 0, '');
    return $place === 'KR' || (stripos($place, 'korea') !== false && stripos($place, 'north') === false);
}

function open_title($id, $title, $series)
{
    global $jellyfins;
    $server = ['id' => $id] + $jellyfins[$id];
    $known = array_filter(items($id), function ($item) use ($id, $title) {
        return $item['key'] === "$id|$title";
    });
    // without the key only what the media server has sent is known
    if (!$server['token'] || ($known && get(reset($known), 'here', 0) > time() - 3600)) {
        return array_values($known);
    }
    try {
        if ($series) {
            $query = ['userId' => $server['user'], 'fields' => 'MediaSources,DateCreated'];
            $raws = read_pages($server, "/Shows/$title/Episodes", $query, 200);
        } else {
            $raws = [ask_jellyfin($server['address'], "/Users/{$server['user']}/Items/$title", $server['token'])];
        }
    } catch (Problem $problem) {
        if (!$known) {
            throw $problem;
        }
        return array_values($known);
    }
    $found = [];
    $row = title_row($id, $title);
    foreach ($raws as $raw) {
        $item = convert_item($server, $raw + ['Type' => $series ? 'Episode' : 'Movie']);
        if ($item) {
            $item['anime'] = (bool) get($row, 5);
            $item['korean'] = $item['korean'] || get($row, 9);
            $item = with_look($server, $item);
            $item['key'] = "$id|$title";
            $item['remote']['image'] = $title;
            $item['here'] = time();
            $found[$item['url']] = $item;
        }
    }
    // the ones that were opened last stay
    $left = MOST_OPENED - count($found);
    save_php("opened-$id.php", $found + ($left > 0 ? array_slice(array_diff_key(opened($id), $found), 0, $left, true) : []));
    return array_values($found);
}

function read_library($server, $user)
{
    $items = [];
    $anime = anime_ids($server, $user);
    // episodes don't have genres or a country, their series does
    $series = read_items($server, $user, 'Series', 'Genres,ProductionLocations');
    $genres = array_column($series, 'Genres', 'Id');
    $korean = array_flip(array_column(array_filter($series, 'is_korean'), 'Id'));
    foreach (read_items($server, $user, 'Movie,Episode', 'MediaSources,DateCreated,Genres,ProductionLocations') as $raw) {
        $item = convert_item($server, $raw);
        if ($item) {
            $item['genres'] = $item['genres'] ?: get($genres, get($raw, 'SeriesId', ''), []);
            $item['anime'] = isset($anime[$item['remote']['image']]);
            $item['korean'] = $item['korean'] || isset($korean[get($raw, 'SeriesId', '')]);
            $items[$item['url']] = with_look($server, $item);
        }
    }
    return $items;
}

function read_songs($server, $user)
{
    $songs = [];
    foreach (read_items($server, $user, 'Audio', 'Container,Genres') as $raw) {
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
            'genres' => get($raw, 'Genres') ?: [],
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
        // a Silo does not know tags, and would answer with everything
        $wanted = $server['kind'] === 'silo' ? [['genres' => 'Anime']] : [['genres' => 'Anime'], ['tags' => 'anime']];
        foreach (get(ask_jellyfin($server['address'], "/Users/$user/Views", $server['token']), 'Items', []) as $view) {
            if (stripos(get($view, 'Name', ''), 'anime') !== false) {
                $wanted[] = ['parentId' => $view['Id']];
            }
        }
        foreach ($wanted as $query) {
            $query += ['userId' => $user, 'recursive' => 'true', 'includeItemTypes' => 'Movie,Series'];
            $found += array_flip(array_column(read_pages($server, '/Items', $query, 1000), 'Id'));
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
    forget_titles($id);
}

function forget_titles($id)
{
    foreach (['titles.php', 'reading.php', 'reading.php.lock'] as $name) {
        @unlink(dirname(__DIR__) . "/private/items-$id-$name");
    }
}
