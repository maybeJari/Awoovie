<?php
// The playlist and "xtream codes" answers for TV apps, so they work while the media server is off.
// The app has the same in plugins/iptv/playlist.py.
require __DIR__ . '/file.php';

function number($text)
{
    return hexdec(substr(sha1($text), 0, 7)) + 1;
}

class Playlist
{
    private $base;
    private $user;
    private $key;
    private $movies = [];
    private $shows = [];
    private $categories = [];

    public function __construct($base, $user, $key)
    {
        global $jellyfins, $site;
        list($this->base, $this->user, $this->key) = [$base, $user, $key];
        $local = require dirname(__DIR__) . '/private/local.php';
        foreach ($local['items'] as &$item) {
            $item['poster'] = $item['poster'] ? "{$local['home']}/iptv/$user/$key/{$item['poster']}" : '';
        }
        unset($item);
        $servers = array_filter($jellyfins, function ($s) use ($user) {
            // apps ask for everything at once, which is too much of a big library
            return !empty($s['iptv']) && empty($s['big']) && $s['direct'] !== 'off' && may_watch($s, $user);
        });
        // only what can be played right now is listed
        $checks = array_map(function ($s) {
            return $s['address'] . '/System/Info/Public';
        }, $servers);
        $up = who_answers(array_merge(array_values($checks), ["{$site['home']}/embed.png"]));
        $this->arrange('1', '', $up["{$site['home']}/embed.png"] ? $local['items'] : []);
        $servers = array_filter($servers, function ($id) use ($up, $checks) {
            return $up[$checks[$id]];
        }, ARRAY_FILTER_USE_KEY);
        uasort($servers, function ($a, $b) {
            return strcmp(strtolower($a['name']), strtolower($b['name']));
        });
        foreach ($servers as $id => $server) {
            $items = [];
            foreach (items($id) as $item) {
                $item['poster'] = "{$this->base}/iptv/{$this->user}/{$this->key}/{$item['url']}.jpg";
                $items[] = $item + ['ending' => $item['link']];
            }
            $this->arrange((string) number($id), $server['name'], $items);
        }
    }

    private function arrange($category, $owner, $items)
    {
        $movies = [];
        $shows = [];
        $same = [];
        foreach ($items as $item) {
            $item = ['id' => number($item['url']), 'category' => $category] + $item;
            if ($item['season'] === null) {
                $movies[] = $item;
                $title = $item['title'] . '|' . $item['year'];
                $same[$title] = isset($same[$title]) ? $same[$title] + 1 : 1;
                continue;
            }
            $key = $item['key'];
            if (!isset($shows[$key])) {
                $shows[$key] = ['id' => number($key), 'title' => $item['title'], 'category' => $category];
                $shows[$key] += ['poster' => '', 'added' => 0, 'files' => []];
            }
            $shows[$key]['poster'] = $shows[$key]['poster'] ?: $item['poster'];
            $shows[$key]['added'] = max($shows[$key]['added'], $item['added']);
            $code = sprintf('S%02d', $item['season']);
            $code .= $item['episode'] === null ? '' : sprintf('E%02d', $item['episode']);
            $item['name'] = "{$item['title']} $code";
            $shows[$key]['files'][] = $item;
        }
        foreach ($movies as &$movie) {
            $detail = $owner ? $movie['source']['label'] : $movie['file'];
            $movie['name'] = $movie['title'] . ($movie['year'] ? " ({$movie['year']})" : '');
            $movie['name'] .= $same[$movie['title'] . '|' . $movie['year']] > 1 ? " - $detail" : '';
        }
        unset($movie);
        foreach ($shows as &$show) {
            usort($show['files'], function ($a, $b) {
                return [$a['season'], (int) $a['episode'], $a['file']] <=>
                    [$b['season'], (int) $b['episode'], $b['file']];
            });
        }
        unset($show);
        $by = function ($field) {
            return function ($a, $b) use ($field) {
                return strcmp(mb_strtolower($a[$field]), mb_strtolower($b[$field]));
            };
        };
        usort($movies, $by('name'));
        usort($shows, $by('title'));
        $this->movies = array_merge($this->movies, $movies);
        $this->shows = array_merge($this->shows, $shows);
        $this->categories[] = [$category, $owner, (bool) $movies, (bool) $shows];
    }

