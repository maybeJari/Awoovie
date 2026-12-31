<?php
// The admin page while the media server is off. Changes are kept in a list, count here right away,
// and the media server makes them too when it is back. It has the same actions in core/actions.py.
require dirname(__DIR__) . '/lib/library.php';
header('Content-Type: application/json');

class Refused extends Exception
{
}

function control()
{
    $data = require dirname(__DIR__) . '/private/control.php';
    foreach (changes() as $change) {
        $about = $change['data'];
        if ($change['do'] === 'save') {
            $data['settings'] = $about + $data['settings'];
        } elseif ($change['do'] === 'delete') {
            foreach (['library', 'titles'] as $list) {
                $data[$list] = array_values(array_filter($data[$list], function ($item) use ($about) {
                    return !$item['converted'] || !in_array($item['file'], $about['files'], true);
                }));
            }
        } elseif ($change['do'] === 'plugin_toggle' || $change['do'] === 'plugin_save') {
            foreach ($data['plugins']['plugins'] as $i => $plugin) {
                if ($plugin['id'] !== $about['id']) {
                    continue;
                }
                if ($change['do'] === 'plugin_toggle') {
                    $data['plugins']['plugins'][$i]['on'] = $about['on'];
                    continue;
                }
                foreach ($plugin['settings'] as $n => $setting) {
                    if (isset($about['settings'][$setting['key']])) {
                        $data['plugins']['plugins'][$i]['settings'][$n]['value'] = $about['settings'][$setting['key']];
                    }
                }
            }
        } elseif ($change['do'] === 'anime_set') {
            foreach ($data['titles'] as $i => $item) {
                if ($item['key'] === $about['key']) {
                    $data['titles'][$i]['chosen'] = $about['anime'];
                }
            }
        }
    }
    return $data;
}

function change($do, $data)
{
    $list = changes();
    if (count($list) > 500) {
        throw new Refused('Too many changes are waiting for the host already');
    }
    $list[] = ['id' => bin2hex(random_bytes(8)), 'do' => $do, 'data' => $data, 'at' => time()];
    save_php('changes.php', $list);
    return ['ok' => true];
}

function new_password($password)
{
    if (!is_string($password) || strlen($password) < 8) {
        throw new Refused('The password needs at least 8 characters');
    }
    // same as in the app, so only the scrambled one is ever stored or sent
    $salt = bin2hex(random_bytes(16));
    $hash = hash_pbkdf2('sha256', $password, hex2bin($salt), 600000, 64);
    return ['salt' => $salt, 'rounds' => 600000, 'hash' => $hash];
}

function friend($name)
{
    global $site;
    $user = strtolower((string) $name);
    if (!account($user) || $user === $site['admin']) {
        throw new Refused('That account no longer exists');
    }
    return $user;
}

function plugin($id)
{
    foreach (control()['plugins']['plugins'] as $plugin) {
        if ($plugin['id'] === $id) {
            return $plugin;
        }
    }
    throw new Refused('This plugin is not here anymore');
}

// the ones that can show something without the media server
function ask_plugin($id)
{
    global $site;
    if ($id === 'requests') {
        return [];
    }
    if ($id === 'invites') {
        return ['requests' => [], 'codes' => []];
    }
    if ($id !== 'iptv') {
        throw new Refused('This needs the host to be online');
    }
    $found = [];
    foreach ($site['accounts'] as $user => $account) {
        if ($account['iptv']) {
            $found[] = ['name' => $account['name'], 'user' => (string) $user, 'key' => $account['iptv']];
        }
    }
    return ['accounts' => $found, 'addresses' => [['label' => 'From Anywhere', 'url' => $site['address']]]];
}

function jellyfin_list($jellyfins)
{
    $checks = [];
    foreach ($jellyfins as $id => $server) {
        $checks[$id] = $server['address'] . '/System/Info/Public';
    }
    $up = who_answers(array_values($checks));
    $found = [];
    foreach ($jellyfins as $id => $server) {
        $found[] = [
            'name' => $server['name'],
            'owner' => $server['owner'],
            'access' => $server['access'],
            'people' => count($server['people']),
            'convert' => $server['convert'],
            'files' => get($server, 'big') ?: count(items($id)),
            'online' => $up[$checks[$id]],
            'error' => '',
        ];
    }
    return $found;
}

