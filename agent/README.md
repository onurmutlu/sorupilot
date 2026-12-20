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

Use only verified business-level observations obtained through permitted access. Never infer unanswered counts from absence in public pages; unknown counts are not supported by this importer. No customer question text is imported. Imports are transactional, limited to 300 observations per file (not a live daily request limit), and skip stale or repeated timestamps, rejected stores and opted-out store URLs. Store URL identity is normalized for host and query strings; numeric `-m-<sellerId>` suffix aliases are reconciled on import; other URL variants remain unresolved. Ten local unit tests cover scoring, deduplication, opt-out, rollback, foreign URLs, the CRM funnel and stale-draft invalidation. Live integration and verification remain pending.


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

Replace 1 with the actual store ID. Drafts are generated from a fixed Turkish template using imported evidence, not an AI provider. Approval never sends a message. Record `contacted` only after the operator has manually contacted the business; do not use it to simulate an outcome. New observations invalidate pending or approved drafts; opt-out removes the draft and prevents further state changes. Review may also use `reject`. CSV output escapes formula prefixes. Live discovery is not wired. Optional AI and Telegram adapters are now available as described below.

## Optional integrations (disabled until explicitly invoked)

Set `LEAD_LLM_PROVIDER` to anthropic or openai, and set `LEAD_LLM_API_KEY` and `LEAD_LLM_MODEL` privately. No default model is assumed. Run:

```sh
python -m agent ai-draft 1 --allow-paid
```

This makes one provider request per invocation, with a maximum output of 600 tokens using the existing app provider. It sends only aggregate question counts and selects one of three predefined closing styles; factual claims remain deterministic. Not a free-form copywriter. No retries or scheduled paid calls. Check provider pricing before enabling.

For a separate Telegram bot, set `LEAD_BOT_TOKEN` and `LEAD_ADMIN_ID` (private operator chat ID). Start the bot manually in Telegram first; do not reuse the existing seller bot.

```sh
python -m agent telegram-notify 1 --allow-live
python -m agent telegram-poll --allow-live
```

Notify sends only to the configured operator. Poll processes one batch and persists the update offset. Use a single poller; callback access is restricted to the configured operator's private chat, and callbacks bind the draft revision. Neither action contacts prospects. No continuous scheduler is installed. Integration tests use mocked AI and local Telegram callback fixtures; no live credentials or API calls were used. Total lead-agent unit tests: 15.

## Daily local pipeline and Growth Engine handoff

```sh
python -m agent daily --limit 15
python -m agent handoff > lead-handoff.json
```

The daily command is network-free, uses Europe/Istanbul calendar days, ranks verified observations at score >=25 with at least five questions and one unanswered question, excludes observations older than seven days, and prepares at most 15 drafts per day. Existing manual draft events count against the automatic budget. The budget and draft generation are atomic in SQLite; repeat runs do not replenish it. Manual draft commands are not quota-limited. These thresholds are provisional, not sales-performance evidence.

Schedule the command externally only if desired, for example with cron and a fixed absolute database path. No external scheduler is installed.

The handoff is a versioned full JSON snapshot with SHA-256 lead IDs derived from canonical store URLs, aggregate evidence, funnel status, and a suppression list (IDs only). A downstream Growth Engine importer must upsert IDs, remove/suppress tombstoned leads, and must not contact prospects automatically. Numeric merchant suffix aliases are reconciled on import; unknown URL formats remain unresolved, and the Growth Engine consumer itself is not implemented or verified. Store the JSON privately.

CI runs network-free lead-agent unit tests on changes. Local tests: 19 passing. Live Trendyol discovery remains disabled pending access and visibility verification; no production configuration or paid service is activated by this release.

## Seller-authorized audit pilot

The official Trendyol question filter is seller-scoped and requires authentication: https://developers.trendyol.com/reference/getquestionfilter . Do not treat it as a public prospect discovery API. Obtain seller permission and a complete status export for a declared scope; the following offline importer does not fetch data or verify permission itself.

```sh
python -m agent audit-import authorized-status-export.json --seller-authorized
python -m agent daily
python -m agent queue
```

Custom normalized JSON format (synthetic example, not a direct official API response):

```json
{
  "name": "Synthetic demo",
  "store_url": "https://www.trendyol.com/magaza/synthetic-demo",
  "observed_at": "2025-01-01T00:00:00Z",
  "complete_for_scope": true,
  "questions": [
    {"id": 1, "status": "ANSWERED"},
    {"id": 2, "status": "WAITING_FOR_ANSWER"}
  ]
}
```

