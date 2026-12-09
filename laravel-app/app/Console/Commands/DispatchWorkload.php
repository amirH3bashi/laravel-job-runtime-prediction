<?php

namespace App\Console\Commands;

use App\Jobs\ApiJob;
use App\Jobs\CpuJob;
use App\Jobs\DbJob;
use App\Jobs\IoJob;
use App\Support\Bench;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/**
 * Dispatches a controlled mix of jobs and records what was observable at dispatch time.
 *
 * Profiles exist so the workload can be made homogeneous or heavy-tailed. That matters because the
 * scheduling gain of shortest-job-first is a function of runtime dispersion, so a study that only
 * ever uses one dispersion level cannot say anything about the break-even point.
 */
class DispatchWorkload extends Command
{
    protected $signature = 'bench:dispatch
        {--run=manual : run identifier written into every trace row}
        {--jobs=200 : number of jobs to dispatch}
        {--seed=1 : RNG seed}
        {--profile=mixed : uniform|mixed|skewed}
        {--workers=1 : worker count for this batch}';

    protected $description = 'Dispatch a benchmark workload into the database queue';

    /** knob values per family: small, medium, large */
    private const KNOBS = [
        'cpu' => [8000, 40000, 160000],
        'db' => [40, 160, 640],
        'io' => [65536, 524288, 2097152],
        'api' => [10, 50, 150],
    ];

    private const BLOBS = [0, 1024, 16384];

    public function handle(): int
    {
        $run = (string) $this->option('run');
        $count = (int) $this->option('jobs');
        $profile = (string) $this->option('profile');
        $workers = (int) $this->option('workers');

        Bench::setRun($run, $workers, 'dispatch');
        mt_srand((int) $this->option('seed'));

        $families = array_keys(self::KNOBS);
        $dispatched = 0;

        for ($i = 0; $i < $count; $i++) {
            $family = $families[mt_rand(0, count($families) - 1)];
            $knob = $this->pickKnob($profile, $family);
            $blobSize = self::BLOBS[mt_rand(0, count(self::BLOBS) - 1)];
            $blob = $blobSize > 0 ? str_repeat('x', $blobSize) : '';
            $benchId = bin2hex(random_bytes(8));

            $class = match ($family) {
                'cpu' => CpuJob::class,
                'db' => DbJob::class,
                'io' => IoJob::class,
                'api' => ApiJob::class,
            };

            $job = new $class($benchId, $knob, $blob);
            $payloadBytes = strlen(serialize($job));
            $depth = DB::table('jobs')->count();

            Bench::write([
                'event' => 'dispatch',
                'benchId' => $benchId,
                'class' => $class,
                'family' => $family,
                'knob' => $knob,
                'payload' => $payloadBytes,
                'blob' => $blobSize,
                'depth' => $depth,
                'profile' => $profile,
            ]);

            dispatch($job);
            $dispatched++;
        }

        $this->info("dispatched={$dispatched} run={$run} profile={$profile} workers={$workers}");

        return self::SUCCESS;
    }

    private function pickKnob(string $profile, string $family): int
    {
        $knobs = self::KNOBS[$family];

        return match ($profile) {
            // every job in the family gets the middle size: dispersion comes from the family only
            'uniform' => $knobs[1],
            // 80% of jobs take the smallest size, 20% take the largest: heavy tail
            'skewed' => mt_rand(1, 100) <= 80 ? $knobs[0] : $knobs[2],
            default => $knobs[mt_rand(0, 2)],
        };
    }
}
