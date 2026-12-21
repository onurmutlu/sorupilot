# SoruPilot Sprint 01 release candidate

## Before deployment
- Verify CI on the exact release SHA, Python 3.11/3.12 and JavaScript syntax.
- Review branch diff and obtain merge approval.
- Confirm persistent SQLite storage, single polling worker, HTTPS and backup/restore rehearsal.
- Configure BOT_TOKEN, WEBAPP_URL, ENCRYPTION_KEY and WEBHOOK_SECRET securely; never commit secrets.
- Configure ADMIN_IDS explicitly. Verify normal users receive 403 on admin metrics.
- Keep Stars disabled until payment sandbox validation. Do not enable paid LLM calls without approval.
- Configure AI_PRICING_JSON with operator-verified rates; estimates are not invoices.
- Use a dedicated test seller and test bot. Never submit test answers to a real customer.

## Acceptance
- Health endpoint responds; unauthorized seller and admin requests rejected.
- Telegram login, tenant isolation, knowledge editing, templates, analytics, CSV, billing and admin views work on mobile.
- Test manual review, uncertain output, duplicate payment, and publication confirmation.
- Confirm no real external calls during offline tests.

## Rollback
Stop polling, preserve database and logs securely, restore verified compatible backup if necessary, redeploy previous known-good SHA. Never restore blindly over newer payment records.

## Release status
Offline CI is not proof of production readiness. Live credentials, hosting, browser acceptance and test seller remain separate gates.
