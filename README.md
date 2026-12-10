# AlphaX Invoice Capture

Reads PDFs (tax invoices, customer and supplier POs, quotations, delivery notes, material requests) and creates the matching ERPNext document:
Journal Entry, Sales Invoice, Sales Order, Quotation, Delivery Note, Purchase Invoice, Purchase Order, Purchase Receipt, Supplier Quotation, Material Request, plus a Payment Entry.

Reads KSA tax invoice PDFs (bilingual ZATCA layout) and posts them to ERPNext as Journal Entries.
Revenue, expense, VAT, retention and advance accounts are chosen per company by **Account Rules**.

Works with Frappe/ERPNext v15 and v16. No extra Python packages: it uses `pypdf`, which ships with Frappe.

## Install (Frappe Cloud)
1. Push this folder to GitHub and add the app to your bench group.
2. Install it on the site. `after_install` creates one **Invoice Capture Settings** record per company,
   pre-filled with the company's default income and expense accounts and cost center.
3. Set the **Tax ID** on each Company. The app compares it with the VAT numbers on the invoice to pick
   the company and to tell sales invoices from purchase invoices.

## Setup per company: Invoice Capture Settings
| Section | Fields |
|---|---|
| Sales (company is the seller) | Default Income, VAT Output, Retention Receivable, Customer Advance, Other Deductions |
| Purchase (company is the buyer) | Default Expense, VAT Input, Retention Payable, Supplier Advance, Other Deductions |
| Behaviour | Posting date source (Date of Supply / Note Date / Upload Date), auto-create party, auto-create JE, auto-submit, attach PDF to JE, rounding tolerance |

## Account Rules
Every rule has a required **Create** field:
- **Journal Entry**: the rule picks the revenue or expense account for invoice lines.
- **Payment Entry**: the rule picks the Bank / Cash account the money is received into or paid from. Only Bank or Cash accounts are allowed.
- **Party Account**: the rule picks the customer or supplier, the receivable or payable account to debit or credit, or both. Use it when several buyers share one VAT number (group companies), or when one customer is debited to different receivable accounts by project or contract.

How the party is found: Party Account rules first, then an exact name match, then the VAT number. VAT is used only when exactly one customer has that VAT; when several share it, the capture asks for a Party Account rule.
Draft invoices are flagged for review: an invoice no. with a placeholder such as `6020XXXXXX` usually means a calculation sheet.

**Invoice Type** (Both / Sales / Purchase) limits the rule to one direction.
Rules are checked in descending **Priority**, and the first rule that matches wins.

| Match On | Compared with | Example |
|---|---|---|
| Item Description | each invoice line | `Contains` "Editing" → 4120 Post-Production Revenue |
| Party Name / Party VAT | the customer (sales) or supplier (purchase) | `Equals` 310526216710003 → 4150 Insurance Clients Revenue |
| Project / Contract | Project / Contract # printed on the invoice | `Starts With` "PRJ-24" → revenue account + Project |

Match types: Contains, Equals, Starts With, Regex (all case-insensitive). A rule can also set the Cost Center and Project.
Lines that no rule matches use the default account from Settings.
**Save as Rule** on a capture line: when the Journal Entry is created, an `Equals` rule is saved for that description, so the next invoice with that line picks the account automatically.

## Continuous use: no file preparation
Upload the files exactly as you receive them:
- **What you can upload:** single PDFs, ZIP or 7z archives, archives with sub-folders, and archives inside archives.
- **What is skipped:** non-PDF files (Excel, Word, images), with the skipped names listed in the Upload Summary.
- **Re-uploads:** a PDF uploaded before (same file content) is not added again, so you can re-upload a whole monthly folder safely.
- **Same invoice no. again:** if the same invoice no. from the same seller arrives as a different file, it is marked **Duplicate**.
- **Draft sheets:** calculation sheets with placeholder numbers (`6020XXXX`) are flagged and never posted.
- **Errors** (red) block the Journal Entry until fixed on the capture form, for example a missing party or account, totals that don't add up, or a draft number. Edit the capture fields, not the PDF.
- **Warnings** (⚠ orange) need a look, then tick **Accept Warnings**. Examples: same party with the same amount as another invoice, a line table that wasn't recognised, or a guessed direction.
- **Invoice Capture Review** report (button in the list) is the pre-check: one row per invoice with its errors and warnings. Use **Only Not Posted** to see what is left.

