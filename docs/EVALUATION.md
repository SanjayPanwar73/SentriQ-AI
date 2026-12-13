# SentriQ evaluation

Start SentriQ and the bundled demo API, then run `python scripts/evaluate.py` from the repository root. The command registers an isolated synthetic account, imports the same OpenAPI contract for both demo variants, approves generated cases, and executes the same cases over real HTTP. It removes the benchmark workspace after computing the metrics.

## Measured deterministic run

The following results come from one local Windows run with the default SQLite store and in-process worker.

| Metric | Observed result |
| --- | --- |
| Discovery precision and recall | 9/9 and 9/9 |
| Generated case validity | 4/4 accepted for approval |
| Executable endpoint coverage | 4/4 public read operations with complete contract examples |
| Seeded defect detection | 2/2 |
| Faulty implementation outcomes | 2 passed and 2 failed |
| Corrected implementation outcomes | 4 passed and 0 failed |
| Corrected false-positive rate | 0/4 |
| Original failures recovered | 2/2 |
| Schema-based generation | 41.4 ms |
| Mean HTTP request latency | 28.6 ms faulty and 29.2 ms corrected |
| Complete run wall time including polling | 264.6 ms faulty and 257.4 ms corrected |

The synthetic storefront seeds a product endpoint that returns HTTP 202 where the contract declares 200 and an inventory endpoint that returns a string where the contract requires an integer. Discovery includes five authenticated or state-changing operations for contract browsing. Executable coverage uses the four public read-only operations as its denominator.

## AI and hybrid comparison

Run `python scripts/evaluate.py --include-ai` with a configured model provider to compare structured natural-language generation and a hybrid workload. The script retains one check per documented endpoint for the hybrid workload and reports model latency and token usage where supplied by the provider. Live AI measurements require configured provider credentials and are pending.
