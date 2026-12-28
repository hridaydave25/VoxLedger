# Phase 1F billing API

Run from the repository root with one worker. Install backend/requirements.txt in the active virtual environment.

~~~powershell
python -m uvicorn frontend.preview:app --app-dir backend --host 127.0.0.1 --port 8784
~~~

Open [Swagger](http://127.0.0.1:8784/docs) and choose Billing conversation. The existing desk uses the individual draft APIs. A client using process-text should send a note once and use its returned draft directly. Calling the separate draft creation endpoint again creates a second draft.

## Walkthrough

POST /api/v1/process-text with JSON. Use the demo catalogue. Supply type is an explicit shopkeeper selection of INTRA_STATE or INTER_STATE.

~~~json
{"text":"Patel માટે invoice cotton 4m और silk 3m","supply_type":"INTRA_STATE"}
~~~

Read draft.draft_id and draft.revision from the PENDING_CONFIRMATION response. Show the items, price_source, GST, supply type and totals. Substitute the UUID below and send each request separately after review.

~~~json
{"text":"silk 3 nahi 6 karo","draft_id":"<uuid>","expected_revision":1}
~~~

The revised demo subtotal is INR 2700.00 and grand total is INR 2835.00. Display revision 2 before confirming.

~~~json
{"text":"confirm karo","draft_id":"<uuid>","expected_revision":2}
~~~

Open the returned pdf_url on the API origin. Alternatively send cancel karo before confirmation. The server accepts an exact confirmation or cancellation command tied to the reviewed draft and revision. A provider prediction alone cannot close the draft.

## Frontend contract

- HTTP 200 with executed true returns intent, status and draft. Status follows draft.state. INCOMPLETE requires more fields. PENDING_CONFIRMATION requires explicit review. CONFIRMED includes pdf_url. CANCELLED closes editing.
- For edits, use a product name followed by old and new quantity, or specify line number and field, such as line 2 rate 350 nahi 330 or line 1 qty 4 nahi 9. Line numbers start at one. Supply the current draft_id and expected_revision together. Ambiguous matches require review. For other corrections use PATCH /api/v1/invoices/draft/{draft_id} with expected_revision and the complete replacement items array. Include every retained line. Omit unit_price to use catalogue pricing. Explicit null requires clarification.
- HTTP 200 with executed false and status clarify provides clarification_questions and optional review or draft. Display the questions and use review.resolved_items and number_checks where available. Resubmit a corrected complete note and supply type or use the structured review form. Each request carries its own context.
- For choose_action display choices and resubmit the original note with selected_intent set to CREATE_INVOICE to prepare only the invoice. Other business intents return classified placeholders. Greeting and unknown replies include message. A model-proposed close action requires a separate explicit command.
- Errors use FastAPI detail. For 404 check the draft ID and server session. For 409 fetch GET /api/v1/invoices/draft/{draft_id} and review again. For 422 correct the request. For 502 or 503 preserve the text for manual review or retry. Repeating creation can create another draft. Repeating the same terminal decision with its original expected_revision returns the stored decision.
- The API accepts decimal strings. Display totals from the backend. GET /api/v1/invoices/{invoice_id}/pdf serves application/pdf only after confirmation. Demo fonts support Latin text. Unsupported characters can return 422.

## Database integration

The current catalogue and drafts live in memory and reset on restart. Use backend/app/repositories/interfaces.py as the adapter boundary. Scope records to the authenticated business when integrating storage. Persist IDs, revision, state, line quantities and rates, HSN, supply type, component taxes, reviewed totals, customer and seller snapshots, invoice date and number. Preserve four quantity decimals and two money decimals. Round each component independently with Decimal ROUND_HALF_UP. Replace only the expected open revision in a transaction. Enforce one invoice per draft and return the existing invoice on repeated confirmation. Keep confirmed snapshots immutable. Rerun the same billing, PDF and conversation tests for the database adapter.
