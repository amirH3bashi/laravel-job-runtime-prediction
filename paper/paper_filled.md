# Abstract

Background jobs are where web applications put their slow work, and the Laravel queue is a widely
deployed implementation. A worker learns how long a job takes only after it has finished, so the
queue schedules blind. This paper asks whether a runtime predictor can change a scheduling decision
for the better, and what that prediction may cost.

We measure 9,000 jobs in a controlled laboratory deployment — Laravel 13.46, PHP
8.4.27, MariaDB, one commodity host with at most 6 workers — across four workload
families, three dispersion profiles and one to six concurrent workers. A gradient-boosted model
reaches 19.2 ms MAE (95% CI 17.8–20.7) against 26.2 ms for a per-family
median, but its relative error is worse (114.3% versus 93.0% MAPE) because the
shortest jobs dominate a percentage metric. Replaying the measured traces, shortest-predicted-job-
first improves p95 completion by 11.8–15.5%, close to the 12.9–16.5%
available to a scheduler that knows true durations.

The binding constraint is cost, not accuracy. The gain disappears once prediction overhead reaches
9.2–14.4 ms per job: a loopback call costs 2.0 ms, while a warm
wide-area request from the same host costs about 143 ms, and a separate server adds
its compute time on top. Externally served prediction therefore does not pay at these job durations
unless the endpoint is effectively local.

The workloads are synthetic and the main sweep runs on a single machine, so accuracy is an upper
bound and the scheduling comparison is controlled rather than field-measured. A live single-worker
run on a separate Linux host reproduces the mean-completion gain (14.3%) but only
6.6% at p95, with a 16.7% longer makespan, which is the trade-off
SJF makes between many short jobs and a few long ones. Both are stated as limitations, not left to
inference.

**Keywords:** background job processing, runtime prediction, Laravel, queue scheduling, machine
learning inference, empirical performance evaluation

# 1. Introduction

Modern web applications rarely do their expensive work inside the request. Sending mail, rendering
reports, resizing media, syncing with third-party services and recomputing caches are pushed into
background jobs, where they can be retried, isolated and scaled independently. In the PHP
ecosystem the Laravel queue is the default mechanism for this. A job is serialised into a payload,
written to a backing store, and later executed by a worker process.

The scheduling logic around that machinery is thin. Workers are started by an operator, consume
jobs in arrival order, and are scaled either to a fixed pool size or by CPU utilisation. The queue
therefore operates without knowing anything about the work it contains, even though much is known
at dispatch time: which class the job belongs to, how large its payload is, how deep the queue is,
and how long comparable jobs took recently.

Runtime prediction is mature elsewhere. High-performance computing has spent more than fifteen
years predicting job runtime and queue waiting time, because better estimates improve backfilling
and utilisation [1,2,3]. Cloud and serverless research predicts task failure, function size and
tail latency for the same reason [4,5,6,7]. In each of those settings a scheduler consumes the
prediction and changes a decision.

Web-framework queues sit in the same decision space but have not been studied as such. The
differences are not cosmetic. HPC jobs last minutes to days and are submitted to a batch scheduler
that can hold them; web jobs last milliseconds to seconds and arrive continuously from user
requests. HPC predictions are nearly free relative to the job; at web timescales a single round
trip to a remote inference service can exceed the job it is trying to organise. That inversion is
why the HPC result cannot simply be inherited, and why the question has to be measured.

This paper makes five contributions:

1. A characterisation of runtime predictability for background jobs in a web framework, using only
   features an application holds at dispatch time, measured on 9,000 jobs.
2. A comparison of a local model against the heuristics practitioners implement, with an ablation
   showing how much of the accuracy depends on the job's own size parameter.
3. A measured cost distribution for a prediction call, on loopback and across the wide area, rather
   than an assumed constant.
4. A break-even analysis tying the achievable scheduling gain to per-job prediction overhead, with
   per-profile break-even points and the arithmetic behind them.
5. A measured account of what the database queue driver does under concurrent workers, including
   claim-level deadlocks and duplicate-claim failures.

# 2. Background

## 2.1 Definitions

The paper uses five timing quantities, and they are not interchangeable.

[[TABLE 1: Timing quantities used in this paper.]]
| Quantity | Definition |
| --- | --- |
| Queue wait | dispatch timestamp to execution start |
| Job runtime | execution start to execution end |
| Completion time | dispatch to execution end; equals queue wait plus runtime |
| Makespan | the latest completion time in a batch |
| Prediction overhead δ | worker time consumed to obtain a prediction for one job |

*Throughput* is jobs completed per second over a batch. A claim about "faster jobs" is ambiguous
until it says which of these moved; §6 reports all of them.

## 2.2 The Laravel job lifecycle

Laravel serialises a job into a payload containing the job identifier, the display name, the
serialised job object, the maximum number of attempts, the timeout, the backoff and, when set, a
retry deadline. The database queue driver stores that payload in a `jobs` table with the queue name,
the attempt count, an availability timestamp and, once a worker claims the row, a reservation
timestamp.

A worker claims a row by setting `reserved_at`, executes the job, and deletes the row on success.
If the worker dies while holding a reservation, the row becomes available again after `retry_after`.
Queue depth is queryable at all times through `size()`, `pendingSize()`, `delayedSize()` and
`reservedSize()`; these four numbers are the only queue-state signal available without touching
worker internals.

This lifecycle defines the feature space. Anything not visible before execution — query counts,
outbound calls, branch behaviour — is excluded, because a predictor needing it would require
modifying every job class.