## Changing a capture after its document exists
- **Draft document:** save the capture and the draft (JE, invoice, order, …) is rebuilt from it with the same name, and a comment records the update. **Read PDF Again** also works and refreshes the draft.
- **Submitted document:** the capture refuses the change. Use **Actions → Cancel ‹document› & Edit**, which needs cancel permission and is recorded with the user's name. The capture is freed; correct it and create again.
- **Payment Entry exists:** cancel it first.

## Duplicate control
| # | Control | When | Result |
|---|---|---|---|
| 1 | **Same file**: SHA-256 of the PDF content | Upload | Not added again; listed under "Already uploaded" in the Upload Summary |
| 2 | **Same invoice no. from the same seller** (company + direction + document type) already captured or posted through the app | Reading / every save | Status **Duplicate**, creation blocked |
| 3 | **Same invoice no. already in ERPNext outside the app**: JE Reference No. (same party), PI Supplier Invoice No., SO / DN Customer PO No., PR Supplier Delivery Note | Reading / every save | ⚠ warning, needs *Accept Warnings* |
| 4 | **Same party + same total, different invoice no.** (double billing) | Reading / every save | ⚠ warning, needs *Accept Warnings* |
| 5 | **One document per capture**: a second create is refused; Read PDF Again is refused once a document exists | Create | Blocked |
| 6 | **One Payment Entry per capture**, and ERPNext refuses allocation above the outstanding amount | Payment | Blocked |
| 7 | **Audit trail**: version history on every capture, comments when a created document is cancelled or deleted (who, which), comments on every record created automatically | Always | Traceable |

Also turn on **Accounts Settings → Check Supplier Invoice Number Uniqueness**, so that ERPNext itself refuses a duplicate Purchase Invoice entered by hand.

Recommended procedure:
1. Upload → open the **Review Report** (*Only Not Posted*).
2. **Duplicate**: delete the capture. The original is linked in its notes.
3. ⚠ warnings: open the linked document. Tick *Accept Warnings* only when it is genuinely different, for example a receipt JE that reused the invoice no. Accepting is recorded in the version history with the user's name.
4. **Accept Warnings** is a manager decision: only Accounts Manager / System Manager can tick it (Accounts User sees it read-only). Accounts User also cannot delete captures; only managers clear duplicates.

## Which document is created
Each capture has a **Create** field, suggested from the PDF title and the direction (company = seller → Sales, company = buyer → Purchase):

