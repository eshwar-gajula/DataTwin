# Performance benchmarks

## Method

`python scripts/benchmark.py --rows 100000 --width 8` deterministically creates a synthetic baseline and updated CSV pair in a temporary directory, parses both, compares them with the production engine, validates the known summary, and records elapsed phase times and sampled peak process RSS. The benchmark reports the CPU, OS, Python, Pandas, NumPy and PyArrow versions, input bytes, row counts, width, and sample interval. RSS is sampled periodically with psutil and can miss short-lived peaks; it is not a hard memory maximum.

The generator supports 100,000, 500,000 and 1,000,000 rows, but only sizes actually run on a named machine may be listed as measured. Generate files only where there is enough free disk. The pairs are synthetic and contain predictable changes, null keys, duplicate keys/rows and schema mismatch markers.

## Results

Measured on Windows 11 (build 26300), Intel64 Family 6 Model 154 Stepping 3, Python 3.14.7, Pandas 3.1.0, NumPy 2.5.4, and PyArrow 26.0.0. All runs used width 8, seed 42, verified the generated ground truth, and wrote the machine-readable output files listed below.

| Requested baseline rows | Actual A / B rows | Total benchmark time | Parse time | Peak sampled RSS | Result artifacts |
|---:|---:|---:|---:|---:|---:|
| 100,000 | 100,011 / 100,001 | 13.98 s | 0.71 s | 265,830,400 B (~253 MiB) | 19,700,427 B |
| 500,000 | 500,051 / 500,001 | 75.33 s | 3.21 s | 848,265,216 B (~809 MiB) | 99,387,282 B |
| 1,000,000 | 1,000,101 / 1,000,001 | 151.04 s | 6.72 s | 1,572,429,824 B (~1.46 GiB) | 198,986,831 B |

The fixtures deliberately add duplicate-key and null-key rows, so actual source counts exceed the requested baseline count. For the 1,000,000-row run only, the benchmark raises its private inspection limit to 1,000,101 to admit those synthetic rows. The application's normal default remains 1,000,000 rows per file. These results validate the comparison engine on this synthetic width-8 workload; they do not predict runtime or memory for other schemas, field lengths, file types, or machines.

The 100K result in the table was rerun on 2026-11-22; the 500K and 1M results were measured on 2026-10-29. An earlier 100K run that overlapped the full test suite took 51.93 seconds, while the subsequent run after tests completed took 18.67 seconds; CPU contention affects elapsed time. On 2026-12-19 the 100K run took 15.20 seconds and sampled 268,398,592 B peak RSS, with ground truth verified. Raw local reports are excluded from the repository. Use the benchmark command above with `--output` to save a new report. RSS is sampled every 50 ms and may miss short-lived peaks. CI's smoke run does not establish one-million-row capacity.

## Capacity notes

The current engine loads input frames and typed key indexes in memory, so peak memory depends on width, string lengths, and Python object overhead. The default row limit of one million is a validation ceiling, not a capacity guarantee. Use representative test data and start with 100,000 rows before increasing the workload. Hosted free compute must not be assumed to support the local large-data path.