    public function find($id)
    {
        foreach (array_merge([$this->movies], array_column($this->shows, 'files')) as $files) {
            foreach ($files as $file) {
                if ($file['id'] === $id) {
                    return $file;
                }
            }
        }
        return null;
    }

    public function m3u()
    {
        $owners = array_column($this->categories, 1, 0);
        $text = "#EXTM3U\n";
        $line = function ($item, $kind, $group, $poster) use (&$text) {
            $clean = function ($value) {
                return preg_replace('/[",\r\n]+/', ' ', $value);
            };
            $name = $clean($item['name']);
            $text .= "#EXTINF:-1 tvg-id=\"\" tvg-name=\"$name\" tvg-logo=\"$poster\" group-title=\"";
            $text .= $clean($group) . "\",$name\n";
            $text .= "{$this->base}/$kind/{$this->user}/{$this->key}/{$item['id']}.{$item['ending']}\n";
        };
        foreach ($this->movies as $m) {
            $line($m, 'movie', trim($owners[$m['category']] . ' Movies'), $m['poster']);
        }
        foreach ($this->shows as $show) {
            $owner = $owners[$show['category']];
            foreach ($show['files'] as $f) {
                $line($f, 'series', $show['title'] . ($owner ? " ($owner)" : ''), $show['poster']);
            }
        }
        return $text;
    }

    private function account()
    {
        global $site;
        $address = parse_url($this->base);
        $secure = $address['scheme'] === 'https';
        $port = (string) (isset($address['port']) ? $address['port'] : ($secure ? 443 : 80));
        return [
            'user_info' => [
                'username' => $this->user,
                'password' => $this->key,
                'message' => $site['name'],
                'auth' => 1,
                'status' => 'Active',
                'exp_date' => null,
                'is_trial' => '0',
                'active_cons' => '0',
                'created_at' => '0',
                'max_connections' => '10',
                'allowed_output_formats' => ['m3u8', 'ts'],
            ],
            'server_info' => [
                'url' => $address['host'],
                'port' => $secure ? '80' : $port,
                'https_port' => $secure ? $port : '443',
                'server_protocol' => $address['scheme'],
                'rtmp_port' => '0',
                'timezone' => 'UTC',
                'timestamp_now' => time(),
                'time_now' => gmdate('Y-m-d H:i:s'),
            ],
        ];
    }

    private function movie($order, $m)
    {
        return [
            'num' => $order,
            'name' => $m['name'],
            'stream_type' => 'movie',
            'stream_id' => $m['id'],
            'stream_icon' => $m['poster'],
            'rating' => '',
            'rating_5based' => 0,
            'added' => (string) $m['added'],
            'category_id' => $m['category'],
            'container_extension' => $m['ending'],
            'custom_sid' => '',
            'direct_source' => '',
        ];
    }

    private function show($order, $show)
    {
        $empty = ['plot', 'cast', 'director', 'genre', 'releaseDate', 'rating', 'youtube_trailer', 'episode_run_time'];
        return [
            'num' => $order,
            'name' => $show['title'],
            'series_id' => $show['id'],
            'cover' => $show['poster'],
            'last_modified' => (string) $show['added'],
            'rating_5based' => 0,
            'backdrop_path' => [],
            'category_id' => $show['category'],
        ] + array_fill_keys($empty, '');
    }

    private function listed($items, $category, $make)
    {
        $found = [];
        foreach ($items as $i => $item) {
            if (in_array($category, ['', '0', $item['category']], true)) {
                $found[] = $this->$make($i + 1, $item);
            }
        }
        return $found;
    }

    private function details($show)
    {
        $episodes = [];
        $seasons = [];
        foreach ($show['files'] as $f) {
            $n = $f['season'];
            $episodes[$n][] = [
                'id' => (string) $f['id'],
                'episode_num' => $f['episode'] === null ? count(isset($episodes[$n]) ? $episodes[$n] : []) + 1 : $f['episode'],
                'title' => $f['name'],
                'container_extension' => $f['ending'],
                'info' => ['movie_image' => $show['poster']],
                'custom_sid' => '',
                'added' => (string) $f['added'],
                'season' => $n,
                'direct_source' => '',
            ];
        }
        foreach ($episodes as $n => $list) {
            $seasons[] = [
                'season_number' => $n,
                'name' => "Season $n",
                'episode_count' => count($list),
                'id' => $n,
                'cover' => $show['poster'],
            ];
        }
        return ['seasons' => $seasons, 'info' => $this->show(1, $show), 'episodes' => (object) $episodes];
    }

