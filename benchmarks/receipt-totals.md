# Receipt Totals

Build a Python HTTP service using the standard library. The service listens on port 8080. It runs without network access beyond its own loopback interface.

## Requirements

- REQ-001. GET /health returns HTTP 200 with JSON {"status":"ok"}.
- REQ-002. POST /total accepts a JSON object containing items, a nonempty array of nonnegative integer amounts in cents. Return HTTP 200 with {"total":SUM}. Zero is valid.
- REQ-003. Invalid input returns HTTP 400 with {"error":"invalid_items"}. Include malformed JSON, missing or empty items, booleans, strings, floating-point values, negative amounts and oversized input. Cap the HTTP body at 8192 bytes.
- REQ-004. Unknown routes return HTTP 404 with {"error":"not_found"} and do not change later totals.

All documented responses have the application/json media type. No state is persisted across requests.
