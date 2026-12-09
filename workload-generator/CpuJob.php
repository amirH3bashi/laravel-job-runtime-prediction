<?php

namespace App\Jobs;

use App\Jobs\Concerns\TracesJob;
use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;

class CpuJob implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, Queueable, SerializesModels, TracesJob;

    public string $family = 'cpu';

    public function __construct(
        public string $benchId,
        public int $knob,
        public string $blob = '',
    ) {}

    public function handle(): void
    {
        $this->traceStart();

        $x = 'seed';
        for ($i = 0; $i < $this->knob; $i++) {
            $x = hash('sha256', $x);
        }

        $this->traceEnd();
    }
}
