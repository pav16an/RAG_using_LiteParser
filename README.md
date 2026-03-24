# RAG System

A simple FastAPI-based Retrieval-Augmented Generation (RAG) project for uploading a document, extracting its text, chunking it, retrieving relevant sections, and answering questions from that content.

## What This Project Does

- uploads a file through an API
- extracts text from supported file types
- splits the text into chunks
- retrieves the most relevant chunks for a query
- answers with OpenAI if `OPENAI_API_KEY` is configured
- falls back to retrieved context only if no OpenAI key is set

## Supported File Types

- PDF
- CSV
- XLSX / XLSM
- TXT
- MD
- JSON
- LOG
- images: JPG, JPEG, PNG, GIF, BMP, TIFF, WEBP, SVG
- common Office files: DOC, DOCX, DOCM, ODT, RTF, PPT, PPTX, PPTM, ODP, XLS, ODS

## Tech Stack

- Python
- FastAPI
- OpenAI Python SDK
- EasyOCR
- LiteParse

## Project Structure

```text
app/
  main.py            FastAPI app and API routes
  parser.py          file parsing and OCR flow
  embed.py           chunking and lightweight indexing
  query.py           retrieval and answer generation
  easyocr_server.py  optional OCR server
data/                uploaded files
.env.example         environment template
requirements.txt     Python dependencies
package.json         Node dependencies for LiteParse
```

## Prerequisites

- Python 3.10+ recommended
- Node.js and npm

Optional tools for additional file support:

- LibreOffice for older Office file conversion with LiteParse
- ImageMagick if you want LiteParse to convert image files itself

## 1. Clone The Project

```powershell
git clone https://github.com/YOUR_USERNAME/YOUR_REPO_NAME.git
cd YOUR_REPO_NAME
```

## 2. Create A Virtual Environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\venv\Scripts\Activate.ps1
```

## 3. Install Dependencies

Install Python packages:

```powershell
pip install -r requirements.txt
```

Install Node packages used by LiteParse:

```powershell
npm install
```

## 4. Configure Environment Variables

Create a `.env` file from `.env.example`.

Example:

```env
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=gpt-4.1-mini
LITEPARSE_OCR_SERVER_URL=http://127.0.0.1:8001/ocr
LITEPARSE_OCR_LANGUAGE=en
EASYOCR_GPU=false
EASYOCR_MODULE_PATH=.cache/easyocr
```

Notes:

- `OPENAI_API_KEY` is optional. If it is missing, the app still works and returns retrieved context instead of an LLM-generated answer.
- `LITEPARSE_OCR_SERVER_URL` is optional for image OCR because the app can use local EasyOCR directly.
- `EASYOCR_MODULE_PATH=.cache/easyocr` stores OCR model files inside the project.

## 5. Run The API

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Default app URL:

```text
http://127.0.0.1:8000
```

## API Endpoints

### Health / Home

```http
GET /
```

Response:

```json
{
  "message": "RAG API is running"
}
```

### Upload A File

```http
POST /upload
```

PowerShell example:

```powershell
curl.exe -X POST http://127.0.0.1:8000/upload -F "file=@data/customer_journey.csv"
```

Example response:

```json
{
  "message": "File processed successfully",
  "source": "data/customer_journey.csv"
}
```

### Ask A Question

```http
GET /query?q=your-question
```

PowerShell example:

```powershell
curl.exe "http://127.0.0.1:8000/query?q=What%20does%20this%20document%20say%20about%20customer%20pain%20points%3F"
```

Example response:

```json
{
  "answer": "...",
  "context": ["...", "..."],
  "model": "gpt-4.1-mini",
  "used_llm": true
}
```

## OCR And File Parsing Notes

### Images

Image files are processed in this order:

1. external OCR server if `LITEPARSE_OCR_SERVER_URL` is set
2. local EasyOCR inside the app
3. LiteParse image conversion if ImageMagick is installed

### PDFs

PDF parsing tries LiteParse first, then `pypdf` if available, then a basic local fallback parser.

### Office Files

Older Office-style files handled through LiteParse may require LibreOffice available on `PATH`.

### XLSX / XLSM

These are parsed directly by the app and do not require LibreOffice.

## Optional: Run The OCR Server Separately

This is only needed if you want OCR over HTTP.

```powershell
.\venv\Scripts\python.exe -m uvicorn app.easyocr_server:app --host 127.0.0.1 --port 8001
```

Health check:

```powershell
curl.exe http://127.0.0.1:8001/health
```

## Common Issues

### `OPENAI_API_KEY is not set`

The app will still return relevant retrieved chunks, but it will not generate a final LLM answer.

### Image OCR fails

Check one of these:

- `easyocr`, `pillow`, and `numpy` are installed in the active virtual environment
- `LITEPARSE_OCR_SERVER_URL` points to a running OCR server
- ImageMagick is installed if you want LiteParse-based image conversion

### Office files fail to parse

Install LibreOffice and ensure `soffice` is available on `PATH`.

## Example Workflow

1. Start the API.
2. Upload a document with `POST /upload`.
3. Ask questions with `GET /query?q=...`.
4. Review the answer and returned context.

## GitHub Push Checklist

Before pushing to GitHub:

- keep `.env` private
- keep `.env.example` committed
- keep `venv/`, `env/`, `node_modules/`, and `.cache/` ignored

This project already includes a `.gitignore` for that.
