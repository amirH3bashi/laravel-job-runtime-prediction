<?php

namespace App\Jobs;

use App\Jobs\Concerns\TracesJob;
use App\Support\Bench;
use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;

class IoJob implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, Queueable, SerializesModels, TracesJob;

    public string $family = 'io';

    public function __construct(
        public string $benchId,
        public int $knob,
        public string $blob = '',
    ) {}

    public function handle(): void
    {
        $this->traceStart();

        $path = Bench::dir().DIRECTORY_SEPARATOR.'io_'.$this->benchId.'.bin';
        $chunk = str_repeat('a', 65536);
        $written = 0;
        $fh = fopen($path, 'wb');
        while ($written < $this->knob) {
            $size = min(65536, $this->knob - $written);
            fwrite($fh, $size === 65536 ? $chunk : substr($chunk, 0, $size));
            $written += $size;
        }
        fflush($fh);
        fclose($fh);

        $content = file_get_contents($path);
        unlink($path);

        if ($content === false) {
            throw new \RuntimeException('io read failed');
        }

        $this->traceEnd();
    }
}
