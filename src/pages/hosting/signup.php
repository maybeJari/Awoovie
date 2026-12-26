<?php
// making an account with an invite code, also while the media server is off
require __DIR__ . '/lib/auth.php';
if (session() || !$site['signup']) {
    header('Location: ./');
    exit();
}

function text($key)
{
    return isset($_POST[$key]) && is_string($_POST[$key]) ? $_POST[$key] : '';
}

function unused($mark)
{
    global $site;
    foreach (changes() as $change) {
        if (isset($change['data']['invite']) && $change['data']['invite'] === $mark) {
            return false;
        }
    }
    return in_array($mark, isset($site['invites']) ? $site['invites'] : [], true);
}

// true or false when the media server answers, null when it is off
function tell_host($change)
{
    global $site;
    $body = json_encode($change);
    $time = (string) time();
    $request = curl_init($site['home'] . '/login/signup');
    curl_setopt_array($request, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 15,
        CURLOPT_POSTFIELDS => $body,
        CURLOPT_HTTPHEADER => [
            'Content-Type: application/json',
            "X-Time: $time",
            'X-Key: ' . sign("signup.$time.$body"),
        ],
    ]);
    curl_exec($request);
    $code = curl_getinfo($request, CURLINFO_HTTP_CODE);
    return $code === 204 ? true : ($code === 409 ? false : null);
}

function make_account($name, $password, $mark)
{
    if (!preg_match('/^[A-Za-z0-9._-]{1,40}$/D', $name)) {
        return 'Username may only contain letters, numbers, dot, dash and underscore.';
    }
    if (account(strtolower($name))) {
        return "There is already an account called $name.";
    }
    if (strlen($password) < 8) {
        return 'The password needs at least 8 characters.';
    }
    // one at a time, so a code can't be used twice at the same moment
    $lock = fopen(__DIR__ . '/private/signup.lock', 'c');
    flock($lock, LOCK_EX);
    if (function_exists('opcache_invalidate')) {
        opcache_invalidate(__DIR__ . '/private/changes.php', true);
    }
    if (!unused($mark)) {
        return 'This invite code is wrong or was already used.';
    }
    $salt = bin2hex(random_bytes(16));
    $hash = hash_pbkdf2('sha256', $password, hex2bin($salt), 600000, 64);
    $about = ['name' => $name, 'salt' => $salt, 'rounds' => 600000, 'hash' => $hash, 'invite' => $mark];
    $change = ['id' => bin2hex(random_bytes(8)), 'do' => 'account_add', 'data' => $about, 'at' => time()];
    if (tell_host($change) === false) {
        return 'This invite code or username was already used.';
    }
    // counts here until the media server has uploaded its own list
    save_php('changes.php', array_merge(changes(), [$change]));
    return '';
}

$error = '';
$user = trim(text('username'));
$code = isset($_GET['code']) && is_string($_GET['code']) ? $_GET['code'] : text('code');
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $mark = hash('sha256', preg_replace('/[^a-z0-9]/', '', strtolower($code)));
    if (!attempt('add')) {
        http_response_code(429);
        $error = 'Too many wrong attempts. Try again in 15 minutes.';
    } elseif (!unused($mark)) {
        http_response_code(401);
        $error = 'This invite code is wrong or was already used.';
    } else {
        attempt('clear');
        $error = make_account($user, text('password'), $mark);
        if (!$error) {
            $applied = [];
            $site = with_changes(require __DIR__ . '/private/accounts.php');
            start_session(strtolower($user), true);
            header('Location: ./', true, 303);
            exit();
        }
        http_response_code(400);
    }
}
echo strtr(file_get_contents(__DIR__ . '/private/signup.html'), [
    '@error@' => htmlspecialchars($error),
    '@user@' => htmlspecialchars($user),
    '@code@' => htmlspecialchars(substr($code, 0, 60)),
]);
