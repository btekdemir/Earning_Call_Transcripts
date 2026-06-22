# Earnings Call Transcript Ingestion Pipeline

Processes earnings call transcripts downloaded manually from S&P Capital IQ Pro
into clean text and a structured **manifest** for integration into FinStreamAI.

Part of the FinMultiHop data-collection effort (US side), alongside the 8-K
(SEC EDGAR) pipeline.

---

## Why this is a *processing* pipeline (read first)

Capital IQ documents are **licensed**, and bulk/automated downloading is
**prohibited** (S&P monitors for misuse). Transcripts are therefore downloaded
**by hand** from the Capital IQ Pro web platform and placed in the raw folders.
This script automates everything afterwards: text extraction, cleaning,
cataloguing, and producing the output schema.

---

## Data source

| | |
|---|---|
| **Provider** | S&P Capital IQ Pro |
| **Content** | Earnings call transcripts (PDF; also handles TXT/DOCX) |
| **API endpoint** | None — manual download from the web platform |
| **Authentication** | Capital IQ Pro account login (credentials kept out of this repo) |
| **Rate limits** | N/A (manual download) |
| **Update frequency** | Manual / periodic (download new transcripts, then re-run) |

---

## Input layout (the raw layer)

One sub-folder per company, inside the folder named in `config.yaml`:

```
Earning_Call_Transcripts/
├── Amd_Transcripts/AMD_2024Q3_transcript.pdf
├── Apple_Transcripts/AAPL_2024Q4_transcript.pdf
└── ...
```

Map each folder to its ticker in `config.yaml` (`folder_to_ticker`). Folders not
mapped fall back to the folder name minus `_Transcripts`, upper-cased.

Recommended filename convention so date/quarter are captured automatically:
`AAPL_2024Q4_transcript.pdf` or `AAPL_2024-05-02_transcript.pdf`.

---

## Run

```bash
pip install -r requirements.txt
python transcripts_ingest.py --config config.yaml
```

Notebook / Colab:

```python
from transcripts_ingest import ingest
ingest(raw_dir="./Earning_Call_Transcripts",
       out_dir="./data/transcripts",
       mapping={"Apple_Transcripts": "AAPL", "Amd_Transcripts": "AMD"})
```

---

## Output schema

Written to `<out_dir>/final/` as `manifest.json` and `manifest.csv`:

| field | description |
|---|---|
| `ticker` | Company ticker |
| `doc_type` | Always `transcript` |
| `source` | `S&P Capital IQ Pro (manual download)` |
| `date` | Date parsed from filename (`YYYY-MM-DD`, if present) |
| `quarter` | Quarter parsed from filename (`YYYYQn`, if present) |
| `raw_path` | Path to the downloaded original PDF |
| `clean_path` | Path to the extracted clean text |
| `char_count` | Length of the extracted text |

---

## Storage layout

```
Earning_Call_Transcripts/<Company>_Transcripts/   # raw originals (licensed)
<out_dir>/intermediate/<TICKER>/...               # extracted clean text (.txt)
<out_dir>/final/manifest.json|csv                 # the catalogue
```

Raw PDFs are retained so extraction can be re-run without re-downloading.

## Logging & resume

Logs to console and `<out_dir>/ingest.log`. Re-runs skip transcripts whose clean
text already exists, so the job resumes gracefully.

## Notes / limitations

- **Never commit the documents** — they are licensed (enforced by `.gitignore`).
- Text quality depends on the source PDF; scanned/image PDFs would need OCR
  (not included here).
- Dependencies are minimal (`PyYAML`, `pdfplumber`, optional `python-docx`).
  Verify versions against the FinStreamAI environment before integration.
