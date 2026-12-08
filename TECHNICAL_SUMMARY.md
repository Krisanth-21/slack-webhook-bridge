# Webhook-to-Slack Bridge — Technical Summary

## Overview
This service acts as a reliable gatekeeper between incoming payment webhook events and a Slack-compatible notification receiver. It ensures that only valid, verified, and genuinely paid transactions trigger a notification, and that no notification is ever sent twice for the same event.

## Step-by-Step Trigger Process
1. **Receive Event**: The bridge listens on `http://127.0.0.1:8765/events` for `POST` requests containing a JSON transaction event.
2. **Validate Input**: It checks that the body is valid JSON and contains non-empty strings for `event_id`, `type`, `transaction_id`, and `currency`, plus a positive integer for `amount_minor` (rejecting booleans or strings). Invalid payloads return `400 Bad Request`.
3. **Check for Duplicates**: Before doing anything else, the bridge checks its own persistent SQLite database (`deliveries.sqlite`). If `event_id` was already delivered, it immediately returns `200 OK` (`duplicate`) without forwarding again—even across service restarts.
4. **Filter Event Type**: Only `payment.succeeded` events are eligible. Other valid event types (such as `payment.pending`) are safely ignored with `200 OK` (`skipped`).
5. **Reconcile Against Source Database**: The bridge queries `transactions.sqlite` using a parameterized SQL query (leaving the source database untouched):
   - If the `transaction_id` does not exist → `404 Not Found`.
   - If the `currency` or `amount_minor` does not match the database record → `422 Unprocessable Entity`.
   - If the database `status` is not `paid` → `422 Unprocessable Entity`.
6. **Build & Forward Notification**: Using the reconciled database values, the bridge formats the exact Slack-compatible JSON payload (`{"text": "Payment received | Transaction: ... | Customer: ... | Amount: ..."}`) using `json.dumps` so special characters (quotes, backslashes) are safely escaped. It sends a `POST` request to `SLACK_WEBHOOK_URL` with `Content-Type: application/json`, `X-Event-ID`, and a 3-second timeout (with a brief retry on transient errors).
7. **Handle Failure or Confirm Delivery**:
   - If `SLACK_WEBHOOK_URL` is missing or the receiver fails/times out, the bridge returns `502 Bad Gateway` (`retryable`) and **does not** record the event as delivered, allowing safe retry later.
   - Only after receiving a `2xx` response from the receiver does the bridge record `event_id` in `deliveries.sqlite` and return `200 OK` (`delivered`).

## How to Run It
1. Start the local receiver in `INPUT_FILES/`: `python receiver.py`
2. Set `SLACK_WEBHOOK_URL` (e.g., `http://127.0.0.1:8766/hooks/notify`)
3. Start the bridge in `INPUT_FILES/`: `python bridge_starter.py`

## Test Results (All 14 Scenarios Passed)

| Test ID | Scenario | Expected HTTP | Actual HTTP | Outcome | Notes |
| :--- | :--- | :---: | :---: | :--- | :--- |
| T01 | success | 200 | 200 | delivered | `EV001` delivered for `TX001` |
| T02 | second | 200 | 200 | delivered | `EV002` delivered for `TX002` |
| T03 | pending | 200 | 200 | skipped | `payment.pending` ignored |
| T04 | unknown | 404 | 404 | unknown transaction | `TX099` not in DB |
| T05 | mismatch | 422 | 422 | mismatch | `EV003` amount `1` != DB `15500` |
| T06 | missing | 400 | 400 | invalid | Missing required `type` field |
| T07 | wrong_type | 400 | 400 | invalid | `amount_minor` was string `"15500"` |
| T08 | unpaid | 422 | 422 | not paid | `TX008` status is `pending` |
| T09 | retry | 502 | 502 | retryable | Receiver returned `503` (`RECEIVER_FAIL=1`) |
| T10 | escaped | 200 | 200 | delivered | `TX006` quotes/backslash escaped cleanly |
| T11 | malformed | 400 | 400 | invalid JSON | Truncated JSON rejected |
| T12 | duplicate | 200 | 200 | duplicate prevented | `EV001` resent; not forwarded |
| T13 | restart duplicate | 200 | 200 | duplicate prevented | `EV001` blocked after bridge restart |
| T14 | retry recovery | 200 | 200 | delivered | `EV005R` delivered after receiver restored |
