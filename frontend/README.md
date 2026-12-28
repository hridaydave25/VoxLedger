# Shopkeeper desk and WhatsApp interaction

From the repository root, with the project's Python environment active, run
`python -m uvicorn frontend.preview:app --app-dir backend` and open http://127.0.0.1:8000.
The preview serves the frontend alongside the existing API. Choose a billing note language and select **Use example** for a local demo.

## Phase 1 MVP

The desk uses plain JavaScript for Phase 1. It runs without a frontend build step.

The shopkeeper enters the sale in the desk. **Extract bill** submits one note to the existing extraction endpoint. **Check intent** is optional and may incur its own provider request. The desk displays the returned items and questions. The shopkeeper can also fill the form manually.

After confirmation, use **Download PDF** to fetch the invoice. If the PDF service rejects the download, the desk shows the reason beside the button.

The desk also formats a short message from the confirmed invoice number, customer and total. Select English, Hindi, Gujarati or Hinglish, enter the recipient in international format, verify permission, then choose **Open WhatsApp draft**. The shopkeeper attaches the available invoice and presses Send in WhatsApp. Opening the link gives no delivery receipt. The number is entered for the current share and included in the WhatsApp link.

## Proposed WhatsApp conversation

The following chat flow is a design for a future connected WhatsApp channel. Only an authorized shopkeeper can act on a draft. Customer replies never approve changes.

| Event | Example shopkeeper reply | Action |
| --- | --- | --- |
| Sale note received | Sharma Fabrics · Cotton · 3 m × ₹150. Where is the supply? | Within state / Between states |
| Multiple actions | I found a bill and a payment. Which should we handle first? | Review bill / Rephrase |
| Missing quantity | How many metres of cotton for Sharma Fabrics? | Accept digits for this item only |
| Rate conflict | You entered ₹250/m. Catalogue rate is ₹150/m. Which rate applies? | ₹250 / ₹150 / Other |
| Review | Sharma Fabrics · Cotton 3 m × ₹150 · Subtotal ₹450 · GST ₹22.50 · Total ₹472.50 | Confirm bill / Edit / Cancel |
| Edit | Which detail should change? | Quantity / Rate / Customer. Show the updated total before approval. |
| Confirmed | Bill {number} confirmed for ₹472.50. Share with Sharma Fabrics at ••••0001? | Share / Check number / Close |
| Cancelled | Draft cancelled. | Start new bill |

Use one question per turn. Bind every action to the active draft and reviewed revision. Reject stale buttons and redisplay current details. A typed “confirm” needs a single active review and the current total visible. Keep confirmation and sharing separate.

### Localized confirmation prompts

| Language | Prompt |
| --- | --- |
| en | Confirm the ₹472.50 bill for Sharma Fabrics? |
| hi | शर्मा फ़ैब्रिक्स का ₹472.50 का बिल पक्का करें? |
| gu | શર્મા ફેબ્રિક્સનું ₹472.50નું બિલ પાકું કરવું છે? |
| hinglish | Sharma Fabrics ka ₹472.50 ka bill confirm karein? |

Use short localized strings with values supplied by the app. The customer sees a greeting, invoice reference and total in the selected language. Keep internal checks and catalogue rates out of customer messages.

### Recovery

- **Unrecognized note** — Keep the original text. Offer the language example and manual entry.
- **Uncertain number** — Show the original wording and ask for digits. Keep unresolved fields blank. Offer invoice-only correction or a spelling suggestion where supported.
- **Stale revision or confirmation timeout** — Reload the saved draft before another action. Show the confirmed reference if the first attempt succeeded.
- **Missing permission or invalid number** — Keep the confirmed bill available and prevent opening the share link.
- **Delivery unclear** — Ask the shopkeeper to check WhatsApp before retrying. For a connected channel, distinguish accepted, delivered and failed using message status events.

For future automated messaging, obtain recipient permission and use an approved template outside the 24-hour service window. The customer's window is independent of the shopkeeper's activity. See [WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy) and [Meta's platform overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview).

## LLM cost per interaction

The [saved evaluation](../evaluation/results/freeform.json) contains 20 successful Gemini 3.5 Flash-Lite requests averaging 467.05 input and 120.90 output tokens. These are historical request measurements. They do not establish the share of messages handled locally or accuracy by language.

Standard USD prices per million tokens used here are $0.30 input and $2.50 output for [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite), and $0.17 input and $0.36 output for [Groq GPT-OSS 20B](https://console.groq.com/docs/model/openai/gpt-oss-20b). Multiply each token count by its corresponding price, sum and divide by one million.

| Scenario | Per interaction | Per 1,000 |
| --- | ---: | ---: |
| Local handling and fixed replies | $0 | $0 |
| One measured-average Gemini request and fixed replies | $0.00044237 | $0.44237 |
| Same request plus one illustrative Groq reply | $0.00049077 | $0.49077 |
| Same request plus one illustrative Gemini reply | $0.00062737 | $0.62737 |

Both illustrative replies assume 200 input and 50 billable output tokens. Actual tokenization and reasoning costs vary. A second model saves about 74% on the generated reply alone versus generating that reply with Gemini. It adds about 11% to the single-request cost compared with fixed replies. Each extra generated turn repeats the additional cost. Estimates exclude retries, optional classification, WhatsApp charges and hosting.

**MVP recommendation** — Use localized templates for questions, review, confirmation and sharing. If 30% of 1,000 notes require one remote request each, estimated LLM spend is $0.133. Treat 30% as an assumption. Evaluate a second conversational model only if users struggle with fixed prompts. Compare cost per completed bill, correction frequency and response time across the four languages.
