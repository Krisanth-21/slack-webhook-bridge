# Transaction Webhook-to-Slack Bridge

A lightweight Python 3.10+ webhook bridge that receives transaction events (`POST /events`), validates and reconciles them against `transactions.sqlite`, and forwards Slack-compatible notifications for successfully paid transactions to a local HTTP receiver (`SLACK_WEBHOOK_URL`).

## Setup

1. Ensure Python 3.10+ is installed.
2. Create and activate a virtual environment:
   - **Windows (PowerShell)**:
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - **macOS / Linux**:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```
3. Install requirements (standard library only; `requirements.txt` is provided for project completeness):
   ```bash
   pip install -r requirements.txt
   ```

## Configuration

Set `SLACK_WEBHOOK_URL` before starting the bridge (see `.env.example`):

- **Windows (PowerShell)**:
  ```powershell
  $env:SLACK_WEBHOOK_URL="http://127.0.0.1:8766/hooks/notify"
  ```
- **macOS / Linux**:
  ```bash
  export SLACK_WEBHOOK_URL=http://127.0.0.1:8766/hooks/notify
  ```

## Running Locally

Open two terminals in `INPUT_FILES/`:

1. **Terminal 1 (Local Receiver)**:
   ```bash
   python receiver.py
   ```
   - Listens on `http://127.0.0.1:8766`
   - Inspect delivered notifications at `http://127.0.0.1:8766/deliveries`

2. **Terminal 2 (Webhook Bridge)**:
   ```bash
   python bridge_starter.py
   ```
   - Listens on `http://127.0.0.1:8765`
   - Health check: `GET http://127.0.0.1:8765/health`
   - Event endpoint: `POST http://127.0.0.1:8765/events`

## Testing

- Import `INPUT_FILES/Postman_Collection.json` into Postman (uses `{{bridge}}` = `http://127.0.0.1:8765`) and run the requests in scenario order.
- See `INPUT_FILES/TEST_SCENARIOS.csv` and `evidence/` for all 14 verified test runs, including duplicate prevention after restart and retry recovery.
