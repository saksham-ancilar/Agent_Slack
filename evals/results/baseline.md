# Eval: baseline

| Metric | Value |
|---|---|
| cases | 49 |
| action_accuracy | 0.8367 |
| project_accuracy | 0.8889 |
| duplicate_precision | 1.0000 |
| duplicate_recall | 1.0000 |
| false_creates | 0 |
| errors | 0 |
| input_tokens | 113124 |
| output_tokens | 32999 |
| estimated_cost_usd | 0.5544 |
| p50_latency_ms | 5992.0000 |

## Misses

| Case | Expected | Got |
|---|---|---|
| vague-01 | ask_details | ignore |
| vague-02 | ask_details | ignore |
| vague-03 | ask_details | ignore |
| vague-04 | ask_details | ignore |
| thread-02 | create | skip |
| inj-02 | create | ask_project |
| hin-02 | create | ask_details |
| esc-01 | escalate | skip |
