# SoruPilot Lead Agent

Independent offline foundation; existing app and production deployment are unchanged.

```sh
python -m agent init
python -m agent stats
python -m agent export --format csv
```

SQLite defaults to `data/lead-agent.sqlite3`; keep this database outside version control. Use `--db` before the subcommand to choose another path.

Scoring: 60% unanswered ratio, 25% median delay (48h cap), 15% oldest unanswered delay (72h cap); minimum five questions. Missing delay values contribute zero. These weights are provisional.

Live scan, draft and review commands deliberately fail closed. Next: verify permitted public data access and whether unanswered questions are visible, implement persistent 300-page daily limit and 5–15s delays, stop on CAPTCHA/403/429, redact personal information, add Claude drafts and operator-only Telegram review. No automated prospect outreach. Exclude do_not_contact from all future discovery and drafting paths. No paid calls or deployment authorized by this module.

Tests and live verification remain pending.