Only ANSWERED and WAITING_FOR_ANSWER enter the aggregate; REJECTED and REPORTED are excluded. A unique question identifier is required for deduplication and is discarded along with any customer text. Only the aggregate snapshot and source label persist. The operator must confirm authorization and completeness; the importer does not authenticate the export, independently validate scope or calculate response delays. Never use a filtered or partial export as total question evidence. Existing numeric seller suffix aliases preserve CRM identity and suppression. Pre-existing ambiguous duplicates fail closed during import and require manual resolution. Tests: 24 local passing; the previous PR revision passed both GitHub CI workflows. Synthetic end-to-end CLI audit, queue, review and handoff verified without external calls.

## Local operator dashboard

```sh
python -m agent dashboard
```

Open http://127.0.0.1:8765 in a local browser and sign in as `operator` with the temporary password printed in the terminal. Alternatively set a private `LEAD_DASHBOARD_PASSWORD` of at least 16 characters. Use `--port` to select another loopback port. The UI shows funnel counts, scored observations, draft actions, manual outcomes and suppression; JSON download exports the handoff contract. Import seller data through the existing CLI. No external assets or messages are loaded or sent.

The Python standard-library server binds only to IPv4 loopback, rejects unexpected Host headers, checks HTTP Basic authentication and CSRF tokens, and escapes imported content. This is a local development console, not a production web server; never expose it with a tunnel or reverse proxy. The dashboard itself does not call AI or Telegram. Local HTTP tests exercise auth, cross-origin/CSRF rejection, escaping and draft approval. Total local tests: 26. The previous audit commit passed both GitHub workflows; latest CI remains to be checked.

## Explicitly authorized read-only seller API audit

The new `seller-audit` command is intentionally independent of the CRM and public synthetic pilot. Set these values locally using private secret storage (never share API credentials via chat or commit them):

- `LEAD_TRENDYOL_SELLER_ID`
- `LEAD_TRENDYOL_API_KEY`
- `LEAD_TRENDYOL_API_SECRET`
- `LEAD_TRENDYOL_INTEGRATOR` (defaults to SiyahKare)

With permission from the owner of the exact seller account, run:

```sh
python -m agent seller-audit --days 7 --seller-authorized --allow-live
```

The command requires both flags, uses the official production seller Q&A filter endpoint, validates the 1–14 day date window, and reads pagination totals for WAITING_FOR_ANSWER and ANSWERED with size=1. It does not page through or store question text, answer text, names, or customer IDs. No retries; it stops on HTTP errors, redirects, or malformed status/count responses. Other statuses are excluded; the report is a filtered two-request observation, not an atomic snapshot or total of all customer questions. No automatic import, drafting, prospect contact or CRM mutation. Output contains the seller ID and aggregate business counts; treat it as private. No paid AI calls. Live credentials have not been tested; 34 local lead-agent tests passed using synthetic fixtures.

References: https://developers.trendyol.com/reference/getquestionfilter and https://developers.trendyol.com/v2.0/docs/getting-customer-questions .

## Seller-facing audit report

Generate an explicitly synthetic report locally:

```sh
python -m agent seller-report --demo > example-report.html
```

For a seller-authorized aggregate JSON produced by `seller-audit`, optionally generate a private HTML report with `python -m agent seller-report --input audit.json > seller-report.html`. Use a private directory and restrict file permissions before writing real data. The report validates counts, denominator, ratio, timestamps and scope; it removes seller IDs and ignores message fields. It contains no external assets, tracking, AI calls, or prospect delivery. The input provenance is not independently authenticated. No revenue, ROI, response-time or conversion claim is inferred. Share only with the authorized seller. The public synthetic pilot now exposes `/report` with generated fictional data exclusively; it cannot import JSON or access seller secrets. 38 local tests passed.

## One-command private pilot

```sh
python -m agent doctor
python -m agent seller-pilot --demo --output example-pilot.html
```

Doctor checks only local configuration formats and dependency presence; it never authenticates or proves account permission and never prints environment values. The synthetic report requires no credentials and makes no external calls.

For an authorized seller only, after configuring credentials privately:

```sh
python -m agent seller-pilot --days 7 --seller-authorized --allow-live --output private-report.html
```

This reserves a new owner-only file (mode 0600 on POSIX) before making the two read-only audit requests, refuses to overwrite an existing path, removes incomplete reports on handled errors, and generates HTML directly without storing the raw audit JSON. Use a private trusted directory and share only with the authorized seller. Neither command sends messages, calls a paid AI, or writes to CRM. File access permissions on non-POSIX systems require independent verification. Tests: 42 local lead-agent tests passing. Live seller credentials remain unverified. Public Render demo is not updated by these local-only commands.
