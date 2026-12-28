<?php
require __DIR__ . '/lib/auth.php';
if (session()) {
    header('Location: ./');
    exit();
}
$error = '';
$user = isset($_POST['username']) ? trim((string) $_POST['username']) : '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $account = account(strtolower($user));
    // counted before the check, so many attempts at once don't slip through
    if (!attempt('add')) {
        http_response_code(429);
        $error = 'Too many wrong attempts. Try again in 15 minutes.';
    } elseif (password_ok($account, (string) $_POST['password'])) {
        attempt('clear');
        start_session(strtolower($user), isset($_POST['remember']));
        header('Location: ./', true, 303);
        exit();
    } else {
        http_response_code(401);
        $error = 'Wrong username or password.';
    }
}
echo strtr(file_get_contents(__DIR__ . '/private/login.html'), [
    '@error@' => htmlspecialchars($error),
    '@user@' => htmlspecialchars($user),
]);
