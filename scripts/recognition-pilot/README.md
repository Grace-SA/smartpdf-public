# Offline-first recognition pilot

This operator CLI evaluates original synthetic page images and detail crops against authored references. It has no web endpoint or arbitrary file argument. The application workers do not import it. Live comparisons use a dedicated project key and the OpenAI Responses endpoint. Each Office file is built locally.

Use Python 3.12 with Pillow 13.0.0, python-docx 1.2.0, openpyxl 3.1.5, python-pptx 1.0.2, pypdfium2 5.15.2 and reportlab 5.1.3. Local OCR uses Tesseract and its English language data. The Chinese fixtures use the repository's licensed Noto Sans SC. Run commands from this directory.

```sh
python -m unittest -v
python evaluate.py --case chinese-table
python evaluate.py --local --case chinese-table
```

The first evaluation uses the reference objects to exercise the exporter. The local trial runs Tesseract or requests structural review. For an authorized live trial, configure the SmartPDF project credential with the macOS login Keychain item `smartpdf-openai-pilot` and account `SmartPDF`, or inject `SMARTPDF_OPENAI_API_KEY` into the evaluation process. Set `SMARTPDF_PILOT_EXPIRES_UTC` to the operator's approved expiry with an explicit timezone. Run the commands below with the same OS account and persistent state directory throughout the trial.

```sh
python evaluate.py --live-synthetic --model gpt-6-luna --case chinese-table
python evaluate.py --rescore --model gpt-6-luna --case chinese-table
```

The live path tries local recognition first. Use `--compare-all` for paired measurements of the same synthetic fixture across models, including one already recognized locally. Each model, protocol and fixture has one billable attempt. A SQLite transaction reserves the maximum allowed charge before transmission. An interrupted or unaccounted attempt retains its reservation. The default lifetime ceiling is USD 8. For the authorized extended trial, set `SMARTPDF_PILOT_BUDGET_USD=40` on the operator process. It uses the same lifetime ledger and includes all earlier charges and outstanding reservations. Preserve the ledger under `~/.local/state/smartpdf-recognition-pilot`. A separate key limit controls other processes using the project credential. No automatic retries, model substitutions, background mode, external tools or uploads through the Files endpoint are used.

The payload contains two inline PNG images. Two input-count measurements isolate the token difference attributable to those images. The metrics report the charged input and output tokens returned by Responses, any separately reported reasoning tokens, the image count difference, elapsed time and the Standard-price estimate. Reasoning tokens are part of output. Missing usage breakdowns remain unknown. The local cost estimate conservatively prices all input at the uncached rate. Confirm final billing on the project's usage statement. The official API documents [token counting](https://developers.openai.com/api/docs/guides/token-counting) and [pricing](https://developers.openai.com/api/docs/pricing).

A completed response must match all reference objects in order, literal text, row and column ownership, spans, and the four ink bounds within eight pixels on a 768 × 512 image. Numeric strings are independently reread from original pixel crops before export. An uncertain result, missing object or mismatched value fails the page. The evaluator reopens the files. Excel preserves literal identifiers and signed amounts. Word uses paragraphs and real table cells. PowerPoint uses a native table when its pixel grid and cell geometry agree, and positioned editable textboxes otherwise. Shapes and cell merges are checked after reopening. The fixture metrics cover these cases only.

The original nine fixtures are synthetic. Six were used for protocol development. The faint bilingual table, skewed ledger and small-decimal table were evaluated after freezing the second prompt. Consumer documents require a separate, explicit cloud opt-in and a local-only path. The API request uses `store=false`; default abuse-monitoring retention may still apply. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

## Source-positioned Office output

Six additional original ledger scans cover three page sizes from the previous geometry regression and three new layouts. The local worker supplies the editable table. Two saved cloud readings must independently reproduce its literal text, structure and cell ownership. The aligner fits the editable table to the measured source grid and reads every numeric field from the full-resolution original pixels. The following offline command replays a three-page synthetic check after collecting both models' readings under the same pilot state directory. Set `PDFWORD_GRID_FONT` to the absolute path of the bundled Noto Sans SC variable font.

```sh
python align_word.py --case portrait-stock --case landscape-stock --case small-stock   --local-docx local-worker.docx --output aligned.docx
```

