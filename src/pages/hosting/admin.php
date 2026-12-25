<?php
require __DIR__ . '/auth.php';
$session = session();
if (!$session || $session['user'] !== $site['admin']) {
    header('Location: ./');
    exit();
}
readfile(__DIR__ . '/private/admin.html');
