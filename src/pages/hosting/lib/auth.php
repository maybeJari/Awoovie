<?php
// Sign-in for the hosted website. It has its own copy of the accounts,
// so it works while the media server is off.
const COOKIE = 'media_site';
const MAX_FAILS = 5;
const BLOCK_SECONDS = 900;

$site = with_changes(require dirname(__DIR__) . '/private/accounts.php');
header('Cache-Control: no-store');
header('X-Frame-Options: DENY');
header('X-Content-Type-Options: nosniff');
header('Referrer-Policy: no-referrer');
header('X-Robots-Tag: noindex, nofollow');
header_remove('X-Powered-By');

function save_php($file, $data)
{
    $path = dirname(__DIR__) . '/private/' . $file;
    file_put_contents("$path.new", '<?php return ' . var_export($data, true) . ";\n");
    chmod("$path.new", 0600);
    rename("$path.new", $path);
    if (function_exists('opcache_invalidate')) {
        opcache_invalidate($path, true);
    }
}

// what was changed on the admin page here and is not in the media server's own list yet
function changes()
{
    global $applied;
    $file = dirname(__DIR__) . '/private/changes.php';
    $list = is_file($file) ? require $file : [];
    return array_values(array_filter($list, function ($change) use ($applied) {
        return !in_array($change['id'], $applied, true);
    }));
}

function with_changes($site)
{
    global $applied;
    $applied = isset($site['applied']) ? $site['applied'] : [];
    foreach (changes() as $change) {
        $about = $change['data'];
        $user = isset($about['name']) ? strtolower($about['name']) : '';
        $secret = isset($about['salt']) ? ['mark' => substr(hash('sha256', $about['salt']), 0, 16)] + $about : [];
        if ($user && $change['do'] !== 'account_add' && !isset($site['accounts'][$user])) {
            continue; // removed on the media server in the meantime
        }
        switch ($change['do']) {
            case 'account_add':
                unset($secret['invite']);
                // the media server makes the iptv key
                $site['accounts'][$user] = $secret + ['since' => 0, 'iptv' => null, 'convert' => false];
                break;
            case 'account_password':
                unset($secret['name']);
                $new = $secret + ['since' => $change['at'], 'iptv' => null];
                $site['accounts'][$user] = $new + $site['accounts'][$user];
                break;
            case 'account_convert':
                $site['accounts'][$user]['convert'] = $about['allowed'];
                break;
            case 'account_signout':
                $site['accounts'][$user]['since'] = $change['at'] + 10;
                break;
            case 'account_remove':
                unset($site['accounts'][$user]);
                break;
            case 'plugin_toggle':
                $names = [
                    'external' => 'external',
                    'other-servers' => 'jellyfin',
                    'iptv' => 'iptv',
                    'invites' => 'signup',
                ];
                if (isset($names[$about['id']])) {
                    $site[$names[$about['id']]] = $about['on'];
                }
        }
    }
    return $site;
}

function sign($text)
{
    global $site;
    return hash_hmac('sha256', $text, $site['secret']);
}

function account($user)
{
    global $site;
    return isset($site['accounts'][$user]) ? $site['accounts'][$user] : null;
}

// stands for a user in links, which get posted in public places
function tag($user)
{
    return substr(sign("who.$user"), 0, 10);
}

function user_of($tag)
{
    global $site;
    foreach (array_keys($site['accounts']) as $user) {
        if (tag($user) === $tag) {
            return (string) $user;
        }
    }
    return $tag; // links from before had the name in them
}

function password_ok($account, $password)
{
    if (!$account) {
        // takes as long as a real check, so nobody can find out which names exist
        hash_pbkdf2('sha256', $password, 'nobody', 600000, 64);
        return false;
    }
    if (isset($account['bcrypt'])) {
        return password_verify($password, $account['bcrypt']);
    }
    $hash = hash_pbkdf2('sha256', $password, hex2bin($account['salt']), $account['rounds'], 64);
    return hash_equals($account['hash'], $hash);
}

function set_session($value, $expires)
{
    $options = ['expires' => $expires, 'path' => '/', 'httponly' => true, 'samesite' => 'Lax'];
    $secure = !empty($_SERVER['HTTPS']) || ($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '') === 'https';
    setcookie(COOKIE, $value, $options + ['secure' => $secure]);
}

function start_session($user, $remember)
{
    $until = time() + ($remember ? 30 * 86400 : 12 * 3600);
    $text = $until . '.' . time() . '.' . account($user)['mark'] . '.' . $user;
    set_session(sign('session.' . $text) . '.' . $text, $remember ? $until : 0);
}

function session()
{
    $parts = explode('.', isset($_COOKIE[COOKIE]) ? $_COOKIE[COOKIE] : '', 5);
    if (count($parts) !== 5) {
        return null;
    }
    list($signature, $until, $started, $mark, $user) = $parts;
    if (!hash_equals(sign("session.$until.$started.$mark.$user"), $signature) || $until < time()) {
        return null;
    }
    // a new password or being signed out by the admin ends old sessions
    $account = account($user);
    if (!$account || $account['mark'] !== $mark || $started + 10 < $account['since']) {
        return null;
    }
    return ['user' => $user, 'until' => (int) $until, 'started' => (int) $started, 'mark' => $mark];
}

// counts wrong attempts, returns false when this visitor is blocked
function attempt($change)
{
    $file = fopen(dirname(__DIR__) . '/private/fails.json', 'c+');
    flock($file, LOCK_EX);
    $fails = json_decode(stream_get_contents($file), true) ?: [];
    $fails = array_filter($fails, function ($f) {
        return $f[1] > time();
    });
    $visitor = sign('visitor.' . $_SERVER['REMOTE_ADDR']);
    $count = isset($fails[$visitor]) ? $fails[$visitor][0] : 0;
    if ($change === 'clear') {
        unset($fails[$visitor]);
    } elseif ($count < MAX_FAILS) {
        $fails[$visitor] = [$count + 1, time() + BLOCK_SECONDS];
    }
    ftruncate($file, 0);
    rewind($file);
    fwrite($file, json_encode($fails));
    fclose($file);
    return $count < MAX_FAILS;
}