| PDF says | We are seller (Sales) | We are buyer (Purchase) |
|---|---|---|
| Tax Invoice | Settings → *Create From Sales Invoices* (Journal Entry / Sales Invoice) | Settings → *Create From Purchase Invoices* (Journal Entry / Purchase Invoice) |
| Credit / Debit Note | Journal Entry | Journal Entry |
| Purchase Order | Sales Order (customer's PO) | Purchase Order |
| Quotation / Proforma | Quotation | Supplier Quotation |
| Delivery Note / GRN | Delivery Note | Purchase Receipt |
| Material Request | Material Request | Material Request |

Change it on the form, or for many at once with **Actions → Change 'Create' To…**. Then use **Create** on the form, or **Actions → Create Documents** in the list.

Rules and limits:
- **Items:** Sales, purchase and stock documents need an Item on every line. Lines are matched by **Item** rules, then by an Item whose code or name equals the description, then optionally created (Settings → *Auto-create Items*, with item group, UOM and stock flag). Items are created only when the document is created, never just by reading a PDF.
- **VAT** is added as one tax row: *On Net Total* at the invoice rate, or the actual amount when lines have mixed rates. The created document's total must match the PDF total within SAR 1.
- **Warehouse** is taken from the capture, else Settings → Default Warehouse (stock documents and stock items).
- **Payment Entry** can follow a Journal Entry, Sales / Purchase Invoice, or Sales / Purchase Order (as an advance).
- **Journal Entry only:** credit / debit notes, and invoices with retention, advance recoupment, deductions or prepayment VAT.
- **ZATCA:** choosing *Sales Invoice* for invoices already issued outside ERPNext creates a new sales invoice that your ZATCA app may report again. Keep *Journal Entry* for historical sales invoices.
- **Parser:** it is tuned to the KSA bilingual tax-invoice layout. Other layouts (supplier POs, delivery notes) are read on a best-effort basis. When their line table isn't recognised, you get one summary line to correct on the form, and it is flagged ⚠.

## Records created automatically
The app creates these master records on its own:
- **Customers / Suppliers**, when *Auto-create Customer / Supplier* is on.
- **Items**, when *Auto-create Items* is on.
- **Account Rules**, from lines ticked *Save as Rule*.

GL accounts are never created; they always come from your chart of accounts.

Each record it creates is reported in four places:
1. **Bell notification**, plus email per each user's notification settings, to users with the role in Settings → Notifications (default Accounts Manager). The notification links to the new record.
2. **Blue banner** on the Invoice Capture with links to each new record.
3. **Comment** on the new Customer / Supplier / Rule: "Created automatically by Invoice Capture …".
4. **Invoice Capture Review** report → tick **Only With New Records** for the list to check.

## Daily use
1. **Invoice Capture → Upload Invoice PDFs**. Select many PDFs, or one ZIP of PDFs. Each file becomes one capture and is read in the background.
2. The status of each capture shows the result:
   - **Paid**: the Payment Entry has been created.
   - **Parsed**: totals check out and every account is resolved.
   - **Needs Review**: see the Review Notes, for example a missing party, an unmapped line or totals that don't match.
   - **Duplicate**: the same invoice no. from the same seller already has a JE.
   - **Error**: no text layer (scanned PDF), or the company was not detected.
3. Fix any accounts on the lines if needed, then click **Create Journal Entry**. Or select several captures in the list and choose **Actions → Create Journal Entries**.

## Payment Entry
You can create a Payment Entry once the capture's Journal Entry is **submitted**. Use **Create → Payment Entry** on the capture, or **Actions → Create Payment Entries** in the list.
- A sales invoice gives a Receive entry: from the customer's receivable account into the bank. A purchase invoice gives a Pay entry. Credit notes reverse the direction.
- The Bank / Cash account comes from the first matching Payment Entry rule, or else from Settings → Receive Into / Pay From.
- The entry is allocated against the invoice's Journal Entry, with the invoice no. as Reference No.
- The amount defaults to the invoice Due Amount (Incl. VAT). Change **Payment Amount** for a partial payment.
- Settings → **Create Payment Entry After Journal Entry Is Submitted** creates it automatically.
- Cancelling the Payment Entry puts the capture back to JE Created.

## Journal Entry produced (sales invoice)
| Account | Dr | Cr |
|---|---|---|
| Party receivable (Customer) | Due incl. VAT | |
| Retention receivable | Retention | |
| Customer advance | Advance recoupment | |
| Other deductions | Deductions | |
| Revenue account(s), from rules, grouped by account + cost center + project | | Taxable amounts |
| VAT output | | VAT less VAT on prepayment |

- Purchase invoices post the mirror image.
- Credit notes post in reverse, with Voucher Type set to Credit Note.
- Differences within the rounding tolerance go to the company Round Off account.
- The JE stores the invoice no. in Reference No., the line details in its remark, and a link back to the capture. The PDF is attached to the JE.
- Cancelling or deleting the JE puts the capture back into Needs Review.

## Limits
- PDFs must have a text layer. Scanned images are flagged as Error.
- Single currency (company currency).
- If an invoice layout has no recognisable line table, one summary line is created from the totals and flagged for review.

## Development
`python3 verify_tree.py` runs the structural guard. Parser tests are in `alphax_invoice_capture/tests/test_parser.py`.
