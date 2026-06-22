"""
transcripts_ingest.py
=====================
Process manually-downloaded earnings call transcripts (PDFs from S&P Capital IQ
Pro) into clean text + a structured manifest for integration into FinStreamAI.

WHY MANUAL DOWNLOAD: Capital IQ documents are licensed and bulk/automated
downloading is prohibited (S&P monitors for misuse). Transcripts are therefore
downloaded by hand from the Capital IQ Pro web platform and dropped into the
raw folders. This script automates everything after that: text extraction,
cleaning, cataloguing, and producing the output schema.

Expected input layout (one sub-folder per company):

    Earning_Call_Transcripts/
    |- Amd_Transcripts/*.pdf
    |- Apple_Transcripts/*.pdf
    |- ...

See README.md for full documentation.
"""

import csv
import json
import logging
import os
import re

import yaml

log = logging.getLogger("transcripts_ingest")

SUPPORTED_EXT = {".pdf", ".txt", ".docx"}


# --------------------------------------------------------------------------- #
# Config & logging
# --------------------------------------------------------------------------- #

def load_config(path="config.yaml"):
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def setup_logging(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(out_dir, "ingest.log")
    log.setLevel(logging.INFO)
    log.handlers.clear()
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    for handler in (logging.FileHandler(log_path, encoding="utf-8"),
                    logging.StreamHandler()):
        handler.setFormatter(fmt)
        log.addHandler(handler)
    log.info("Logging to %s", log_path)


# --------------------------------------------------------------------------- #
# Ticker resolution
# --------------------------------------------------------------------------- #

def folder_to_ticker(folder_name, mapping):
    """Resolve a raw sub-folder name to a ticker.

    Uses the explicit config mapping first; otherwise falls back to the folder
    name with a trailing '_Transcripts' stripped and upper-cased.
    """
    if folder_name in mapping:
        return mapping[folder_name]
    base = re.sub(r"_?transcripts?$", "", folder_name, flags=re.IGNORECASE)
    return base.upper()


# --------------------------------------------------------------------------- #
# Text extraction
# --------------------------------------------------------------------------- #

def extract_text(path):
    """Extract plain text from a transcript document. Returns "" on failure."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            return _extract_pdf(path)
        if ext == ".txt":
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                return fh.read()
        if ext == ".docx":
            return _extract_docx(path)
    except Exception as exc:  # noqa: BLE001 - log and continue, never crash a run
        log.warning("    extract failed: %s (%s)", os.path.basename(path), exc)
    return ""


def _extract_pdf(path):
    import pdfplumber
    parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n".join(parts)


def _extract_docx(path):
    import docx
    document = docx.Document(path)
    return "\n".join(p.text for p in document.paragraphs)


def clean_text(text):
    """Light normalisation: collapse trailing spaces and excess blank lines."""
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_metadata(filename):
    """Best-effort date / quarter from the filename.

    Recommended naming, e.g.: AAPL_2024Q4_transcript.pdf  or
    AAPL_2024-05-02_transcript.pdf
    """
    date, quarter = "", ""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", filename)
    if m:
        date = m.group(1)
    q = re.search(r"(\d{4})\s*[Qq]([1-4])", filename)
    if q:
        quarter = f"{q.group(1)}Q{q.group(2)}"
    return date, quarter


# --------------------------------------------------------------------------- #
# Ingestion
# --------------------------------------------------------------------------- #

def ingest(raw_dir, out_dir, mapping):
    """Walk raw_dir/<company-folder>/, extract text, build a manifest.

    Layout written:
        <out_dir>/intermediate/<TICKER>/...   extracted clean text (.txt)
        <out_dir>/final/manifest.json|csv     the catalogue (output schema)
    The original PDFs in raw_dir are the retained raw layer.
    """
    inter_dir = os.path.join(out_dir, "intermediate")
    final_dir = os.path.join(out_dir, "final")
    for d in (inter_dir, final_dir):
        os.makedirs(d, exist_ok=True)

    if not os.path.isdir(raw_dir):
        raise FileNotFoundError(f"raw_dir not found: {raw_dir}")

    manifest = []
    for folder in sorted(os.listdir(raw_dir)):
        src_dir = os.path.join(raw_dir, folder)
        if not os.path.isdir(src_dir):
            continue
        ticker = folder_to_ticker(folder, mapping)
        log.info("[%s] folder '%s'", ticker, folder)

        for fname in sorted(os.listdir(src_dir)):
            if os.path.splitext(fname)[1].lower() not in SUPPORTED_EXT:
                continue
            rec = _process_file(ticker, src_dir, fname, inter_dir)
            if rec:
                manifest.append(rec)
        _write_manifest(manifest, final_dir)  # save per folder (resume-safe)

    log.info("Done. %d transcripts catalogued under %s", len(manifest), final_dir)
    return manifest


def _process_file(ticker, src_dir, fname, inter_dir):
    raw_path = os.path.join(src_dir, fname)
    stem = os.path.splitext(fname)[0]
    clean_path = os.path.join(inter_dir, ticker, f"transcript__{stem}.txt")

    if os.path.exists(clean_path) and os.path.getsize(clean_path) > 0:
        log.info("    skip (done): %s", fname)
        with open(clean_path, "r", encoding="utf-8") as fh:
            char_count = len(fh.read())
    else:
        text = clean_text(extract_text(raw_path))
        if not text:
            log.warning("    no text extracted: %s", fname)
            return None
        os.makedirs(os.path.dirname(clean_path), exist_ok=True)
        with open(clean_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        char_count = len(text)
        log.info("    extracted: %s (%d chars)", fname, char_count)

    date, quarter = parse_metadata(fname)
    return {
        "ticker": ticker,
        "doc_type": "transcript",
        "source": "S&P Capital IQ Pro (manual download)",
        "date": date,
        "quarter": quarter,
        "raw_path": raw_path,
        "clean_path": clean_path,
        "char_count": char_count,
    }


def _write_manifest(manifest, final_dir):
    os.makedirs(final_dir, exist_ok=True)
    with open(os.path.join(final_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    if manifest:
        with open(os.path.join(final_dir, "manifest.csv"), "w", newline="",
                  encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(manifest[0].keys()))
            writer.writeheader()
            writer.writerows(manifest)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def run(config_path="config.yaml"):
    cfg = load_config(config_path)
    raw_dir = cfg["storage"]["raw_dir"]
    out_dir = cfg["storage"]["out_dir"]
    mapping = cfg["collection"].get("folder_to_ticker", {}) or {}
    setup_logging(out_dir)
    return ingest(raw_dir, out_dir, mapping)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Process downloaded earnings call transcripts into text + manifest.")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()
    run(args.config)