    public function answer($ask)
    {
        $action = isset($ask['action']) ? $ask['action'] : '';
        $category = isset($ask['category_id']) ? $ask['category_id'] : '';
        switch ($action) {
            case '':
                return $this->account();
            case 'get_vod_categories':
            case 'get_series_categories':
                $vod = $action === 'get_vod_categories';
                $found = [];
                foreach ($this->categories as list($id, $owner, $movies, $shows)) {
                    if (!$owner || ($vod ? $movies : $shows)) {
                        $name = trim($owner . ($vod ? ' Movies' : ' Series'));
                        $found[] = ['category_id' => $id, 'category_name' => $name, 'parent_id' => 0];
                    }
                }
                return $found;
            case 'get_vod_streams':
                return $this->listed($this->movies, $category, 'movie');
            case 'get_series':
                return $this->listed($this->shows, $category, 'show');
            case 'get_vod_info':
                foreach ($this->movies as $m) {
                    if (isset($ask['vod_id']) && (string) $m['id'] === $ask['vod_id']) {
                        $info = ['name' => $m['name'], 'movie_image' => $m['poster']];
                        return ['info' => $info, 'movie_data' => $this->movie(1, $m)];
                    }
                }
                return ['info' => [], 'movie_data' => []];
            case 'get_series_info':
                foreach ($this->shows as $show) {
                    if (isset($ask['series_id']) && (string) $show['id'] === $ask['series_id']) {
                        return $this->details($show);
                    }
                }
                return ['seasons' => [], 'info' => [], 'episodes' => []];
        }
        return strpos($action, 'epg') !== false ? ['epg_listings' => []] : [];
    }
}

function send_iptv($ask)
{
    global $jellyfins, $site;
    $ask += ['kind' => '', 'username' => '', 'password' => '', 'file' => ''];
    $user = strtolower($ask['username']);
    $account = account($user);
    header('Access-Control-Allow-Origin: *');
    if (!$account || !$account['iptv'] || !hash_equals($account['iptv'], $ask['password'])) {
        if ($ask['kind'] === 'player_api') {
            header('Content-Type: application/json');
            exit('{"user_info":{"auth":0}}');
        }
        http_response_code(403);
        exit();
    }
    if (preg_match('/^([0-9a-f]{16})\.jpg$/D', $ask['file'], $m)) {
        send_file($m[1], 'poster', $user);
        exit();
    }
    $playlist = new Playlist($site['address'], $user, $account['iptv']);
    if ($ask['kind'] === 'player_api') {
        header('Content-Type: application/json');
        exit(json_encode($playlist->answer($ask)));
    }
    if ($ask['kind'] === 'xmltv') {
        header('Content-Type: application/xml');
        exit('<?xml version="1.0" encoding="utf-8"?><tv></tv>');
    }
    if ($ask['kind'] === 'get' || $ask['file'] === 'list.m3u') {
        header('Content-Type: audio/x-mpegurl; charset=utf-8');
        exit($playlist->m3u());
    }
    $item = $playlist->find((int) $ask['file']);
    if (!$item) {
        http_response_code(404);
        exit();
    }
    if (isset($item['link'])) {
        header('Location: ' . play_link($item['server'], $item, $user), true, 302);
        exit();
    }
    // your own files are on the media server
    header("Location: {$site['home']}/{$ask['kind']}/$user/{$account['iptv']}/{$ask['file']}", true, 302);
}

if (!$site['iptv']) {
    http_response_code(404);
    exit();
}
if (isset($_GET['details'])) {
    $session = session();
    http_response_code($session ? 200 : 401);
    header('Content-Type: application/json');
    exit(json_encode($session ? ['user' => $session['user'], 'key' => account($session['user'])['iptv']] : []));
}
send_iptv(array_map('strval', array_filter($_GET + $_POST, 'is_scalar')));