## 2.3 What is observable at dispatch

[[TABLE 2: Features available at dispatch time, with type and source.]]
| Group | Feature | Type | Source |
| --- | --- | --- | --- |
| Job identity | `displayName` class indicator (4 one-hot) | categorical | payload |
| Job size | `knob`, the workload parameter chosen by the caller | integer, log-transformed | public property of the job, serialised into the payload |
| Payload | serialised payload bytes | integer | payload |
| Padding | `blob` bytes carried but not otherwise used | integer | payload |
| Queue state | total depth at dispatch | integer | `size()` |
| Context | worker count for the batch | integer | deployment configuration |
| History | mean runtime of the same family over jobs completed earlier | float | trace of previous jobs |
| History | number of such completed jobs | integer | trace of previous jobs |

Two entries deserve emphasis. `knob` is the job's own size parameter — the number of rows, bytes
or iterations the job will process. It is a public property, so it is serialised into the payload
and available before execution; it is not instrumentation. `blob` is padding that changes payload
size without changing work. Together they let the experiment separate "the model knows how big the
job is" from "the model infers size from payload length", and §6.2 reports the ablation that keeps
only the second.

## 2.4 Why web jobs are not HPC jobs

[[TABLE 3: Why web-framework jobs are not HPC jobs.]]
| Property | HPC | Laravel queue |
| --- | --- | --- |
| Duration | minutes to days | milliseconds to seconds |
| Arrival | batch submission, schedulable | continuous, from user requests |
| Heterogeneity | few templates | arbitrary user code |
| Features | requested wallclock, cores, partition, history | class, size parameter, payload, queue depth |
| Action | queue position, backfill | worker assignment, admission, deferral |
| Prediction cost | negligible relative to job | comparable to job |

At a mean job runtime of 49 ms in this workload, a 100 ms prediction round trip is a
material fraction of the work it is meant to organise. Any claim that prediction helps is therefore
a claim about a specific overhead budget, not a general one.

# 3. Related Work

Table 4 places this study against the three bodies of work it draws on.

[[TABLE 4: Prior work and what it does not cover.]]
| Study | Predicts | Domain | What it does not do |
| --- | --- | --- | --- |
| HPC runtime prediction [1,2,3,11] | job runtime, queue time | batch schedulers | no framework queues; relies on requested wallclock and partition metadata |
| Remaining-time scheduling [12,13] | remaining runtime | HPC scheduling | assumes prediction is free relative to job length |
| Price of misprediction [8,10] | — (theory) | online scheduling | assumes a known error distribution; no measurement |
| Serverless sizing [5,6,7] | function size, cold start | serverless platforms | no job queues; provisioning, not ordering |
| Cloud failure prediction [4,14] | task failure | data centres | no application-level scheduler |
| Tail-latency prediction [15] | request latency | microservices | no background execution |
| Framework benchmarking [17] | throughput, latency | web frameworks | measures frameworks as request processors, not their jobs |

**HPC runtime and queue-time prediction.** The closest methodological precedent. Targets include
runtime from job metadata, remaining time for scheduling, and queue waiting time, with features
such as requested wallclock, core count, partition and user history [1,2,3,9]. A 2023 synthesis
distils fifteen years of this work into practices and pitfalls [1]. We borrow the evaluation
discipline — report error per workload family, not a single average — but not the features, which
do not exist in a web application.

**Cloud and serverless prediction.** Task failure prediction in data centres [4], optimal sizing of
serverless functions from monitoring data [5], characterisation of production serverless workloads
[6] and cold-start mitigation taxonomies [7] show that prediction from observables rather than
dedicated benchmarks is accepted practice. Sizeless [5] is closest in spirit: it predicts a
configuration property from monitoring data of a single deployment.

**Scheduling with predictions.** The theoretical backbone is the price-of-misprediction framework
[8], which derives the performance of prediction-based queueing strategies and quantifies the cost
of acting on noisy estimates; related work characterises the robustness-consistency trade-off for
learning-augmented algorithms [10]. These results establish that misprediction has a price and give
us the vocabulary for the break-even analysis, but they assume a known error distribution — which
is what this paper measures.

**Latency and workload characterisation.** End-to-end tail-latency prediction for containerised
services [15] and large-scale workload characterisation [14] establish the practice of reporting
tail percentiles under controlled load, which we follow.

**Framework-level queues.** We found no empirical study in this space. A 2026 benchmark compares Laravel, Django, NestJS
and Spring Boot as request processors [17]; it measures frameworks, not the jobs they run. Adjacent
work studies retry patterns in isolation, but not the runtime behaviour of the queue abstraction.

That claim is based on a documented search rather than an impression. On 22 November 2026 we ran
OpenAlex title-and-abstract queries and a Google Scholar query restricted to 2018 onward. Table 5
records the queries and what they returned.

[[TABLE 5: Search record used to establish the gap.]]
| Query | Source | Returned | Included |
| --- | --- | --- | --- |
| `job runtime prediction` | OpenAlex | 210 | 0 |
| `serverless function execution time prediction` | OpenAlex | 38 | 0 |
| `job duration prediction` | OpenAlex | 0 | 0 |
| `laravel queue job` | OpenAlex | 10 | 0 |
| `"Laravel" queue empirical` (2018–) | Google Scholar | 299 | 0 |

