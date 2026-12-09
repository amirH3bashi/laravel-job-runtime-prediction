<?php

// Stub of a third-party HTTP API. The ApiJob family calls this so that one workload family has
// network + upstream latency instead of local CPU/IO cost. Delay is in milliseconds.

$path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);

if ($path === '/stub') {
    $delay = (int) ($_GET['delay'] ?? 0);
    $delay = max(0, min(2000, $delay));
    usleep($delay * 1000);
    header('Content-Type: application/json');
    echo json_encode(['ok' => true, 'delay' => $delay, 'served_at' => microtime(true)]);
    return true;
}

if ($path === '/health') {
    header('Content-Type: application/json');
    echo json_encode(['ok' => true]);
    return true;
}

http_response_code(404);
echo 'not found';
return true;
