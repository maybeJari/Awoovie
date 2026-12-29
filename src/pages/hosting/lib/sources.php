<?php
// The public film sources of the External tab. Same rules as external.py in the app.
const WANTED = 24;
const PUBLIC_LICENSES = [1, 2, 3, 4, 5, 6, 7]; // creative commons and public domain

function as_list($value)
{
    if (is_array($value)) {
        return array_values($value);
    }
    return $value ? [$value] : [];
}

function first($value)
{
    $list = as_list($value);
    return $list && is_scalar($list[0]) ? (string) $list[0] : '';
}

function get($data, ...$keys)
{
    foreach ($keys as $key) {
        if (!is_array($data) || !isset($data[$key])) {
            return null;
        }
        $data = $data[$key];
    }
    return $data;
}

function plain($text, $limit = 500)
{
    $text = html_entity_decode(preg_replace('/<[^>]+>/', ' ', (string) $text), ENT_QUOTES | ENT_HTML5, 'UTF-8');
    return mb_substr(trim(preg_replace('/\s+/u', ' ', $text)), 0, $limit);
}

function find_year(...$values)
{
    foreach ($values as $value) {
        if (preg_match('/\b(?:1[89]|20)\d\d\b/', first($value), $m)) {
            return $m[0];
        }
    }
    return '';
}

function https($url)
{
    $url = strpos($url, '//') === 0 ? 'https:' . $url : $url;
    return preg_replace('/^http:\/\//', 'https://', $url);
}

function words($text)
{
    preg_match_all('/\w+/u', $text, $m);
    return array_values(array_diff(array_slice($m[0], 0, 8), ['AND', 'OR', 'NOT', 'TO']));
}

function has_words($title, $text)
{
    foreach (words($text) as $word) {
        if (mb_stripos($title, $word) === false) {
            return false;
        }
    }
    return true;
}

function seconds($value)
{
    $total = 0;
    foreach (explode(':', (string) ($value ?: 0)) as $part) {
        if (!is_numeric($part)) {
            return 0;
        }
        $total = $total * 60 + $part;
    }
    return (int) $total;
}

function page_number($cursor)
{
    return is_int($cursor) && $cursor > 0 ? $cursor : 1;
}

function not_here()
{
    throw new InvalidArgumentException('This item is not available here');
}

class Archive
{
    public $name = 'Internet Archive';
    public $site = 'archive.org';
    const GROUPS = [
        'movies' => ['feature_films'],
        'scifi' => ['SciFi_Horror'],
        'noir' => ['Film_Noir'],
        'comedy' => ['Comedy_Films'],
        'silent' => ['silent_films'],
        'cartoons' => ['classic_cartoons', 'vintage_cartoons', 'more_animation'],
        'tv' => ['classic_tv'],
        'documentary' => ['prelinger', 'academic_films', 'avgeeks', 'cinemocracy'],
        'news' => ['universal_newsreels'],
    ];
    // curated collections that often have no license field
    const CURATED = ['silent_films', 'prelinger', 'universal_newsreels'];
    const FORMATS = ['h.264', 'h.264 ia', 'mpeg4', '512kb mpeg4'];
    const ROWS = 100;

    private function collections()
    {
        return array_merge(...array_values(self::GROUPS));
    }

    private function is_free($doc)
    {
        $found = as_list(get($doc, 'collection'));
        if (!array_intersect($found, $this->collections())) {
            return false;
        }
        $license = strtolower(first(get($doc, 'licenseurl')));
        return array_intersect($found, self::CURATED) ||
            strpos($license, 'publicdomain') !== false ||
            strpos($license, 'creativecommons.org') !== false;
    }

    private function query($text, $kind)
    {
        $groups = self::GROUPS;
        $wanted = isset($groups[$kind]) ? $groups[$kind] : $this->collections();
        $inside = 'collection:(' . implode(' OR ', $wanted) . ')';
        if ($kind === 'tv') {
            $inside =
                "($inside OR (collection:(feature_films OR SciFi_Horror) AND " .
                '(subject:(serial OR serials) OR title:(serial OR chapter OR episode))))';
        }
        $query = 'mediatype:movies AND ' . $inside;
        return words($text) ? $query . ' AND (' . implode(' AND ', words($text)) . ')' : $query;
    }

