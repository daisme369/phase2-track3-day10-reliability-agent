# Task Breakdown

Tai lieu nay tong hop cac task can lam tu `README.md`, kem file lien quan va mo ta ngan de trien khai.

| Task ID | Task | Files | Task Description |
|---|---|---|---|
| T0 | Setup va baseline | `README.md`, `Makefile`, `pyproject.toml`, `configs/default.yaml`, `tests/` | Tao moi truong, cai dependency, chay `make test`, `make run-chaos`, doc toan bo TODO va luu lai baseline truoc khi sua code. |
| T1 | Hoan thien circuit breaker | `src/reliability_lab/circuit_breaker.py`, `tests/test_gateway_contract.py` | Cai dat state machine 3 trang thai `CLOSED -> OPEN -> HALF_OPEN -> CLOSED`, xu ly `allow_request()`, `record_success()`, `record_failure()`, tranh retry storm khi circuit dang `OPEN`. |
| T2 | Cai thien gateway fallback routing | `src/reliability_lab/gateway.py`, `src/reliability_lab/providers.py`, `tests/test_gateway_contract.py` | Cai thien route reason de chi ro provider va ly do route nhu `primary:gpt4`, `fallback:backup`, `cache_hit:0.95`; do latency cho toan bo luong `complete()`; dam bao fallback chain hoat dong va tra static fallback khi moi provider deu fail. |
| T3 | Bo sung metrics va evidence quan sat | `src/reliability_lab/metrics.py`, `src/reliability_lab/chaos.py`, `scripts/run_chaos.py`, `reports/metrics.json`, `tests/test_metrics.py` | Ghi nhan availability, error rate, latency P50/P95/P99, fallback success rate, cache hit rate, circuit open count, recovery time va estimated cost saved; bao dam du lieu co the xuat ra `metrics.json` de cham diem. |
| T4 | Thiet ke cac chaos scenarios | `src/reliability_lab/chaos.py`, `configs/default.yaml`, `reports/metrics.json` | Tao it nhat 3 scenario co ten ro rang nhu `primary_timeout_100`, `primary_flaky_50`, `cache_stale_candidate`; dinh nghia expected behavior, pass/fail criteria va luu ket qua vao `metrics.scenarios`. |
| T5 | Nang cap in-memory cache | `src/reliability_lab/cache.py`, `data/sample_queries.jsonl`, `tests/test_todo_requirements.py` | Cai thien ham `similarity()` de giam false hit, them exact-match fast path neu can, ap dung TTL, them privacy/risk guardrails de cac query nhay cam hoac high-risk khong bi cache. |
| T6 | Chan false-hit theo ngu nghia | `src/reliability_lab/cache.py`, `tests/test_todo_requirements.py`, `data/sample_queries.jsonl` | Dam bao cac query giong nhau be mat nhung khac y nghia, dac biet khac nam nhu `2024` va `2026`, khong bi xem la cache hit; dung test xfail hien co lam tieu chi xac minh. |
| T7 | Implement Redis shared cache | `src/reliability_lab/cache.py`, `docker-compose.yml`, `configs/default.yaml`, `tests/test_redis_cache.py` | Hoan thien `SharedRedisCache.get()` va `set()` bang Redis hash + TTL, ho tro exact lookup truoc roi similarity scan sau, tai su dung guardrails cua cache in-memory va khong lam gateway crash neu Redis loi. |
| T8 | Kich hoat shared cache trong moi truong local | `docker-compose.yml`, `configs/default.yaml`, `Makefile`, `tests/test_redis_cache.py` | Chay Redis bang Docker, kiem tra test Redis pass, xac minh hai cache instance khac nhau doc duoc cung mot key va cho thay shared state hoat dong. |
| T9 | So sanh cache vs no-cache | `src/reliability_lab/chaos.py`, `configs/default.yaml`, `reports/metrics.json`, `reports/report_template.md` | Chay simulation voi cache bat va tat, so sanh latency, cost, hit rate, va ghi lai tradeoff TTL/similarity threshold trong bao cao. |
| T10 | Load test va concurrency stretch goal | `src/reliability_lab/chaos.py`, `configs/default.yaml` | Tang so request len 200+, tan dung `concurrency` neu muon lam stretch goal, ghi nhan anh huong toi availability va latency duoi tai cao. |
| T11 | Hoan thien report cuoi | `reports/report_template.md`, `reports/final_report.md`, `scripts/generate_report.py`, `reports/metrics.json`, `README.md` | Viet bao cao cuoi gom kien truc, bang config va ly do chon gia tri, bang metrics, chaos scenario table, cache comparison, Redis shared cache evidence, failure analysis va next steps. |
| T12 | Kiem tra chat luong truoc khi nop | `tests/`, `Makefile`, `pyproject.toml`, `reports/`, `docker-compose.yml` | Chay lai `make test`, `make run-chaos`, `make report`, `make lint`, `make typecheck`; bao dam repo co du source code, `metrics.json`, `final_report.md`, bang chung test pass va file Docker de grader co the reproduce. |

## File trong tam theo module

| Nhom file | Vai tro |
|---|---|
| `src/reliability_lab/circuit_breaker.py` | Logic circuit breaker va transition log. |
| `src/reliability_lab/gateway.py` | Dieu phoi cache, provider routing, fallback va latency. |
| `src/reliability_lab/cache.py` | In-memory cache, similarity guardrails va Redis shared cache. |
| `src/reliability_lab/chaos.py` | Chay simulation, scenario, so sanh cache/no-cache, recovery evidence. |
| `src/reliability_lab/metrics.py` | Model va du lieu metrics phuc vu grading/report. |
| `configs/default.yaml` | Dieu chinh nguong circuit breaker, cache, load test, scenario. |
| `tests/test_gateway_contract.py` | Xac minh contract gateway, fallback va route behavior. |
| `tests/test_metrics.py` | Xac minh tinh dung cua metrics va report dict. |
| `tests/test_todo_requirements.py` | Kiem tra false-hit cache requirement. |
| `tests/test_redis_cache.py` | Kiem tra Redis cache, TTL va shared-state behavior. |
| `reports/report_template.md` | Khung bao cao cuoi can dien day du. |
| `scripts/run_chaos.py` / `scripts/generate_report.py` | CLI de sinh metrics va report phuc vu nop bai. |

## Thu tu lam de xuat

1. `T0` Setup va chup baseline.
2. `T1` va `T2` de on dinh circuit breaker + fallback.
3. `T3` va `T4` de co metrics va scenario evidence.
4. `T5` va `T6` de xu ly cache false-hit.
5. `T7` va `T8` de hoan thien Redis shared cache.
6. `T9`, `T10`, `T11`, `T12` de hoan thien benchmark, report va kiem tra cuoi.
