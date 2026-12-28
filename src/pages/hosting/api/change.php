<?php
// adding or changing a Jellyfin while the media server is off, it takes that over later
require dirname(__DIR__) . '/lib/client.php';
header('Content-Type: application/json');

function add_jellyfin($owner, $data)
{
    global $jellyfins;
    $text = function ($key) use ($data) {
        return isset($data[$key]) && is_string($data[$key]) ? $data[$key] : '';
    };
    $rule = who_can_watch($owner, $text('access'), $text('people'));
    $direct = $text('direct');
    $convert = $text('convert');
    if (!in_array($convert, ['host', 'host_first', 'jellyfin_first', 'jellyfin'], true)) {
        throw new Problem('Choose who converts videos');
    }
    if ($direct !== 'off') {
        $direct = $convert === 'host' ? 'mp4' : 'all';
    }
    $address = clean_address($text('address'));
    $mine = 0;
    $old = null;
    foreach ($jellyfins as $id => $server) {
        if ($server['owner'] === $owner && $server['address'] === $address) {
            $old = ['id' => $id] + $server;
        }
        $mine += $server['owner'] === $owner && !empty($server['fresh']);
    }
    if ($mine >= 5 && !$old) {
        throw new Problem('Wait for the host to come back before adding more');
    }
    $info = ask_jellyfin($address, '/System/Info/Public');
    $login = ['Username' => $text('username'), 'Pw' => $text('password')];
    $found = ask_jellyfin($address, '/Users/AuthenticateByName', '', $login);
    $user = get($found, 'User', []);
    $server =
        [
            'id' => $old ? $old['id'] : bin2hex(random_bytes(6)),
            'owner' => $owner,
            'name' => mb_substr(get($info, 'ServerName') ?: 'Jellyfin', 0, 40),
            'address' => $address,
            'user' => $user['Id'],
            'token' => $found['AccessToken'],
            'direct' => $direct,
            'convert' => $convert,
            'iptv' => $old ? $old['iptv'] : true,
            'change' => bin2hex(random_bytes(6)),
            // the media server does not have it yet
            'fresh' => !$old || !empty($old['fresh']),
        ] + $rule;
    if ($convert !== 'host' && get(get($user, 'Policy', []), 'IsAdministrator', true)) {
        throw new Problem(
            'This Jellyfin account is an administrator, and the links would give others that access. ' .
                'Use a normal Jellyfin account, or let only the host convert.',
        );
    }
    $policy = get($user, 'Policy', []);
    if ($convert !== 'host' && (get($policy, 'EnableContentDeletion') || get($policy, 'EnableContentDeletionFromFolders'))) {
        throw new Problem(
            'This Jellyfin account may delete media, and the links would give others that access. ' .
                'Turn off media deletion for it in Jellyfin, or let only the host convert.',
        );
    }
    save_php("items-{$server['id']}.php", $direct === 'off' ? [] : read_library($server, $user['Id']));
    save_php("items-{$server['id']}-songs.php", $direct === 'off' ? [] : read_songs($server, $user['Id']));
    save_php("added-{$server['id']}.php", $server);
}

$session = session();
if (!$session || !isset($_SERVER['HTTP_X_MEDIA'])) {
    http_response_code(401);
    exit('{"error":"Sign in again"}');
}
try {
    if (!$site['jellyfin']) {
        throw new Problem('Jellyfin sharing is turned off');
    }
    $data = json_decode(file_get_contents('php://input'), true) ?: [];
    $id = is_string(get($data, 'id')) ? $data['id'] : '';
    if ($id) {
        $server = get($jellyfins, $id);
        if (!$server || $server['owner'] !== $session['user']) {
            throw new Problem('Only the person who added this Jellyfin can remove it');
        }
        // the media server removes it too when it is back
        forget_added($id);
        save_php("added-$id.php", [
            'id' => $id,
            'owner' => $server['owner'],
            'removed' => true,
            'change' => bin2hex(random_bytes(6)),
        ]);
        if ($server['token']) {
            try {
                ask_jellyfin($server['address'], '/Sessions/Logout', $server['token'], new stdClass());
            } catch (Problem $e) {
                // it is gone from here either way
            }
        }
    } else {
        add_jellyfin($session['user'], $data);
    }
    $jellyfins = current_jellyfins();
    require __DIR__ . '/jellyfin.php';
} catch (Problem $error) {
    http_response_code(400);
    echo json_encode(['error' => $error->getMessage()]);
} catch (Throwable $error) {
    http_response_code(400);
    echo '{"error":"Could not connect to this Jellyfin"}';
}
