<?php

namespace App\Support;

/**
 * Append-only trace writer for the queue benchmark.
 *
 * One JSONL file per experiment, written with an exclusive lock so several workers can append
 * concurrently. Timestamps are float seconds from microtime(true), which on this platform has
 * microsecond resolution.
 */
class Bench
{
    public static function dir(): string
    {
        $dir = storage_path('app/bench');
        if (! is_dir($dir)) {
            mkdir($dir, 0777, true);
        }

        return $dir;
    }

    public static function tracesPath(): string
    {
        return self::dir().DIRECTORY_SEPARATOR.'traces.jsonl';
    }

    /** @return array{run?:string,workers?:int,phase?:string} */
    public static function run(): array
    {
        $file = self::dir().DIRECTORY_SEPARATOR.'run.json';

        if (! is_file($file)) {
            return [];
        }

        $data = json_decode((string) file_get_contents($file), true);

        return is_array($data) ? $data : [];
    }

    public static function setRun(string $run, int $workers, string $phase = 'execute'): void
    {
        file_put_contents(
            self::dir().DIRECTORY_SEPARATOR.'run.json',
            json_encode(['run' => $run, 'workers' => $workers, 'phase' => $phase])
        );
    }

    public static function write(array $row): void
    {
        $run = self::run();

        $row = array_merge([
            'ts' => microtime(true),
            'pid' => getmypid(),
            'run' => $run['run'] ?? 'na',
            'workers' => $run['workers'] ?? 0,
        ], $row);

        file_put_contents(
            self::tracesPath(),
            json_encode($row, JSON_UNESCAPED_SLASHES)."\n",
            FILE_APPEND | LOCK_EX
        );
    }

    public static function reset(): void
    {
        $path = self::tracesPath();
        if (is_file($path)) {
            unlink($path);
        }
    }
}
