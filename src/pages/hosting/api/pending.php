<?php
// The media server collects what was added while it was off
require dirname(__DIR__) . '/lib/client.php';
$body = file_get_contents('php://input');
$time = isset($_SERVER['HTTP_X_TIME']) ? $_SERVER['HTTP_X_TIME'] : '';
$key = isset($_SERVER['HTTP_X_KEY']) ? $_SERVER['HTTP_X_KEY'] : '';
if (!hash_equals(sign("pending.$time.$body"), $key) || abs(time() - (int) $time) > 300) {
    http_response_code(403);
    exit();
}
// the app has uploaded its own list with these changes in it by now
$done = json_decode($body, true) ?: [];
foreach (added() as $id => $server) {
    if (in_array($server['change'], $done, true)) {
        forget_added($id);
    }
}
if (changes()) {
    save_php('changes.php', changes());
} else {
    @unlink(dirname(__DIR__) . '/private/changes.php');
}
header('Content-Type: application/json');
echo json_encode(['jellyfins' => array_values(added()), 'changes' => changes()]);
