<?php

namespace App\Jobs;

use App\Jobs\Concerns\TracesJob;
use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;

class ApiJob implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, Queueable, SerializesModels, TracesJob;

    public string $family = 'api';

    public function __construct(
        public string $benchId,
        public int $knob,
        public string $blob = '',
    ) {}

    public function handle(): void
    {
        $this->traceStart();

        $url = 'http://127.0.0.1:8099/stub?delay='.$this->knob;
        $context = stream_context_create(['http' => ['timeout' => 10]]);
        $body = @file_get_contents($url, false, $context);

        if ($body === false) {
            throw new \RuntimeException('stub api unreachable');
        }

        $this->traceEnd();
    }
}
