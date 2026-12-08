"""Local webhook bridge for reconciling payment events and forwarding Slack notifications."""

import json
import logging
import os
import sqlite3
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("webhook_bridge")

DB = Path(__file__).with_name("transactions.sqlite")
STATE_DB = Path(__file__).with_name("deliveries.sqlite")
REQUEST_TIMEOUT_SECONDS = 3.0
MAX_DELIVERY_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 0.5


def init_state_db() -> None:
    """Initialize the persistent SQLite database for delivered event IDs."""
    with sqlite3.connect(STATE_DB) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS delivered_events (
                event_id TEXT PRIMARY KEY,
                delivered_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def is_event_delivered(event_id: str) -> bool:
    """Return True if the given event_id has already been delivered."""
    init_state_db()
    with sqlite3.connect(STATE_DB) as conn:
        row = conn.execute(
            "SELECT 1 FROM delivered_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
    return row is not None


def mark_event_delivered(event_id: str) -> None:
    """Persist a successfully delivered event_id."""
    init_state_db()
    with sqlite3.connect(STATE_DB) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO delivered_events (event_id) VALUES (?)",
            (event_id,),
        )


def validate_event(event: Any) -> tuple[bool, str]:
    """Validate incoming event structure and field types."""
    if not isinstance(event, dict):
        return False, "event payload must be a JSON object"

    required_strings = ("event_id", "type", "transaction_id", "currency")
    for field in required_strings:
        value = event.get(field)
        if not isinstance(value, str) or not value.strip():
            return False, f"field '{field}' must be a non-empty string"

    amount_minor = event.get("amount_minor")
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor <= 0:
        return False, "field 'amount_minor' must be a positive integer"

    return True, ""


def fetch_transaction(transaction_id: str) -> dict[str, Any] | None:
    """Fetch a transaction row from the source SQLite database."""
    with sqlite3.connect(DB) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT transaction_id, amount_minor, currency, status, customer_label
            FROM transactions
            WHERE transaction_id = ?
            """,
            (transaction_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def build_slack_payload(tx_row: dict[str, Any]) -> dict[str, str]:
    """Build the Slack-compatible notification payload from a reconciled DB row."""
    amount_major = f"{tx_row['amount_minor'] / 100:.2f}"
    text = (
        f"Payment received | Transaction: {tx_row['transaction_id']} | "
        f"Customer: {tx_row['customer_label']} | "
        f"Amount: {tx_row['currency']} {amount_major}"
    )
    return {"text": text}


def forward_notification(webhook_url: str, event_id: str, payload: dict[str, str]) -> tuple[bool, str]:
    """POST the notification payload to the configured webhook URL with retry."""
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Event-ID": event_id,
    }

    last_error = "unknown delivery error"
    for attempt in range(1, MAX_DELIVERY_ATTEMPTS + 1):
        req = urllib.request.Request(webhook_url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
                if 200 <= resp.status < 300:
                    return True, ""
                last_error = f"unexpected HTTP status {resp.status}"
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}: {exc.reason}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = f"connection error: {exc}"

        logger.warning(
            "Delivery attempt %d/%d failed for event_id=%s: %s",
            attempt,
            MAX_DELIVERY_ATTEMPTS,
            event_id,
            last_error,
        )
        if attempt < MAX_DELIVERY_ATTEMPTS:
            time.sleep(RETRY_BACKOFF_SECONDS)

    return False, last_error


def process_event(event: Any) -> tuple[int, dict[str, Any]]:
    """Validate, reconcile, format, and deliver a transaction webhook event."""
    is_valid, error_msg = validate_event(event)
    if not is_valid:
        logger.warning("Validation failed: %s", error_msg)
        return 400, {"error": error_msg}

    event_id: str = event["event_id"]
    event_type: str = event["type"]
    transaction_id: str = event["transaction_id"]

    if is_event_delivered(event_id):
        logger.info("Duplicate event_id=%s ignored", event_id)
        return 200, {"status": "duplicate", "event_id": event_id}

    if event_type != "payment.succeeded":
        logger.info("Skipping non-eligible event_id=%s type=%s", event_id, event_type)
        return 200, {"status": "skipped", "reason": f"event type '{event_type}' is not eligible"}

    tx_row = fetch_transaction(transaction_id)
    if tx_row is None:
        logger.warning("Unknown transaction_id=%s for event_id=%s", transaction_id, event_id)
        return 404, {"error": f"unknown transaction '{transaction_id}'"}

    if tx_row["currency"] != event["currency"] or tx_row["amount_minor"] != event["amount_minor"]:
        logger.warning(
            "Mismatch for transaction_id=%s event_id=%s",
            transaction_id,
            event_id,
        )
        return 422, {"error": "transaction amount or currency mismatch"}

    if tx_row["status"] != "paid":
        logger.info(
            "Transaction %s has status=%s (not paid); rejecting event_id=%s",
            transaction_id,
            tx_row["status"],
            event_id,
        )
        return 422, {"error": f"transaction status is '{tx_row['status']}', expected 'paid'"}

    webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        logger.error("SLACK_WEBHOOK_URL is not set; cannot deliver event_id=%s", event_id)
        return 502, {"status": "retryable", "error": "SLACK_WEBHOOK_URL is not configured"}

    payload = build_slack_payload(tx_row)
    delivered, delivery_error = forward_notification(webhook_url, event_id, payload)
    if not delivered:
        logger.error("Failed to deliver event_id=%s: %s", event_id, delivery_error)
        return 502, {"status": "retryable", "error": delivery_error}

    mark_event_delivered(event_id)
    logger.info("Delivered event_id=%s for transaction_id=%s", event_id, transaction_id)
    return 200, {"status": "delivered", "event_id": event_id}


class Handler(BaseHTTPRequestHandler):
    """HTTP request handler for the webhook bridge."""

    def reply(self, status: int, data: dict[str, Any]) -> None:
        """Send a JSON HTTP response."""
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Handle GET /health."""
        if self.path == "/health":
            self.reply(200, {"status": "ready"})
        else:
            self.reply(404, {})

    def do_POST(self) -> None:
        """Handle POST /events."""
        if self.path != "/events":
            self.reply(404, {})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)
            event = json.loads(raw_body)
        except (ValueError, TypeError):
            self.reply(400, {"error": "invalid JSON"})
            return
        status, body = process_event(event)
        self.reply(status, body)


if __name__ == "__main__":
    init_state_db()
    logger.info("Starting webhook bridge on http://127.0.0.1:8765")
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
