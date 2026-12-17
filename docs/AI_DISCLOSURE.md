# AI prompts and disclosure

## How the project was made

I directed this project and tested it by hand as a user. The design, code, automated tests, synthetic dataset and documentation were written with Claude Code, an AI coding assistant, working from my instructions.

### My role

- **Scope:** set the goal as the complete brief, with every task and deliverable covered.
- **Technology:** chose Gemini as the language model and set up the API key and Docker.
- **Acceptance:** required the full system to run end to end with PostgreSQL and Gemini before submission.
- **User testing:** uploaded files, followed them through processing, and worked through the review queue.
- **Product changes:** found what was missing or confusing in the review process and had it changed.

### What my testing changed

| What I found | What changed |
|---|---|
| After checking a flagged invoice, there was no way to mark it as correct | Approve action, with the decision recorded |
| There was no way to turn down a duplicate | Reject action, which also clears the warning on the original |
| The review page did not explain what the reviewer should do | Step-by-step guidance and a link to the original file |
| An edited line amount that was off by 1.00 was not flagged | Stricter amount checks |

### Summary of my instructions

This is a summary, not the exact wording.

1. Build the complete system described in the brief, from file processing to the web interface.
2. Use Gemini for the AI extraction.
3. Run everything together with Docker, PostgreSQL and Gemini, see whether it works, and fix what fails.
4. Give the reviewer a way to confirm that an invoice is correct after checking it.
5. Give the reviewer a way to disapprove an invoice, such as a possible duplicate.
6. Explain each part of the system, what it is for, and where the test data comes from.

### Testing

I tested the running application by hand. The automated tests and the accuracy evaluation were written and run by the assistant.

The test invoices are synthetic, so accuracy on real documents is likely to be lower. See the [rules-only](EVALUATION.md) and [Gemini](EVALUATION_GEMINI.md) reports.

## AI inside the application

| Model | Used for | Runs |
|---|---|---|
| Gemini (`gemini-3.5-flash-lite`) | Reading invoice fields and line items from text | Google API |
| RapidOCR | Reading text from scans and images | Locally |
| `bge-small-en-v1.5` | Semantic search | Locally |

Text from PDFs and images is sent to the Gemini API. Spreadsheets are processed locally. Setting `EXTRACTOR=rules` turns Gemini off.

### Safeguards

- Header values and line amounts returned by Gemini must appear in the document text, or they are dropped.
- Values that cannot be confirmed stay empty.
- Validation and arithmetic are done by ordinary code, not by the model.
- Doubtful invoices go to a person for review.
- If Gemini is unavailable, the rule-based extractor is used.

### Extraction prompt

This is the only prompt the application uses (`backend/app/extraction/llm.py`). It runs at temperature 0 with a fixed JSON response schema, and the document text is sent as the user message.

```text
You extract invoice data from document text produced by PDF parsing or OCR.

Rules:
- Return only values that are written in the text. If a field is absent, illegible or you are unsure, return null.
- Never calculate or infer a missing value (for example, do not compute a total from subtotal + tax).
- invoice_number: copy exactly as printed (keep prefixes, dashes and slashes).
- invoice_date: the issue date (not the due date), formatted YYYY-MM-DD. If day/month order is ambiguous, prefer the order used elsewhere in the document and lower the confidence.
- supplier_name: the party issuing the invoice. customer_name: the party billed (Bill To / Customer).
- subtotal, tax, total: plain numbers without symbols or thousands separators. tax is the total tax amount, not the rate.
- currency: ISO 4217 code only when a code or unambiguous symbol appears in the text; otherwise null.
- line_items: one entry per billed row, with description, quantity, unit_price and amount as printed (null where a column is missing).
- confidence: a number from 0 to 1 per field reflecting how clearly the value appears in the text.
```