    public function search($text, $kind, $cursor)
    {
        $found = [];
        $page = page_number($cursor);
        for ($i = 0; $i < 3; $i++) {
            $params = [
                ['q', $this->query($text, $kind)],
                ['rows', self::ROWS],
                ['page', $page],
                ['output', 'json'],
                ['sort[]', 'downloads desc'],
            ];
            foreach (['identifier', 'title', 'year', 'date', 'collection', 'licenseurl'] as $field) {
                $params[] = ['fl[]', $field];
            }
            $response = fetch_json('https://archive.org/advancedsearch.php', $params)['response'];
            foreach ($response['docs'] as $doc) {
                if ($this->is_free($doc)) {
                    $id = $doc['identifier'];
                    $found[] = [
                        'id' => $id,
                        'title' => first(get($doc, 'title')) ?: $id,
                        'year' => find_year(get($doc, 'year'), get($doc, 'date')),
                        'poster' => 'https://archive.org/services/img/' . rawurlencode($id),
                    ];
                }
            }
            $page = $page * self::ROWS < $response['numFound'] ? $page + 1 : null;
            if (!$page || count($found) >= WANTED) {
                break;
            }
        }
        return [$found, $page];
    }

    public function item($id)
    {
        if (!preg_match('/^[A-Za-z0-9._-]{1,120}$/D', $id)) {
            not_here();
        }
        $data = fetch_json('https://archive.org/metadata/' . $id);
        $info = get($data, 'metadata');
        if (!$info || !$this->is_free($info)) {
            not_here();
        }
        $best = [];
        foreach (get($data, 'files') ?: [] as $f) {
            $file = (string) get($f, 'name');
            if (!preg_match('/\.mp4$/i', $file) || get($f, 'private') === 'true') {
                continue;
            }
            $base = preg_replace('/(_512kb|\.ia)?\.mp4$/i', '', $file);
            $rank = array_search(strtolower((string) get($f, 'format')), self::FORMATS, true);
            $rank = $rank === false ? count(self::FORMATS) : $rank;
            if (!isset($best[$base]) || $rank < $best[$base][0]) {
                $size = (string) get($f, 'size');
                $best[$base] = [
                    $rank,
                    [
                        'name' => $file,
                        'size' => ctype_digit($size) ? (int) $size : 0,
                        'length' => seconds(get($f, 'length')),
                        'url' => "https://archive.org/download/$id/" . path_encode($file),
                    ],
                ];
            }
        }
        uksort($best, 'strnatcasecmp');
        return [
            'title' => first(get($info, 'title')) ?: $id,
            'year' => find_year(get($info, 'year'), get($info, 'date')),
            'about' => plain(first(get($info, 'description'))),
            'license' => first(get($info, 'licenseurl')),
            'rights' => '',
            'page' => 'https://archive.org/details/' . $id,
            'files' => array_column(array_values($best), 1),
        ];
    }
}

function path_encode($path)
{
    return implode('/', array_map('rawurlencode', explode('/', $path)));
}

class Commons
{
    public $name = 'Wikimedia Commons';
    public $site = 'commons.wikimedia.org';
    const API = 'https://commons.wikimedia.org/w/api.php';
    const INFO = [
        ['action', 'query'],
        ['format', 'json'],
        ['prop', 'videoinfo'],
        ['viprop', 'url|size|mime|extmetadata|derivatives'],
        ['viurlwidth', 400],
    ];
    // wikidata knows which files on commons are complete films
    const CATALOGUE = [
        'modern' => [
            'wd:Q11424 wd:Q24869 wd:Q24862 wd:Q202866 wd:Q17517379 wd:Q506240',
            'FILTER(?day >= "2000-01-01T00:00:00Z"^^xsd:dateTime)',
        ],
        'cartoons' => ['wd:Q202866 wd:Q17517379 wd:Q581714', ''],
        'tv' => ['wd:Q5398426 wd:Q21191270 wd:Q526877 wd:Q581714', ''],
        'documentary' => [
            'wd:Q11424 wd:Q24869 wd:Q24862 wd:Q202866 wd:Q17517379 wd:Q506240 wd:Q93204',
            '?film wdt:P31|wdt:P136 wd:Q93204.',
        ],
    ];

