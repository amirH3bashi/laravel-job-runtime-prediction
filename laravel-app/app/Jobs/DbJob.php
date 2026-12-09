<?php

namespace App\Jobs;

use App\Jobs\Concerns\TracesJob;
use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;
use Illuminate\Support\Facades\DB;

class DbJob implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, Queueable, SerializesModels, TracesJob;

    public string $family = 'db';

    public function __construct(
        public string $benchId,
        public int $knob,
        public string $blob = '',
    ) {}

    public function handle(): void
    {
        $this->traceStart();

        $marker = $this->benchId;
        $rows = [];
        for ($i = 0; $i < $this->knob; $i++) {
            $rows[] = [
                'marker' => $marker,
                'value' => hash('xxh3', $marker.$i),
                'created_at' => now(),
                'updated_at' => now(),
            ];
        }
        DB::table('bench_items')->insert($rows);

        $sum = DB::table('bench_items')->where('marker', $marker)->count();
        DB::table('bench_items')->where('marker', $marker)->delete();

        if ($sum < 0) {
            throw new \RuntimeException('unreachable');
        }

        $this->traceEnd();
    }
}