A result was included if its title or abstract indicated a study of runtime behaviour, scheduling
or prediction for jobs executed by a web framework's own queue. It was excluded if *queue* denoted
a customer queue, if it was an applied system-development paper, or if it benchmarked frameworks
only as HTTP request processors. Screening was title-level on the returned pages; no title met the
inclusion criterion, so full-text screening had nothing to select. Backward snowballing over the
reference lists of [1,5,8,17] covered 117 works; nine mentioned queues, scheduling or PHP framework
performance, and none studied runtime prediction or scheduling for jobs executed by a web
framework's own queue. The related-work discussion therefore relies on adjacent domains, and the
gap this paper addresses is narrow: no prior study measures runtime prediction for jobs executed by
a web framework's queue, and none prices the prediction call against the scheduling gain it
produces.

# 4. Research Questions

- **RQ1** Which dispatch-time features predict job runtime, and how much does the job's own size
  parameter contribute?
- **RQ2** How accurate is a local model against practitioner heuristics, on held-out batches?
- **RQ3** What does a prediction call cost, on loopback and across the wide area?
- **RQ4** Does prediction-driven scheduling improve p95 completion, and at what per-job overhead
  does the gain disappear?
- **RQ5** How do accuracy and utility degrade when the workload shifts or a job family is unseen?

# 5. Methodology

## 5.1 System under test

All measurements of the main sweep ran on one machine: Intel Core i5-12400F (6 cores, 12 threads,
2.5 GHz base), 15.8 GB RAM, Windows 11 Pro (10.0.26300), PHP 8.4.27, Laravel 13.46, MariaDB
10.4.32. The queue uses the `database` driver on InnoDB with `retry_after` set to 30 s. A single PHP
process serves the stub HTTP dependency on loopback. The live validation of §6.7 ran on a second
host: Ubuntu 22.04, one vCPU, 969 MB RAM, PHP 8.4.28, MySQL 8.0.46, same framework major version.

One host is a deliberate trade: it makes the measurement reproducible and cheap, and it makes
contention part of the result rather than a hidden variable. It also bounds concurrency; at
6 workers the host is saturated, and beyond that the bottleneck moves from the queue
to the operating system. This is a laboratory deployment, not a production one, and §8 treats it as
such.

## 5.2 Workload design

[[TABLE 6: Workload families and their size parameter.]]
| Family | Work | Sizes |
| --- | --- | --- |
| CPU-bound | iterated SHA-256 hashing | 8k, 40k, 160k iterations |
| Database | insert, count and delete rows | 40, 160, 640 rows |
| I/O-bound | write, flush and read a temporary file | 64 KB, 512 KB, 2 MB |
| HTTP-bound | call a loopback stub with a fixed delay | 10, 50, 150 ms |

The size column is the `knob` feature. Its variation is what makes the synthetic workload more
predictable than production work, and it is reported rather than hidden; §6.2 shows what happens
when the model cannot see it.

Payload size varies independently of duration (0, 1 KB and 16 KB of padding), so payload effects
are not confounded with runtime. Jobs are generated in three dispersion profiles: *uniform* (every
job in a family takes the medium size), *mixed* (sizes drawn uniformly) and *skewed* (80% smallest,
20% largest). Each batch dispatches 250 jobs at one of four worker counts — 1, 2, 4
and 6 — and 36 batches were run across those counts, three profiles and three
repetitions, in randomised order.

## 5.3 Measurement protocol

Before each batch the queue was truncated. Workers were started first, given 1.5 s to boot, and the
workload was dispatched while workers were already blocked on the queue, so worker start-up is not
charged to the first jobs. A batch ended when the queue had been empty for one second. Workers poll
at 200 ms; a zero-poll configuration was rejected after a pilot because idle workers turned into a
tight loop against the same table and dominated the measurement.

Each job emits three records — dispatch, start and end — appended to a JSONL file under an exclusive
lock. Records carry the run identifier, worker count and profile, so every number here traces back
to a batch.

## 5.4 Predictors

- **Local model.** `GradientBoostingRegressor` from scikit-learn 1.9.1 (Friedman squared-error
  loss), 350 trees, depth 3, learning rate 0.06, subsample 0.9, `random_state=7`. Trees do not
  require feature scaling, so no normalisation was applied. Hyperparameters were fixed before the
  test batches were touched, not tuned on them.
- **External arm.** The same model served over HTTP. Because the model is identical, any accuracy
  difference is zero by construction; what changes is the cost of obtaining the answer, measured in
  §6.3 and swept in §6.4.
- **Heuristics.** Per-family median and global median runtime, fitted on training batches only.

Evaluation is grouped by batch: 70% of runs train, 30% test, split once with seed 7. A random row
split would leak batch conditions into the test set.

**History features and leakage.** `hist_mean_ms` and `hist_count` are built causally. For each job
only records whose *end* timestamp precedes that job's *dispatch* timestamp are used, so a job can
never see its own completion or a later one. Jobs dispatched before any job of their family had
finished have no history; they receive the per-family median computed on the **training** runs,
never a statistic of the evaluation data. During test the history stream is the test stream itself,
which is what a deployment would have: predictions are online, and history comes from the
deployment's own past. The one approximation is that jobs still running at the moment of dispatch
are ignored rather than counted as pending; that biases history slightly toward completed work but
cannot leak a future value.

## 5.5 Scheduling replay

Ordering and worker occupancy can be replayed exactly from measured durations and arrival
timestamps, so the scheduling comparison replays traces instead of re-running every combination
live. The simulator is work-conserving: whenever a worker is free and work is waiting, it starts
the job with the smallest key.