    // picked by hand, many files that say they are free are not. The number is the page of the file
    const ANIME = [
        '170417474' => ['Sol Levante', '2020'],
        '64681324' => ['Kujira (The Whale)', '1952'],
        '119648039' => ['The Lazy Fox', '1941'],
        '119648021' => ['My Big Emergency', '1936'],
        '119723844' => ['Kamishibai Kintaro', '1934'],
        '64675570' => ['The Three Fearless Frogs', '1933'],
        '119723827' => ['Rascal Raccoon', '1933'],
        '64681708' => ['The Ugly Duckling', '1932'],
        '119723812' => ['Momotaro under the Sea', '1932'],
        '119648000' => ['The Bear Brothers', '1932'],
        '119723817' => ['Tonpei and Sarukichi', '1932'],
        '119723791' => ['Sports Day', '1932'],
        '119723785' => ['The Cat Purr Dance', '1932'],
        '119723801' => ['The Development of the Train', '1932'],
        '119723755' => ['Momotaro in the Sky', '1931'],
        '119723747' => ['A Wolf Is a Wolf', '1931'],
        '103241061' => ['Spring Song', '1931'],
        '64675560' => ['Will Power', '1931'],
        '64681170' => ['At the Circus', '1931'],
        '119647986' => ['Old Man Goichi', '1931'],
        '119723763' => ['Animated Revue: Spring', '1931'],
        '119723694' => ["The Candy Man's Raccoon Dog Dance", '1931'],
        '119723733' => ['My Ski Trip', '1930'],
        '119723740' => ['The Donkey', '1930'],
        '64675869' => ['The Golden Flower', '1929'],
        '119723727' => ['Two Worlds', '1929'],
        '38914840' => ["Taro's Train", '1929'],
        '38914699' => ['The Stolen Lump', '1929'],
        '64681436' => ['The Animal Olympics', '1928'],
        '119723720' => ['The Blossom Man', '1928'],
        '119647970' => ["Momotaro, Japan's No. 1", '1928'],
        '64675554' => ['A Ship of Oranges', '1927'],
        '64681142' => ['Monkey and the Crabs', '1927'],
        '64674969' => ['Burglars of Baghdad Castle', '1926'],
        '64675543' => ['The Story of the Monkey King', '1926'],
        '64674539' => ['A Story of Tobacco', '1926'],
        '119647958' => ['Diseases Spread', '1926'],
        '119647941' => ['Ubasuteyama', '1925'],
        '119647922' => ['The Pot', '1925'],
        '119647900' => ['The Hare and the Tortoise', '1924'],
        '103225013' => ['Namakura Gatana (The Dull Sword)', '1917'],
        '31127097' => ['Katsudo Shashin', '1907'],
    ];

    private function from_anime($text)
    {
        $names = [];
        foreach (self::ANIME as $name => $film) {
            if (has_words($film[0], $text)) {
                $names[] = $name;
            }
        }
        if (!$names) {
            return [];
        }
        $data = fetch_json(self::API, array_merge(self::INFO, [['pageids', implode('|', $names)]]));
        $found = [];
        foreach ($names as $name) {
            $info = get($data, 'query', 'pages', $name, 'videoinfo', 0);
            if ($info) {
                $found[] = [
                    'id' => (string) $name,
                    'title' => self::ANIME[$name][0],
                    'year' => self::ANIME[$name][1],
                    'poster' => (string) get($info, 'thumburl'),
                ];
            }
        }
        return $found;
    }

