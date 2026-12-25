<?php
require __DIR__ . '/auth.php';
set_session('', 1);
header('Location: login.php', true, 303);