**Algorithm 1** Shortest predicted job first (as simulated)
```
 1  queue ← empty min-heap ordered by (key, arrival, id)
 2  free  ← W                      # workers available
 3  t     ← 0
 4  while jobs remain or queue non-empty or running non-empty:
 5      if free = 0:
 6          t ← finish time of the earliest running job; free ← free + 1
 7          continue
 8      move every job with arrival ≤ t from the arrival list into queue
 9      if free > 0 and queue non-empty:
10          pop the smallest key; start it at t
11          free ← free - 1; push (t + runtime) onto running
12      else:
13          t ← next arrival or next finish, whichever is earlier
```

Key selection is the only policy-specific line: FIFO uses arrival time, shortest-predicted uses the
predicted runtime, and the oracle uses the true runtime. Ties on the key are broken by arrival time
and then by job id, so the heap is deterministic. Because the heap is re-examined at every dispatch
event, a job arriving while others run competes for the next free worker; there is no batching or
lookahead. The oracle policy therefore bounds what any predictor could achieve on the same traces.

Prediction error is anchored to the measured model error, not to zero: multiplier 0 is the oracle,
multiplier 1 injects the relative error measured on held-out batches, and multiplier 2 doubles it.
Each (overhead, error) cell is the mean of five noise seeds. Overhead is modelled as worker time
consumed per job, so it is paid on every job and scales with throughput — which is how a synchronous
call to a remote service behaves.

## 5.6 Metrics

[[TABLE 7: Metrics reported at each layer.]]
| Layer | Metrics |
| --- | --- |
| Prediction | MAE, RMSE, MAPE, 90% interval coverage, per-family error |
| Cost | loopback round trip, wide-area round trip, p50/p95/p99 |
| Queue | queue wait, completion time at p50/p95/p99, makespan, throughput |
| Decision | improvement over FIFO at p95, break-even overhead |

# 6. Results

## 6.1 Workload characteristics

![Measured runtime by workload family. Boxes show the interquartile range; the y axis is logarithmic because the families differ by an order of magnitude.](figures/fig1_runtime_by_family.png)

The four families separate on the runtime axis, which is the precondition for any family-aware
predictor: if all families produced the same distribution, the class name would carry no signal.
The coefficients of variation of the three profiles are 1.78 (uniform), 1.95 (mixed) and 2.16 (skewed).

![p95 queue wait against worker count, by dispersion profile.](figures/fig2_wait_vs_workers.png)

Queue wait falls with worker count in every profile. The mixed profile carries the highest wait
because its mean job is the longest (63 ms against 34 ms for skewed): the
comparison reflects mean service time more than dispersion, which is why wait is not used to rank
the profiles.

## 6.2 Prediction accuracy

[[TABLE 8: Prediction error by arm, held-out batches only.]]
| Predictor | MAE (ms) | RMSE (ms) | MAPE | p90 coverage |
| --- | --- | --- | --- | --- |
| Local gradient boosting | 19.2 | 43.9 | 114.3% | 68.5% |
| Per-family median | 26.2 | 55.7 | 93.0% | — |
| Global median | 38.2 | 88.6 | 77.0% | — |

The local model reduces error against the per-family median by 27% and against the
global median by 50%, with a paired bootstrap over held-out jobs placing the
advantage over the family median at -5.2 ms or better at 95% confidence (negative values
mean the model is closer). The 95% confidence interval for the model's own MAE is
17.8–20.7 ms.

MAPE tells the opposite story: 114.3% for the model against 93.0% for the family
median. The two metrics disagree because MAPE weights each job by its relative error, so the many
short jobs — where 5 ms is already a 100% miss — dominate it. For a scheduler that orders work,
absolute error on the jobs that dominate the tail is the relevant quantity, which is why MAE is
reported first; the MAPE gap is reported because hiding it would misrepresent the model.

Neither metric says whether the model *orders* jobs correctly, which is what a scheduler consumes.
On the held-out batches the model's Spearman correlation with the true runtime is 0.81
(worst batch 0.66), and 81.2% of job pairs with different true durations are
ordered correctly. The predictor ranks better than it estimates: a scheduler can use the ordering
even when the absolute number is off, which is why the scheduling results in §6.4 do not collapse
at 114.3% MAPE.

[[TABLE 9: Prediction error per workload family for the local model.]]
| Family | n | MAE (ms) | MAPE |
| --- | --- | --- | --- |
| api | 715 | 56.9 | 116.0% |
| cpu | 670 | 5.7 | 137.1% |
| db | 685 | 7.0 | 128.4% |
| io | 680 | 5.1 | 75.8% |

The per-family split shows where the error lives: the HTTP family carries most of it, since its
stub delay is constant but the surrounding contention is not.

![Prediction error by arm, held-out batches only.](figures/fig4_accuracy.png)

**Ablation.** Removing `knob`, the job's own size parameter, raises MAE from 19.2 to
21.6 ms, a 13% increase. Most of the accuracy therefore comes from knowing how
large the work is, not from inferring it from payload bytes. That is a usable result — the size is
available at dispatch in any job that carries its parameters — but it also bounds the claim: a job
whose cost is hidden inside its data, rather than declared by its caller, would land closer to the
ablation figure.

