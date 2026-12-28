<?php
// Seats in a small cinema. Nobody gets one twice, and one that somebody took but never paid for is free again by itself.
//
//   build/bloodkv &
//   php -S localhost:8000 examples/seats.php        then open http://localhost:8000 in two browsers
const HOLD = 120;  // seconds until a seat that was not paid for is free again
const ROWS = 'ABCDEF', PER_ROW = 9;

/** One command after the other, as one transaction. Needs no extension: it is HTTP. */
function kv(array ...$commands): array {
    $ask = stream_context_create(['http' => ['method' => 'POST', 'header' => 'Content-Type: application/json', 'content' => json_encode($commands), 'ignore_errors' => true]]);
    $answer = json_decode(file_get_contents((getenv('BLOODKV') ?: 'http://localhost:6379') . '/multi-exec', false, $ask), true);
    foreach (isset($answer['error']) ? [$answer] : $answer as $one) if (isset($one['error'])) throw new RuntimeException($one['error']);
    return array_column($answer, 'result');
}

$me = $_COOKIE['me'] ?? bin2hex(random_bytes(8));
setcookie('me', $me, ['httponly' => true, 'samesite' => 'Lax']);
$seats = [];
foreach (str_split(ROWS) as $row) for ($i = 1; $i <= PER_ROW; $i++) $seats[] = "$row$i";

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $seat = $_POST['seat'] ?? '';
    if (in_array($seat, $seats, true)) {
        // NX: only if it is free. IFEQ, and DELIFEQ: only while it is still mine. Whoever comes second changes nothing, however close it was.
        [$now] = kv(['GET', "seat:$seat"]);
        if ($now === $me) kv(['DELIFEQ', "seat:$seat", $me]);
        else kv(['SET', "seat:$seat", $me, 'NX', 'EX', HOLD]);
    }
    if (isset($_POST['pay'])) {
        foreach (kv(['MGET', ...array_map(fn($s) => "seat:$s", $seats)])[0] as $i => $who)
            if ($who === $me) kv(['SET', "seat:$seats[$i]", "sold:$me", 'IFEQ', $me]);
    }
    header('Location: /', true, 303);
    exit;
}

[$held] = kv(['MGET', ...array_map(fn($s) => "seat:$s", $seats)]);
$mine = count(array_keys($held, $me, true));
?>
<!doctype html>
<html lang="en">
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="5">
<title>Seats</title>
<style>
  :root { color-scheme: light dark; --red: light-dark(#d1293d, #e5484d); --line: light-dark(#d9cdcc, #4a383b); font: 16px/1.5 system-ui, sans-serif; }
  body { max-width: 34rem; margin: 2rem auto; padding: 0 1rem; background: light-dark(#f8f4f3, #171012); }
  .screen { text-align: center; border-bottom: 3px solid var(--line); margin: 1rem 3rem 1.5rem; color: light-dark(#6b5b5d, #a8979a); }
  form { display: grid; grid-template-columns: repeat(<?= PER_ROW ?>, 1fr); gap: .45rem; }
  button { font: inherit; padding: .4rem 0; border: 1px solid var(--line); border-radius: .5rem .5rem .2rem .2rem; background: light-dark(#fff, #261b1e); color: inherit; cursor: pointer; }
  button:disabled { cursor: default; opacity: .75; } .taken { background: repeating-linear-gradient(45deg, var(--line) 0 3px, transparent 3px 7px); } .sold { background: var(--line); }
  .mine { background: var(--red); border-color: var(--red); color: #fff; } .pay { grid-column: 1 / -1; margin-top: 1rem; border-radius: .5rem; } .pay:enabled { background: var(--red); color: #fff; font-weight: 600; }
</style>
<h1>Pick your seats</h1>
<div class="screen">screen</div>
<form method="post">
<?php foreach ($seats as $i => $seat):
    [$class, $says] = match (true) {
        $held[$i] === null => ['', 'free'],
        $held[$i] === $me => ['mine', 'yours for now'],
        $held[$i] === "sold:$me" => ['mine', 'yours'],
        str_starts_with($held[$i], 'sold:') => ['sold', 'sold'],
        default => ['taken', 'somebody is thinking about it'],
    }; ?>
  <button name="seat" value="<?= $seat ?>" class="<?= $class ?>" title="<?= $says ?>" aria-label="<?= "$seat, $says" ?>" <?= $class === '' || $says === 'yours for now' ? '' : 'disabled' ?>><?= $seat ?></button>
<?php endforeach ?>
  <button name="pay" value="1" class="pay" <?= $mine ? '' : 'disabled' ?>><?= $mine ? "Pay for $mine" : 'Nothing picked yet' ?></button>
</form>
</html>
