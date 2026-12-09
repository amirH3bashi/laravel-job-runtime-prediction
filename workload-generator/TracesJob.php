<?php

namespace App\Jobs\Concerns;

use App\Support\Bench;

/**
 * Records start and end of a job without instrumenting the workload itself.
 *
 * A single "start" row and a single "end" row per attempt is enough to reconstruct queue wait
 * (dispatch -> start) and execution time (start -> end) for every job.
 */
trait TracesJob
{
    protected function traceStart(): void
    {
        Bench::write([
            'event' => 'start',
            'benchId' => $this->benchId ?? null,
            'class' => static::class,
            'family' => $this->family ?? null,
            'knob' => $this->knob ?? null,
            'attempt' => method_exists($this, 'attempts') ? $this->attempts() : 1,
        ]);
    }

    protected function traceEnd(): void
    {
        Bench::write([
            'event' => 'end',
            'benchId' => $this->benchId ?? null,
            'class' => static::class,
            'family' => $this->family ?? null,
            'knob' => $this->knob ?? null,
        ]);
    }
}
