<?php
require dirname(__DIR__) . '/lib/library.php';
header('Content-Type: application/json');
$session = session();
$code = isset($_GET['id']) ? (string) $_GET['id'] : '';
$user = $session ? $session['user'] : '';
$found = $session ? find_item($code, $user) ?: find_song($code, $user) : null;
if (!$found) {
    http_response_code($session ? 404 : 401);
    exit('{}');
}
echo json_encode(['url' => play_link($found[0], $found[1], $user)]);
