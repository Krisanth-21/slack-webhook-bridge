# Notification format
Exactly one JSON key: text (string). Text format, with literal separators:
Payment received | Transaction: <transaction_id> | Customer: <customer_label> | Amount: <currency> <amount_major_2dp>
Use values from the reconciled database row. amount_minor is integer paise; format amount_major to two decimal places. Encode with a JSON serializer, not manual string concatenation of JSON syntax. Include X-Event-ID separately as HTTP header. Example structure only: {"text":"Payment received | Transaction: TX999 | Customer: Example | Amount: INR 100.00"}.