function account_list($jellyfins)
{
    global $site;
    $servers = jellyfin_list($jellyfins);
    $found = [];
    foreach ($site['accounts'] as $user => $account) {
        $theirs = array_filter($servers, function ($s) use ($user) {
            return $s['owner'] === (string) $user;
        });
        $online = array_filter(array_column($theirs, 'online'));
        $found[] = [
            'name' => $account['name'],
            'owner' => (string) $user === $site['admin'],
            'last' => null,
            'convert' => !empty($account['convert']),
            'devices' => null,
            'jellyfin' => ['count' => count($theirs), 'online' => count($online), 'checking' => false],
        ];
    }
    usort($found, function ($a, $b) {
        return [!$a['owner'], strtolower($a['name'])] <=> [!$b['owner'], strtolower($b['name'])];
    });
    return $found;
}

function manage($do, $data, $jellyfins)
{
    global $site;
    $text = function ($key) use ($data) {
        return isset($data[$key]) && is_scalar($data[$key]) ? trim((string) $data[$key]) : '';
    };
    switch ($do) {
        case 'status':
            return [
                'services' => (object) [],
                'service_error' => 'The host is offline.',
                'jobs' => [],
                'public_url' => $site['address'],
                'share_url' => $site['address'],
                'hosting' => ['text' => '', 'error' => false],
                'online' => ['state' => 'Online', 'text' => ''],
                'tunnel_mode' => 'off',
                'waiting' => count(changes()),
            ];
        case 'sources':
        case 'logs':
            return [];
        case 'accounts':
            return account_list($jellyfins);
        case 'jellyfins':
            return ['checking' => false, 'servers' => jellyfin_list($jellyfins)];
        case 'settings':
        case 'library':
        case 'titles':
        case 'plugins':
            return control()[$do];
        case 'plugin_ask':
            return ask_plugin($text('id'));
        case 'account_add':
            $name = $text('name');
            if (!preg_match('/^[A-Za-z0-9._-]{1,40}$/D', $name)) {
                throw new Refused('Username may only contain letters, numbers, dot, dash and underscore');
            }
            if (account(strtolower($name))) {
                throw new Refused("There is already an account called $name");
            }
            return change($do, ['name' => $name] + new_password($data['password'] ?? null));
        case 'account_password':
            return change($do, ['name' => friend($text('name'))] + new_password($data['password'] ?? null));
        case 'account_convert':
            return change($do, ['name' => friend($text('name')), 'allowed' => !empty($data['allowed'])]);
        case 'account_remove':
            return change($do, ['name' => friend($text('name'))]);
        case 'account_signout':
            $user = strtolower($text('name'));
            return change($do, ['name' => $user === $site['admin'] ? $user : friend($user)]);
        case 'save':
            $known = control()['settings'];
            $new = [];
            foreach (array_intersect_key($data, $known) as $key => $value) {
                $type = gettype($known[$key]);
                if (is_scalar($value) && $type === 'integer' && !is_numeric($value)) {
                    throw new Refused('One of the numbers is not a number');
                }
                if (is_scalar($value) && settype($value, $type) && $value !== $known[$key]) {
                    $new[$key] = $value;
                }
            }
            return $new ? change($do, $new) : ['ok' => true];
        case 'plugin_toggle':
            return change($do, ['id' => plugin($text('id'))['id'], 'on' => !empty($data['on'])]);
        case 'plugin_save':
            $plugin = plugin($text('id'));
            $new = [];
            foreach ($plugin['settings'] as $setting) {
                $value = $data['settings'][$setting['key']] ?? null;
                if (!is_scalar($value)) {
                    continue;
                }
                if ($setting['type'] === 'number' && !is_numeric($value)) {
                    throw new Refused('One of the numbers is not a number');
                }
                settype($value, gettype($setting['value']));
                $new[$setting['key']] = $value;
            }
            return change($do, ['id' => $plugin['id'], 'settings' => $new]);
        case 'delete':
            $files = array_filter((array) ($data['files'] ?? []), 'is_string');
            return change($do, ['files' => array_values($files)]);
        case 'anime_set':
            $anime = $data['anime'] ?? null;
            return change($do, ['key' => $text('key'), 'anime' => $anime === null ? null : (bool) $anime]);
        case 'poster_set':
            if (strpos($text('url'), 'https://') !== 0) {
                throw new Refused('Poster address must start with https://');
            }
            return change($do, ['key' => $text('key'), 'url' => $text('url')]);
    }
    throw new Refused('This needs the host to be online');
}

$session = session();
if (!$session || $session['user'] !== $site['admin'] || !isset($_SERVER['HTTP_X_MEDIA'])) {
    http_response_code(401);
    exit('{"error":"Sign in again"}');
}
try {
    $data = json_decode(file_get_contents('php://input'), true) ?: [];
    echo json_encode(manage((string) ($_GET['do'] ?? ''), $data, $jellyfins));
} catch (Refused $error) {
    http_response_code(400);
    echo json_encode(['error' => $error->getMessage()]);
}