**Calibration.** Two quantile models at the 5th and 95th percentiles cover only
68.5% of held-out jobs, so the nominal 90% interval is too narrow under contention. Split
conformal calibration on a held-out slice of the training batches raises coverage to
78.8% at a mean width of 50.5 ms — better, still short of nominal, because
the batches are not exchangeable: profile mix and worker count shift between runs. Interval-based
decisions should therefore be recalibrated per deployment rather than trusted out of the box.

**Feature importance** is dominated by hist mean ms, workers, knob log. The signal is available without
instrumenting job code, so the predictor is deployable as a framework-level component rather than
an application rewrite.

## 6.3 Inference overhead and network cost

[[TABLE 10: Cost of a prediction call on loopback (n = 399).]]
| HTTP round trip | ms |
| --- | --- |
| median | 2.01 |
| p95 | 17.60 |
| p99 | 26.88 |
| mean | 3.49 |

On loopback, a prediction round trip costs 2.0 ms at the median and 17.6 ms at
p95, against a mean measured job runtime of 49 ms. The measurement includes request
serialisation, transport, a fixed 1 ms of stub compute, and response deserialisation; no outliers
were removed. The p99 of 26.9 ms reflects Python garbage collection and scheduler noise on a
shared host, and it is kept in the table because a tail like that is exactly what a synchronous
call would import into the queue.