    private function from_catalogue($text, $kind, $start)
    {
        list($types, $extra) = self::CATALOGUE[$kind];
        $query = "SELECT ?film ?filmLabel ?video (MIN(?day) AS ?date) WHERE {
            VALUES ?type { $types }
            ?film wdt:P31 ?type; wdt:P10 ?video.
            OPTIONAL { ?film wdt:P577 ?day }
            $extra
            SERVICE wikibase:label { bd:serviceParam wikibase:language \"en,mul,fi,sv,de,fr,es\" }
          }
          GROUP BY ?film ?filmLabel ?video ORDER BY DESC(?date) LIMIT 1000";
        $rows = fetch_json('https://query.wikidata.org/sparql', [['format', 'json'], ['query', $query]], 30);
        $films = [];
        foreach ($rows['results']['bindings'] as $row) {
            $label = (string) get($row, 'filmLabel', 'value');
            $address = $row['video']['value'];
            $file = 'File:' . str_replace('_', ' ', rawurldecode(substr($address, strrpos($address, '/') + 1)));
            if (!isset($films[$file]) && has_words($label, $text)) {
                $films[$file] = [$label, find_year(get($row, 'date', 'value'))];
            }
        }
        $names = array_slice(array_keys($films), $start, 30);
        $found = [];
        if ($names) {
            $data = fetch_json(self::API, array_merge(self::INFO, [['titles', implode('|', $names)]]));
            $pages = array_column(get($data, 'query', 'pages') ?: [], null, 'title');
            foreach ($names as $name) {
                $info = get($pages, $name, 'videoinfo', 0);
                if ($info && get($info, 'duration') >= 100) {
                    list($label, $year) = $films[$name];
                    $found[] = [
                        'id' => (string) $pages[$name]['pageid'],
                        'title' => preg_match('/^Q\d+$/', $label) ? $this->title($name)[0] : $label,
                        'year' => $year,
                        'poster' => (string) get($info, 'thumburl'),
                    ];
                }
            }
        }
        return [$found, $start + 30 < count($films) ? $start + 30 : null];
    }

    public function search($text, $kind, $cursor)
    {
        $start = is_int($cursor) && $cursor > 0 ? $cursor : 0;
        if ($kind === 'anime') {
            return [$this->from_anime($text), null];
        }
        if (isset(self::CATALOGUE[$kind])) {
            return $this->from_catalogue($text, $kind, $start);
        }
        $categories = [];
        if ($kind === 'silent') {
            for ($year = 1920; $year < 1928; $year++) {
                $categories[] = "Videos of films from $year";
            }
        } else {
            foreach (['the United States', 'the United Kingdom', 'Germany', 'France', 'Italy'] as $country) {
                $categories[] = "Videos of films of $country";
            }
        }
        $query = 'filetype:video incategory:"' . implode('|', $categories) . '" ' . implode(' ', words($text));
        $params = [
            ['generator', 'search'],
            ['gsrnamespace', 6],
            ['gsrlimit', 30],
            ['gsroffset', $start],
            ['gsrsearch', trim($query)],
        ];
        $data = fetch_json(self::API, array_merge(self::INFO, $params));
        $pages = array_values(get($data, 'query', 'pages') ?: []);
        usort($pages, function ($a, $b) {
            return (int) get($a, 'index') - (int) get($b, 'index');
        });
        $found = [];
        foreach ($pages as $p) {
            // skip clips and trailers
            if (get($p, 'videoinfo', 0, 'duration') < 300) {
                continue;
            }
            list($title, $year) = $this->title($p['title']);
            $found[] = [
                'id' => (string) $p['pageid'],
                'title' => $title,
                'year' => $year,
                'poster' => (string) get($p, 'videoinfo', 0, 'thumburl'),
            ];
        }
        return [$found, get($data, 'continue', 'gsroffset')];
    }

    private function title($name)
    {
        $name = str_replace('_', ' ', preg_replace('/^File:|\.\w{3,4}$/', '', $name));
        $short = trim(preg_replace('/\s*[(\[,]?\s*\b(1[89]|20)\d\d\b.*$/', '', $name), ' -');
        return [$short ?: $name, find_year($name)];
    }