Three separately authored regression slides exercise prose, an upright table and a skewed table. Set `SMARTPDF_PILOT_SYNTHETIC_SLIDES` to their local directory. The operator must already possess the checksum-pinned originals. The CLI rejects other input bytes. It deskews and segments source ink before recognition. Two Responses readings must agree on all non-space characters, including every digit. When their spacing differs, exactly one reading must match the source glyphs, measured with the pinned font. Native textboxes preserve editability. Source horizontal rules become line shapes.

```sh
python align_slide.py --live-synthetic --case zh-table-skew --output initial.pptx
python align_slide.py --case zh-table-skew --presentation initial.pptx --rendered initial.pdf --output fitted.pptx
python align_slide.py --case zh-table-skew --presentation fitted.pptx --rendered fitted.pdf
```

The PDF in each refinement or verification command is the actual Office-to-PDF rendering of the specified deck. Verify after every refinement. The PDF is supplied offline. Source verification and forward measurement use NumPy 2.3.5 and PyMuPDF 1.28.2. The operator trial has no consumer endpoint. Credit use requires the same lifetime ledger across all fixtures. Linux verification can replay the synthetic readings in a network-isolated worker without a credential.

### Live merged-grid pilot

Run `python run_span_pilot.py --live-synthetic --case customs-ledger --source approved-scan.pdf --output new-evidence-directory` with the same Keychain configuration, expiry and lifetime ledger used by the other pilots. The input must be a single image-only page whose full rendered RGB raster exactly matches the named authored specimen. The API receives only its canonical rendering and crop. A fresh case is required for new calls; the budget ledger retains reservations on uncertain failures.

The parser measures horizontal and vertical ink, confirms a closed rectangular perimeter and determines each cell's physical ownership and spans. Two model readings must agree on each value at its measured position. Local OCR independently reads digits, signs and decimal points. Word and Excel receive native table cells and PowerPoint can receive an editable table. The CLI reopens serialized packages. Desktop Office save/reopen and forward-rendered geometry are separate acceptance steps. The writer has no access to the expected values when deciding to export.

The quarter-turn helper accepts a pinned previously verified slide and source from the same approved trial. It also requires the raw image and the complete displayed page raster to match the target after exactly one quarter turn. It rotates native text and rules into the new page coordinates. The helper does not recognize unrelated scans or create a shared document cache.

### Borderless Excel holdouts

Two new authored scans exercise repeated place names, six-column and four-column tables, signed adjustments and zero-padded identifiers. Supply the matching image-only PDF to the same CLI with `--case freight-reconciliation` or `--case inventory-adjustment`. The operator uses Sol and Astra on each page. Continuous whitespace gutters and ink bands determine the source coordinates. Both models must assign every literal to its independently measured row and column, then a local OCR pass rereads every cell. Ambiguous rows or disagreements stop export. The workbook preserves the printed values as text. The CLI accepts only the approved synthetic raster and has no customer-facing route.

### Private Excel job pilot

The optional Excel worker integration uses a Unix socket. The ordinary upload gateway accepts cloud processing only when the operator sets an absolute `PDF_EXCEL_AI_SOCKET` and the user explicitly selects it for the current file. A local-only job in this pilot reports review for an unverified scan or contradictory native row count. Native tables without a detected conflict continue through the existing extractor. The broker receives the digest, page number, consent flag and, for a disputed native table, its normalized rectangle. The worker uses coordinates from a prepared PDF only after confirming the original page renders identically. It resolves the document from a private operator catalog and checks the source bytes before contacting Responses. It accepts no upload path, URL or arbitrary user file.

Run `python approved_broker.py /absolute/private/reader.sock /absolute/private/manifest.json /absolute/private/evidence` on the credentialed machine with the expiry and shared spending ledger configured. Install PyMuPDF 1.28.2 in addition to the pilot dependencies. Use an owner-only parent directory for the socket. The operator-managed catalog maps a SHA-256 digest to an absolute local `path`, approved one-based `pages` and `rights` (`public-domain`, `authored` or `licensed-for-api`). Review the underlying permission separately for each entry. Keep the catalog, readings, uploads and credentials outside Git. The feature is disabled by default and has no public cloud configuration.

For an ambiguous native table, Sol and Astra assign existing source words to cells independently. Bounds, completeness, ordering and merged ownership are checked before export. For scans both models read the original printed strips. A separate location pass can resolve agreed single-strip transcriptions with wrapped headers. The worker checks the proposed geometry against visible ink. Model disagreement, unsupported geometry, unapproved pages, exhausted budget or a missing broker ends the job with review. A cloud job may incur charges even if the file fails validation or the user cancels after a request is sent. Real Microsoft Excel and independent publisher data are separate release checks.
