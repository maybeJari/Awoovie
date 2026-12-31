<?php
// adding or changing a server while the media server is off, it takes that over later
require dirname(__DIR__) . '/lib/client.php';
header('Content-Type: application/json');

// how many at the same time, empty and 0 are no limit
function limit($value)
{
    $text = trim(is_scalar($value) ? (string) $value : '') ?: '0';
    if (!preg_match('/^\d{1,2}$/D', $text)) {
        throw new Problem('A limit must be a number from 1 to 99, or empty for no limit');
    }
    return (int) $text;
}

function add_jellyfin($owner, $data)
{
    global $jellyfins, $site;
    $text = function ($key) use ($data) {
        return isset($data[$key]) && is_string($data[$key]) ? $data[$key] : '';
    };
    $rule = who_can_watch($owner, $text('access'), $text('people'));
    $most = ['streams' => limit(get($data, 'streams')), 'transcodes' => limit(get($data, 'transcodes'))];
    $direct = $text('direct');
    $convert = $text('convert');
    if (!in_array($convert, ['host', 'host_first', 'jellyfin_first', 'jellyfin'], true)) {
        throw new Problem('Choose who converts videos');
    }
    if ($direct !== 'off') {
        $direct = $convert === 'host' ? 'mp4' : 'all';
    }
    $typed = clean_address($text('address'));
    list($address, $info) = look_at($typed, $text('username'), $text('password'));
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
    $login = ['Username' => $text('username'), 'Pw' => $text('password')];
    try {
        $found = ask_jellyfin($address, '/Users/AuthenticateByName', '', $login);
    } catch (WrongLogin $problem) {
        throw $address === $typed
            ? $problem
            : new Problem(
                'The password is right, but this account needs a profile. Type the username as account#Profile.',
            );
    }
    $user = get($found, 'User', []);
    $policy = get($user, 'Policy', []);
    // a Silo says that it is a Jellyfin, only its accounts are different
    $kind = get($policy, 'AuthenticationProviderId') === 'silo-local' ? 'silo' : 'jellyfin';
    if (!get($site, "{$kind}_add", $kind === 'jellyfin')) {
        ask_jellyfin($address, '/Sessions/Logout', $found['AccessToken'], new stdClass());
        throw new Problem(ucfirst($kind) . ' servers are turned off here');
    }
    $server =
        [
            'id' => $old ? $old['id'] : bin2hex(random_bytes(6)),
            'owner' => $owner,
            'kind' => $kind,
            'name' => mb_substr(get($info, 'ServerName') ?: ucfirst($kind), 0, 40),
            'address' => $address,
            'user' => $user['Id'],
            'token' => $found['AccessToken'],
            'direct' => $direct,
            'convert' => $convert,
            'iptv' => $old ? $old['iptv'] : true,
            'change' => bin2hex(random_bytes(6)),
            // the media server does not have it yet
            'fresh' => !$old || !empty($old['fresh']),
        ] + $most + $rule;
    // the links to a Silo never have its key in them
    $given = $convert !== 'host' && $kind === 'jellyfin';
    if ($given && get($policy, 'IsAdministrator', true)) {
        throw new Problem(
            'This Jellyfin account is an administrator, and the links would give others that access. ' .
                'Use a normal Jellyfin account, or let only the host convert.',
        );
    }
    if ($given && (get($policy, 'EnableContentDeletion') || get($policy, 'EnableContentDeletionFromFolders'))) {
        throw new Problem(
            'This Jellyfin account may delete media, and the links would give others that access. ' .
                'Turn off media deletion for it in Jellyfin, or let only the host convert.',
        );
    }
    $big = $direct !== 'off' && is_big($server);
    if ($big) {
        // there is no time for all of it now, the page asks for more
        start_titles($server['id']);
        $server['big'] = 1;
    } else {
        forget_titles($server['id']);
    }
    save_php("items-{$server['id']}.php", $direct === 'off' || $big ? [] : read_library($server, $user['Id']));
    save_php("items-{$server['id']}-songs.php", $direct === 'off' || $kind === 'silo' ? [] : read_songs($server, $user['Id']));
    save_php("added-{$server['id']}.php", $server);
}

$session = session();
if (!$session || !isset($_SERVER['HTTP_X_MEDIA'])) {
    http_response_code(401);
    exit('{"error":"Sign in again"}');
}
try {
    if (!$site['jellyfin']) {
        throw new Problem('Sharing servers is turned off');
    }
    $data = json_decode(file_get_contents('php://input'), true) ?: [];
    $id = is_string(get($data, 'id')) ? $data['id'] : '';
    if ($id) {
        $server = get($jellyfins, $id);
        if (!$server || $server['owner'] !== $session['user']) {
            throw new Problem('Only the person who added this server can remove it');
        }
        // the media server removes it too when it is back
        forget_added($id);
        @unlink(dirname(__DIR__) . "/private/opened-$id.php");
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
    echo '{"error":"Could not connect to this server"}';
}