    public function item($id)
    {
        if (!preg_match('/^\d{1,12}$/D', $id)) {
            not_here();
        }
        $page = get(fetch_json(self::API, array_merge(self::INFO, [['pageids', $id]])), 'query', 'pages', $id);
        $info = get($page, 'videoinfo', 0);
        if (!get($info, 'url')) {
            not_here();
        }
        $extra = [];
        foreach (get($info, 'extmetadata') ?: [] as $key => $value) {
            $extra[$key] = plain(get($value, 'value'));
        }
        list($title, $year) = get(self::ANIME, $id) ?: $this->title($page['title']);
        $length = (int) get($info, 'duration');
        $best = [];
        foreach (get($info, 'derivatives') ?: [] as $d) {
            $height = (int) get($d, 'height');
            $webm = strpos((string) get($d, 'type'), 'webm') !== false;
            if (!get($d, 'src') || !$webm || $height < 240 || $height > 1080) {
                continue;
            }
            $size = (int) (((float) get($d, 'bandwidth') * $length) / 8);
            if (!isset($best[$height]) || $size <= $best[$height]['size']) {
                $name = $height . 'p.webm';
                $best[$height] = [
                    'name' => $name,
                    'url' => https($d['src']),
                    'length' => $length,
                    'size' => $size,
                ];
            }
        }
        krsort($best);
        $files = array_slice(array_values($best), 0, 3);
        if (!$files) {
            $files[] = [
                'name' => substr($page['title'], 5),
                'url' => https($info['url']),
                'length' => $length,
                'size' => (int) get($info, 'size'),
            ];
        }
        return [
            'title' => $title,
            'year' => $year ?: find_year(get($extra, 'DateTimeOriginal')),
            'about' => (string) get($extra, 'ImageDescription'),
            'license' => (string) get($extra, 'LicenseUrl'),
            'rights' => (string) get($extra, 'LicenseShortName'),
            'versions' => true,
            'page' => https((string) get($info, 'descriptionurl')),
            'files' => $files,
        ];
    }
}

class Blender
{
    public $name = 'Blender Studio';
    public $site = 'video.blender.org';
    const API = 'https://video.blender.org/api/v1/';

    private function title($name)
    {
        $end = '/\s*[-|:]\s*(a )?(funny )?(3d )?(blender|animated|open movie|cgi).*$/i';
        return preg_replace($end, '', $name) ?: $name;
    }

    public function search($text, $kind, $cursor)
    {
        $params = [['start', 0], ['count', 100], ['sort', '-publishedAt']];
        $data = fetch_json(self::API . 'video-channels/blender_open_movies/videos', $params);
        $found = [];
        foreach (get($data, 'data') ?: [] as $v) {
            $free = in_array(get($v, 'licence', 'id'), PUBLIC_LICENSES, true);
            if (!$free || get($v, 'duration') < 90 || !has_words($v['name'], $text)) {
                continue;
            }
            $picture = get($v, 'previewPath') ?: get($v, 'thumbnailPath');
            $found[] = [
                'id' => $v['uuid'],
                'title' => $this->title($v['name']),
                'year' => find_year(get($v, 'originallyPublishedAt')),
                'poster' => $picture ? 'https://video.blender.org' . $picture : '',
            ];
        }
        return [$found, null];
    }

    public function item($id)
    {
        if (!preg_match('/^[0-9a-f-]{36}$/D', $id)) {
            not_here();
        }
        $v = fetch_json(self::API . 'videos/' . $id);
        if (!in_array(get($v, 'licence', 'id'), PUBLIC_LICENSES, true)) {
            not_here();
        }
        $all = get($v, 'files') ?: [];
        if (!$all) {
            foreach (get($v, 'streamingPlaylists') ?: [] as $list) {
                $all = array_merge($all, get($list, 'files') ?: []);
            }
        }
        usort($all, function ($a, $b) {
            return (int) get($b, 'resolution', 'id') - (int) get($a, 'resolution', 'id');
        });
        $fitting = array_filter($all, function ($f) {
            $height = (int) get($f, 'resolution', 'id');
            return $height >= 480 && $height <= 1080;
        });
        $files = [];
        foreach (array_slice($fitting, 0, 3) ?: array_slice($all, 0, 1) as $f) {
            if (get($f, 'fileUrl')) {
                $files[] = [
                    'name' => (get($f, 'resolution', 'label') ?: 'video') . '.mp4',
                    'size' => (int) get($f, 'size'),
                    'length' => (int) get($v, 'duration'),
                    'url' => https($f['fileUrl']),
                ];
            }
        }
        return [
            'title' => $this->title($v['name']),
            'year' => find_year(get($v, 'originallyPublishedAt')),
            'about' => plain(get($v, 'description')),
            'license' => '',
            'rights' => 'Creative Commons ' . get($v, 'licence', 'label'),
            'versions' => true,
            'page' => 'https://video.blender.org/w/' . $id,
            'files' => $files,
        ];
    }
}

