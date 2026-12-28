<?php
// a short-lived pass the page trades for a sign-in on the media server
require dirname(__DIR__) . '/lib/auth.php';
$session = session();
if (!$session || !isset($_SERVER['HTTP_X_MEDIA'])) {
    http_response_code(401);
    exit();
}
$parts = [time(), bin2hex(random_bytes(12)), $session['started'], $session['until'], $session['mark']];
$text = implode('.', $parts) . '.' . $session['user'];
header('Content-Type: text/plain');
echo sign('ticket.' . $text) . '.' . $text;
