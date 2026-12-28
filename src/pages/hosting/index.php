<?php
require __DIR__ . '/lib/library.php';
if (!session()) {
    header('Location: login.php');
    exit();
}
$tabs = array_filter(['external', 'jellyfin'], function ($tab) {
    global $site;
    return $site[$tab];
});
foreach ($site['jellyfin'] ? $jellyfins : [] as $id => $server) {
    if (may_watch($server, session()['user']) && songs($id)) {
        $tabs[] = 'music';
        break;
    }
}
$page = strtr(file_get_contents(__DIR__ . '/private/page.html'), [
    '@tabs@' => implode(' ', $tabs),
    '@admin@' => session()['user'] === $site['admin'] ? 'yes' : '',
]);
// browsers keep the page and only ask if it changed
$mark = md5($page);
header('Cache-Control: private, no-cache');
header("ETag: \"$mark\"");
if (strpos($_SERVER['HTTP_IF_NONE_MATCH'] ?? '', $mark) !== false) {
    http_response_code(304);
    exit();
}
echo $page;