class Nasa
{
    public $name = 'NASA';
    public $site = 'images.nasa.gov';
    const API = 'https://images-api.nasa.gov/';

    public function search($text, $kind, $cursor)
    {
        $page = page_number($cursor);
        $params = [
            ['media_type', 'video'],
            ['q', implode(' ', words($text)) ?: 'documentary'],
            ['page', $page],
            ['page_size', WANTED],
        ];
        $data = fetch_json(self::API . 'search', $params)['collection'];
        $found = [];
        foreach (get($data, 'items') ?: [] as $entry) {
            $info = get($entry, 'data', 0);
            if (!get($info, 'nasa_id')) {
                continue;
            }
            $picture = '';
            foreach (get($entry, 'links') ?: [] as $link) {
                if (get($link, 'render') === 'image') {
                    $picture = $link['href'];
                    break;
                }
            }
            $found[] = [
                'id' => $info['nasa_id'],
                'title' => plain(get($info, 'title'), 150),
                'year' => find_year(get($info, 'date_created')),
                'poster' => str_replace(' ', '%20', https($picture)),
            ];
        }
        return [$found, $page * WANTED < (int) get($data, 'metadata', 'total_hits') ? $page + 1 : null];
    }

    public function item($id)
    {
        if (strlen($id) > 200 || preg_match('/[\/\x00-\x1f]/', $id)) {
            not_here();
        }
        $entries = fetch_json(self::API . 'search', [['nasa_id', $id], ['media_type', 'video']]);
        $info = get($entries, 'collection', 'items', 0, 'data', 0);
        if (!$info) {
            not_here();
        }
        $files = [];
        $assets = get(fetch_json(self::API . 'asset/' . rawurlencode($id)), 'collection', 'items') ?: [];
        foreach (['large', 'medium', 'orig', 'mobile'] as $size) {
            foreach (array_column($assets, 'href') as $url) {
                if (count($files) < 2 && preg_match("/~$size\.mp4$/i", $url)) {
                    $files[] = [
                        'name' => "$size.mp4",
                        'size' => 0,
                        'length' => 0,
                        'url' => str_replace(['%3A', '%25', '%7E'], [':', '%', '~'], path_encode(https($url))),
                    ];
                    break;
                }
            }
        }
        return [
            'title' => plain(get($info, 'title'), 150),
            'year' => find_year(get($info, 'date_created')),
            'about' => plain(get($info, 'description')),
            'license' => 'https://www.nasa.gov/nasa-brand-center/images-and-media/',
            'rights' => '',
            'versions' => true,
            'page' => 'https://images.nasa.gov/details/' . rawurlencode($id),
            'files' => $files,
        ];
    }
}

class Wellcome
{
    public $name = 'Wellcome Collection';
    public $site = 'wellcomecollection.org';
    const API = 'https://api.wellcomecollection.org/catalogue/v2/works';
    const LICENSES = ['cc-0', 'cc-by', 'cc-by-nc', 'cc-by-nc-nd', 'cc-by-nc-sa', 'cc-by-nd', 'cc-by-sa', 'pdm'];

