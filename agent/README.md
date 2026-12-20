# SoruPilot Lead Agent

Independent offline foundation; existing app and production deployment are unchanged.

```sh
python -m agent init
python -m agent stats
python -m agent export --format csv
```

SQLite defaults to `data/lead-agent.sqlite3`; keep this database outside version control. Use `--db` before the subcommand to choose another path.

Scoring: 60% unanswered ratio, 25% median delay (48h cap), 15% oldest unanswered delay (72h cap); minimum five questions. Missing delay values contribute zero. These weights are provisional.

Live scan deliberately fails closed. Local draft and review commands are available. Next: verify permitted public data access and whether unanswered questions are visible, implement persistent 300-page daily limit and 5–15s delays, stop on CAPTCHA/403/429, redact personal information, add Claude drafts and operator-only Telegram review. No automated prospect outreach. Exclude do_not_contact from all future discovery and drafting paths. No paid calls or deployment authorized by this module.

## Import verified observations

```sh
python -m agent import snapshot.json
python -m unittest discover -s tests -p test_lead_agent.py -v
```

Example (synthetic data):
```json
[
  {
    "name": "Demo store",
    "store_url": "https://www.trendyol.com/magaza/demo-m-1",
    "category": "Home",
    "observed_at": "2025-01-01T00:00:00Z",
    "total_questions": 10,
    "unanswered_count": 5,
    "median_response_hours": 24,
    "oldest_unanswered_hours": 36
  }
]
```

Use only verified business-level observations obtained through permitted access. Never infer unanswered counts from absence in public pages; unknown counts are not supported by this importer. No customer question text is imported. Imports are transactional, limited to 300 observations per file (not a live daily request limit), and skip stale or repeated timestamps, rejected stores and opted-out store URLs. Store URL identity is normalized for host and query strings; slug aliases are not yet reconciled. Ten local unit tests cover scoring, deduplication, opt-out, rollback, foreign URLs, the CRM funnel and stale-draft invalidation. Live integration and verification remain pending.


## Local review and CRM

```sh
python -m agent queue
python -m agent draft 1
python -m agent review 1 approve
python -m agent status 1 contacted
python -m agent status 1 replied
python -m agent status 1 trial
python -m agent status 1 customer
python -m agent status 1 do_not_contact
```

Replace 1 with the actual store ID. Drafts are generated from a fixed Turkish template using imported evidence, not an AI provider. Approval never sends a message. Record `contacted` only after the operator has manually contacted the business; do not use it to simulate an outcome. New observations invalidate pending or approved drafts; opt-out removes the draft and prevents further state changes. Review may also use `reject`. CSV output escapes formula prefixes. Telegram, Claude and live discovery are not wired in this release.