Loopback is not a stand-in for a remote service, so we also measured wide-area round trips from the
same host to four public endpoints operated by different providers: `api.github.com`,
`www.google.com`, `1.1.1.1` (Cloudflare's DNS-over-HTTPS endpoint) and `example.com`. Each endpoint
received 30 cold requests, where every request performs DNS resolution, TCP and TLS setup, and 20
warm requests on a single reused TLS connection. The pooled figures quoted above are medians over
all 120 cold and all 80 warm requests, not averages of per-endpoint medians. Table 11 gives the
per-endpoint split.

[[TABLE 11: Wide-area round trips per endpoint, cold and warm connections.]]
| Endpoint | Cold n | Cold p50 (ms) | Cold p95 (ms) | Warm n | Warm p50 (ms) | Warm p95 (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| api.github.com | 30 | 584 | 2059 | 20 | 138 | 425 |
| www.google.com | 30 | 617 | 1564 | 20 | 148 | 311 |
| 1.1.1.1 | 30 | 557 | 1772 | 20 | 146 | 594 |
| example.com | 30 | 458 | 858 | 20 | 151 | 558 |

Two boundaries apply. First, the numbers describe the network path from one host, not a production
topology; a datacenter-to-datacenter call would be faster, and a call that leaves a corporate
network may be slower. Second, they measure transport only: a remote predictor would add its own
compute time to every one of these numbers. Both are reasons the result should be read as an order
of magnitude against a millisecond-scale budget, not as a prediction of a specific deployment.

![Round-trip latency of a prediction call: loopback inference versus a warm wide-area HTTPS request from the same host. The vertical line marks the break-even overhead.](figures/fig5_latency.png)

The composition is then explicit: a remote predictor costs network round trip plus its own compute
time. On this network the network term alone is an order of magnitude above every break-even point
reported in §6.4, so no amount of model quality would rescue the arrangement. This is a measurement
of the network from one host, not of a production deployment, and it is presented as such.

## 6.4 Scheduling utility and the break-even point

[[TABLE 12: Scheduling outcome per profile at zero overhead with six workers, measured error.]]
| Profile | FIFO p95 (ms) | SJF p95 (ms) | Gain | Oracle p95 (ms) | Oracle gain |
| --- | --- | --- | --- | --- | --- |
| uniform | 3486 | 3076 | 11.8% | 3035 | 12.9% |
| mixed | 3756 | 3190 | 15.1% | 3134 | 16.5% |
| skewed | 2301 | 1944 | 15.5% | 1928 | 16.2% |

Shortest-predicted-job-first improves p95 completion by 11.8% on the uniform profile,
15.1% on mixed and 15.5% on skewed. An oracle scheduler achieves
12.9%, 16.5% and 16.2% respectively, so the predictor
captures most of the reordering available on this workload.

The three profiles differ in dispersion (coefficient of variation 1.78 (uniform), 1.95 (mixed) and 2.16 (skewed)), yet the gain
barely tracks that difference: cross-family dispersion dominates within every profile, because a
150 ms HTTP-bound job sits next to a 5 ms database job in all three. What does differ is mean
runtime, and that is what sets the overhead budget.

![p95 completion improvement against prediction overhead, at the measured prediction error. Dotted vertical lines mark the first sampled overhead at which the improvement is no longer positive; the interpolated zero crossings are reported in the text and in Table 13. The x axis is truncated at 55 ms because the curve leaves the plot long before 500 ms.](figures/fig3_break_even.png)

Interpolating the zero crossing gives break-even overheads of 10.2 ms (uniform),
14.4 ms (mixed) and 9.2 ms (skewed). The arithmetic behind the numbers is not
`gain × mean runtime`; that expression ignores how much work sits in front of the job that defines
the percentile. Every job pays δ, so total work grows by n·δ, and the job completed at the p95
position absorbs about 0.95·n·δ/W of that growth, where W is the worker count. The gain is a
fraction g of the FIFO p95 completion time C. Setting the two equal gives

```
δ* ≈ g · C · W / (0.95 · n)
```

Table 13 evaluates the expression per profile and compares it with the simulated crossing.

[[TABLE 13: Break-even overhead: simulated crossing versus the closed-form estimate.]]
| Profile | n | Workers | Mean (ms) | FIFO p95 (ms) | Gain | Predicted δ* (ms) | Measured δ* (ms) | Error |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| uniform | 250 | 6 | 49.0 | 3486 | 11.8% | 10.4 | 10.2 | +1.2% |
| mixed | 250 | 6 | 63.1 | 3756 | 15.1% | 14.3 | 14.4 | -0.6% |
| skewed | 250 | 6 | 34.0 | 2301 | 15.5% | 9.0 | 9.2 | -2.1% |

The formula reproduces all three crossings to within 2.1%, which is a stronger
check than a loose approximation: it says the break-even point is governed by the *gain measured in
time* (g·C) divided by the throughput cost of paying δ once per job (0.95·n/W). A workload with a
larger mean but the same relative gain does not automatically tolerate more overhead; what matters
is the absolute time saved against the absolute time spent.

## 6.5 Robustness

Two leave-one-out protocols are used, and their sample counts differ, so they are reported
separately rather than merged into one table.

**Distribution shift, leave one profile out.** For each profile a model is trained on the other two
profiles (6,000 jobs) and tested on the held-out profile (3,000 jobs). The three folds use three
different models; each job appears in exactly one test fold, so the three 3,000-job test sets sum to
9,000 distinct evaluations, not to three passes over the same data.

[[TABLE 14: Leave-one-profile-out: training and test sizes with held-out error.]]
| Held-out profile | Train n | Test n | MAE (ms) | MAPE |
| --- | --- | --- | --- | --- |
| mixed | 6,000 | 3,000 | 23.7 | 37.8% |
| skewed | 6,000 | 3,000 | 22.2 | 106.2% |
| uniform | 6,000 | 3,000 | 12.3 | 48.5% |

Error behaves differently across the three held-out profiles. On the worst fold it rises to
23.7 ms, a factor of 1.2 over the in-distribution model; on the easiest it
falls to 12.3 ms. Averaged over the three folds it is 19.4 ms, essentially
unchanged. The headline factor therefore hides two opposite effects: a profile whose durations
differ from training hurts, and a profile whose durations happen to be more regular than training
helps. Reporting only the worst fold would overstate the damage; reporting only the average would
hide it.

**Unseen family, leave one family out.** Here the model is trained on the other three families
(about 6,750 jobs) and evaluated on the test-set share of the held-out family (about 680 jobs). The
same test jobs are used for the two median fallbacks, so the comparison is paired.

[[TABLE 15: Leave-one-family-out: model versus median fallback on the held-out family's test subset.]]
| Held-out family | Train n | Test n | Model MAE (ms) | Nearest-family median (ms) | Global median (ms) |
| --- | --- | --- | --- | --- | --- |
| api | 6,696 | 715 | 139.1 | 135.1 (cpu) | 135.3 |
| cpu | 6,784 | 670 | 10.0 | 7.2 (db) | 6.8 |
| db | 6,747 | 685 | 19.7 | 3.6 (io) | 4.1 |
| io | 6,773 | 680 | 21.2 | 1.0 (db) | 1.5 |

The result is not flattering to the model. On an unseen family the median fallback never loses:
the gap is narrowest for CPU (10.0 ms against 6.8 ms) and widest for I/O
(21.2 ms against 1.5 ms), because those runtimes cluster tightly and the model
extrapolates badly from a family indicator it has not learned.

The practical rule is therefore the opposite of the usual one: an unknown job class should be
handled by a median fallback, and the model should be trusted only after it has seen that class.
Periodic retraining is necessary but not sufficient; detecting the unseen class is the part that
matters.

## 6.6 The database driver under concurrency

Prediction was not the only thing under test. Table 16 separates the counts that are easy to
conflate: jobs, executions, completions and the two kinds of claim-level event.

[[TABLE 16: Job lifecycle during the sweep.]]
| Item | Count |
| --- | --- |
| Unique jobs dispatched | 9,000 |
| Executions started | 9,000 |
| Jobs executed more than once | 0 |
| Jobs completed (start and end recorded) | 9,000 |
| Deadlock events (claim aborts) | 75 |
| MaxAttemptsExceeded events (claim rejected, no execution) | 43 |

Every dispatched job executed exactly once and produced an end record, so no work was lost. The
driver nevertheless logged 75 deadlock aborts and 43
`MaxAttemptsExceeded` events. The 43 failures correspond to 0.48% of
the 9,000 dispatched jobs; the 75 deadlock aborts are claim-level events and
are not added to that figure. Those two numbers have
different denominators and must not be added: the events are claim-level aborts, while the failures
are rows that were re-offered after `retry_after` and rejected at claim time, before `handle()` ran.
That is why the execution count equals the job count: a rejected claim never produces a start
record.

This is a property of the driver, not of prediction, and it bounds the worker count at which the
database queue is usable. Any study of queue scheduling on this driver has to report it, because
the alternative is to attribute the resulting stalls to the scheduler.

## 6.7 Live validation on a second host

Replay is not evidence that a real worker behaves the same way, so the same ordering question was
run live on a separate Linux host: Ubuntu 22.04, one vCPU, 969 MB RAM, PHP 8.4.28, MySQL 8.0.46,
Laravel 13.x, database queue. Each run dispatches 180 jobs with declared durations (60% 10–25 ms,
30% 40–70 ms, 10% 120–180 ms) inside one transaction, so the queue is full when the worker starts.
The FIFO arm uses a single queue; the priority arm dispatches into three queues consumed in the
order short, medium, long, which is the closest approximation to SJF that stock Laravel supports.
Five runs per arm, alternating the order of the arms.

[[TABLE 17: Live comparison of FIFO and three-level priority on a single worker.]]
| Metric | FIFO | Priority | Change |
| --- | --- | --- | --- |
| Mean completion (ms) | 7,443 | 6,379 | +14.3% |
| p95 completion, median of runs (ms) | 13,402 | 12,513 | +6.6% |
| Makespan (ms) | 14,173 | 16,535 | −16.7% |

Three observations follow. The mean gain of 14.3% is close to the simulator's
15.1% for the mixed profile, which is evidence that the replay does not invent the
ordering effect. The p95 gain is smaller, 6.6%, and one first run reached 24.7 s
against a 12.5 s median, so a single batch on a one-core host is not a reliable p95 estimate. The
makespan is 16.7% worse, which is what SJF does by construction: it protects the
many short jobs at the expense of the few long ones.

Run-to-run spread is informative in its own right. FIFO p95 is stable across the five runs (IQR
13,299–13,568 ms, SD 181 ms); the priority arm is equally stable once its first,
colder run is excluded (IQR 12,377–12,571 ms), but its SD is 5,489 ms because of that
single run. Five repetitions are enough to see the mean effect and the makespan trade-off, not
enough to estimate a tail, which is why the live check is presented as a validation of the
mechanism and not as a replacement for the replay.

The last observation matters for adoption. A deployment that is judged by the slowest job — a
nightly import, a report deadline — should not adopt shortest-job-first without a deadline or an
admission rule that protects long jobs. The simulated p95 gains of §6.4 come from a six-worker
regime where the p95 job is not the last job in the batch; at one worker, p95 sits close to the
tail and behaves like makespan.

This experiment validates the scheduling mechanism, not the predictor: durations were declared, so
the bucket is a perfect predictor. It also remains a single-worker, single-host result; it narrows
the replay-only limitation without removing it.

# 7. Discussion

The results support a narrow, usable conclusion. Runtime prediction is worth its cost only when the
prediction service is close enough that its per-job overhead stays inside the budget derived in
§6.4, δ* ≈ g·C·W/(0.95n): the time the ordering saves, divided by the number of jobs that must pay
for it. That is single-digit to low-double-digit milliseconds for the durations measured here
(9.2–14.4 ms). Accuracy is necessary but not sufficient: a model that cannot
distinguish short jobs from long ones produces no reordering gain, and a model that costs more than
the gain it creates is worse than FIFO.

The practical consequence is that the useful place for prediction is the dequeue path, with an
explicit overhead budget and a fallback when the service cannot meet it. In Laravel terms, that
means deciding per queue whether a prediction call is affordable, rather than predicting every job
because prediction is available.

Three results are worth stating as negatives. First, the external arm has no accuracy advantage in
this design, because it serves the same model; its value would come from not having to host one,
which is a deployment argument. Second, a per-family median is a competitive baseline: its MAE is
26.2 ms against 19.2 ms, and its MAPE is better. Third, on an unseen family the
median fallback beats the model, so the default for a new job class should be the fallback, not the
model.

# 8. Threats to Validity

- **Laboratory scale.** One host, one framework version, one queue driver, synthetic jobs. The
  mechanisms are shared with other framework queues, but the constants are not: the break-even
  method transfers, the numbers do not.
- **Predictability of synthetic work.** Duration is driven by a size parameter that the payload
  carries, so the accuracy figures are an upper bound. The ablation in §6.2 quantifies how much of
  the result depends on that, and the overhead sweep does not depend on it at all.
- **Replay plus a single live check.** The main comparison replays measured traces. §6.7 adds one
  live single-worker validation on a second host, which reproduces the mean gain but not the
  six-worker p95 gain and shows the makespan trade-off. A multi-worker deployment with a real
  predictor remains untested.
- **Network cost from one vantage point.** Wide-area numbers come from a single host on a single
  network; a datacenter-to-datacenter call would be faster. The comparison is therefore about the
  order of magnitude, which is what matters against a 10 ms budget.
- **Workload shape.** Jobs were dispatched in bursts of 250, so the replay starts
  with a full queue; a steady arrival stream would reorder fewer jobs and dilute the gain.
- **Exchangeability.** Conformal coverage falls short of nominal because batches differ in profile
  and worker count; the calibration result should be read as evidence of shift, not as a failure of
  the method.
- **Reproducibility.** The artifact is a repository, not a public archive with a DOI; the contents
  are listed in the Data Availability section so they can be requested and re-run.

# 9. Conclusion

A Laravel queue can be given a runtime estimate before a job runs, using only what the application
already knows. Whether that estimate is worth having depends far more on the cost of obtaining it
than on the model. Within this laboratory deployment, a predictor with realistic error captures most
of the reordering an oracle could achieve, but the reordering is worth only a few milliseconds per
job, so a synchronous call across a real network spends more than it saves. A live single-worker
run on a second host reproduces the mean-completion gain and shows its price in makespan, which
keeps the result honest: ordering helps the many short jobs and hurts the few long ones. Measuring
that boundary — and showing that a median fallback is the right default for a job class the model
has never seen — is the contribution we can defend from the data. Extending it to a remote inference
service, a second queue backend and multi-worker live scheduling is the obvious next step.

# Data Availability

The artifact contains the Laravel application and job classes, the deterministic workload
generator, the worker harness, the raw JSONL traces (9,000 jobs), the model training and
analysis scripts, the figure and table generators, and the manuscript source. It is published at
`https://github.com/amirH3bashi/laravel-job-runtime-prediction` and archived on Zenodo under the
concept DOI `10.5281/zenodo.25025711`, which always resolves to the latest release. Every table and
figure in this paper is generated by script from the traces in that repository.

# Acknowledgements

The authors thank Dr. Mojtaba Najafi Fadafan for supervision and for comments on the experimental
design, and the Department of Computer Engineering and Information Technology at Imam Reza
International University for supporting the work.

# Author Contributions

Amirhosein Bagheri Sheshtamad: conceptualisation, methodology, software, investigation, formal
analysis, resources, validation, writing — original draft.

Ali Zahedi: conceptualisation, methodology, project administration, investigation, formal analysis,
validation, data curation, visualisation, writing — review and editing.

Both authors read and approved the final manuscript.

# References

1. K. Menear, A. Nag, J. Perr-Sauer, M. Lunacek, K. Potter, and D. Duplyakin, "Mastering HPC Runtime Prediction: From Observing Patterns to a Methodological Approach," in *Proc. PEARC*, 2023, doi: 10.1145/3569951.3593598.
2. C. Vercellino, A. Scionti, G. Varavallo, P. Viviani, G. Vitali, and O. Terzo, "A Machine Learning Approach for an HPC Use Case: the Jobs Queuing Time Prediction," *Future Generation Computer Systems*, 2023, doi: 10.1016/j.future.2023.01.020.
3. J. Sun, G. Sun, S. Zhan, J. Zhang, and Y. Chen, "Automated Performance Modeling of HPC Applications Using Machine Learning," *IEEE Transactions on Computers*, 2020, doi: 10.1109/tc.2020.2964767.
4. J. Gao, H. Wang, and H. Shen, "Task Failure Prediction in Cloud Data Centers Using Deep Learning," *IEEE Transactions on Services Computing*, 2020, doi: 10.1109/tsc.2020.2993728.
5. S. Eismann, L. Bui, J. Grohmann, C. L. Abad, N. R. Herbst, and S. Kounev, "Sizeless: predicting the optimal size of serverless functions," in *Proc. ACM/IFIP Middleware*, 2021, doi: 10.1145/3464298.3493398.
6. A. Joosen et al., "How Does It Function? Characterizing Long-term Trends in Production Serverless Workloads," in *Proc. ACM SoCC*, 2023, doi: 10.1145/3620678.3624783.
7. A. Ebrahimi, M. Ghobaei-Arani, and H. Saboohi, "Cold start latency mitigation mechanisms in serverless computing: Taxonomy, review, and future directions," *Journal of Systems Architecture*, 2024, doi: 10.1016/j.sysarc.2024.103115.
8. M. Mitzenmacher, "Scheduling with Predictions and the Price of Misprediction," in *Proc. ITCS*, 2020, doi: 10.4230/lipics.itcs.2020.14.
9. W. Yang, X. Liao, D. Dong, and J. Yu, "Exploring job running path to predict runtime on multiple production supercomputers," *Journal of Parallel and Distributed Computing*, 2023, doi: 10.1016/j.jpdc.2023.01.001.
10. A. Wei and F. Zhang, "Optimal Robustness-Consistency Trade-offs for Learning-Augmented Online Algorithms," in *Proc. NeurIPS*, 2020, doi: 10.48550/arXiv.2010.11443.
11. M. R. Wyatt, S. Herbein, T. Gamblin, A. T. Moody, D. H. Ahn, and M. Taufer, "PRIONN: Predicting Runtime and IO using Neural Networks," in *Proc. ICPP*, 2018, doi: 10.1145/3225058.3225091.
12. Q. Wang, H. Zhang, C. Qu, Y. Shen, X. Liu, and J. Li, "RLSchert: An HPC Job Scheduler Using Deep Reinforcement Learning and Remaining Time Prediction," *Applied Sciences*, 2021, doi: 10.3390/app11209448.
13. K. Menear, K. Konate, K. Potter, and D. Duplyakin, "Tandem Predictions for HPC Jobs," in *Proc. PEARC*, 2024, doi: 10.1145/3626203.3670547.
14. Q. Hu, P. Sun, S. Yan, Y. Wen, and T. Zhang, "Characterization and prediction of deep learning workloads in large-scale GPU datacenters," in *Proc. SC*, 2021, doi: 10.1145/3458817.3476223.
15. J. Rahman and P. Lama, "Predicting the End-to-End Tail Latency of Containerized Microservices in the Cloud," in *Proc. IEEE IC2E*, 2019, doi: 10.1109/ic2e.2019.00034.
16. Laravel Framework 13.x, `src/Illuminate/Queue/Queue.php`, `DatabaseQueue.php`, `RedisQueue.php`, accessed 9 December 2026.
17. M. S. Yudha, A. N. Meizahra, F. Asady, L. V. Yovita, and T. A. Wibowo, "A Comparative Performance Benchmarking of Laravel, Django, NestJS, and Spring Boot Through throughput, Latency, and a CPU Utilization-Based Energy Proxy," in *Proc. ICITCOM*, 2026, doi: 10.1109/icitcom70739.2026.11714416.
18. F. Pedregosa et al., "Scikit-learn: Machine Learning in Python," *Journal of Machine Learning Research*, vol. 12, pp. 2825–2830, 2011, software version 1.9.1.