    public function search($text, $kind, $cursor)
    {
        $page = page_number($cursor);
        $params = [
            ['workType', 'f,g,n'], // e-videos, videos and film
            ['items.locations.locationType', 'iiif-presentation'],
            ['items.locations.accessConditions.status', 'open'],
            ['items.locations.license', implode(',', self::LICENSES)],
            ['include', 'production'],
            ['pageSize', WANTED],
            ['page', $page],
        ];
        if (words($text)) {
            $params[] = ['query', implode(' ', words($text))];
        }
        $data = fetch_json(self::API, $params);
        $found = [];
        foreach (get($data, 'results') ?: [] as $work) {
            $found[] = [
                'id' => $work['id'],
                'title' => plain(get($work, 'title'), 150),
                'year' => $this->year($work),
                'poster' => https((string) get($work, 'thumbnail', 'url')),
            ];
        }
        return [$found, get($data, 'nextPage') ? $page + 1 : null];
    }

    private function year($work)
    {
        return find_year(...array_column(get($work, 'production') ?: [], 'label'));
    }

    public function item($id)
    {
        if (!preg_match('/^[a-z0-9]{8}$/D', $id)) {
            not_here();
        }
        $work = fetch_json(self::API . '/' . $id, [['include', 'items,production']]);
        $place = $this->digital($work);
        if (!preg_match('/\/presentation\/(?:v\d\/)?([\w.-]+)$/D', (string) get($place, 'url'), $m)) {
            not_here();
        }
        $data = fetch_json('https://iiif.wellcomecollection.org/presentation/v3/' . $m[1]);
        $files = array_values(array_filter(array_map([$this, 'video'], get($data, 'items') ?: [])));
        foreach ($files as $i => $file) {
            $files[$i]['name'] = count($files) > 1 ? 'Part ' . ($i + 1) . '.mp4' : 'Film.mp4';
        }
        return [
            'title' => plain(get($work, 'title'), 150),
            'year' => $this->year($work),
            'about' => plain(get($work, 'description')),
            'license' => (string) get($place, 'license', 'url'),
            'rights' => (string) get($place, 'license', 'label'),
            'page' => 'https://wellcomecollection.org/works/' . $id,
            'files' => $files,
        ];
    }

    private function digital($work)
    {
        foreach (get($work, 'items') ?: [] as $item) {
            foreach (get($item, 'locations') ?: [] as $place) {
                $open = true;
                foreach (get($place, 'accessConditions') ?: [] as $condition) {
                    $open = $open && in_array(get($condition, 'status', 'id'), [null, 'open'], true);
                }
                $free = in_array(get($place, 'license', 'id'), self::LICENSES, true);
                if ($open && $free && get($place, 'locationType', 'id') === 'iiif-presentation') {
                    return $place;
                }
            }
        }
        return null;
    }

    private function video($canvas)
    {
        foreach (get($canvas, 'items') ?: [] as $page) {
            foreach (get($page, 'items') ?: [] as $note) {
                $body = get($note, 'body') ?: [];
                // the smaller copy comes first when there are several
                foreach (get($body, 'items') ?: [$body] as $choice) {
                    if (get($choice, 'format') === 'video/mp4' && !get($choice, 'service')) {
                        $length = (float) get($canvas, 'duration');
                        return [
                            'url' => https($choice['id']),
                            'size' => 0,
                            'length' => $length === 999.99 ? 0 : (int) $length, // 999.99 means unknown
                        ];
                    }
                }
            }
        }
        return null;
    }
}

function sources()
{
    return [
        'blender' => new Blender(),
        'archive' => new Archive(),
        'commons' => new Commons(),
        'wellcome' => new Wellcome(),
        'nasa' => new Nasa(),
    ];
}

function external_search($key, $text, $kind, $cursor)
{
    $source = sources()[$key];
    list($items, $next) = $source->search($text, $kind, $cursor);
    foreach ($items as &$item) {
        $item += ['source' => $key, 'site' => $source->site];
    }
    return ['items' => $items, 'next' => $next];
}

function external_item($key, $id)
{
    $source = sources()[$key];
    $extra = ['id' => $id, 'source' => $key, 'site' => $source->site, 'sourceName' => $source->name];
    return $source->item($id) + $extra + ['versions' => false];
}
