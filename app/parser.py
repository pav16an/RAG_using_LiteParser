from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

import httpx

from app.config import load_env_file


load_env_file()

WORD_BREAK_THRESHOLD = -120
SPECIAL_GLYPHS = {
    "\x0c": "fi",
}
TEXT_FILE_SUFFIXES = {".txt", ".md", ".json", ".log"}
IMAGE_FILE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp", ".svg"}
OFFICE_FILE_SUFFIXES = {
    ".doc",
    ".docx",
    ".docm",
    ".odt",
    ".rtf",
    ".ppt",
    ".pptx",
    ".pptm",
    ".odp",
    ".xls",
    ".ods",
}


def _clean_text(text: str) -> str:
    text = text.replace("\r", "\n")
    text = text.replace("•", "\n- ")
    text = text.replace("—", " - ")
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    return text.strip()


def _normalize_pdf_text(text: str) -> str:
    for source, replacement in SPECIAL_GLYPHS.items():
        text = text.replace(source, replacement)
    text = re.sub(r"[\x00-\x08\x0b\x0e-\x1f]", "", text)
    return text


def _decode_pdf_literal(raw: str) -> str:
    chars: list[str] = []
    index = 0
    mapping = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\x0c",
        "(": "(",
        ")": ")",
        "\\": "\\",
    }

    while index < len(raw):
        char = raw[index]
        if char != "\\":
            chars.append(char)
            index += 1
            continue

        index += 1
        if index >= len(raw):
            break

        escaped = raw[index]
        if escaped in mapping:
            chars.append(mapping[escaped])
            index += 1
            continue

        if escaped in "\r\n":
            if escaped == "\r" and index + 1 < len(raw) and raw[index + 1] == "\n":
                index += 1
            index += 1
            continue

        if escaped in "01234567":
            digits = escaped
            index += 1
            for _ in range(2):
                if index < len(raw) and raw[index] in "01234567":
                    digits += raw[index]
                    index += 1
                else:
                    break
            chars.append(chr(int(digits, 8)))
            continue

        chars.append(escaped)
        index += 1

    return _normalize_pdf_text("".join(chars))


def _consume_literal(content: str, start: int) -> tuple[str, int]:
    depth = 1
    index = start + 1
    buffer: list[str] = []

    while index < len(content) and depth > 0:
        char = content[index]

        if char == "\\":
            buffer.append(char)
            if index + 1 < len(content):
                buffer.append(content[index + 1])
                index += 2
                continue

        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                index += 1
                break

        if depth > 0:
            buffer.append(char)
        index += 1

    return _decode_pdf_literal("".join(buffer)), index


def _consume_hex_string(content: str, start: int) -> tuple[str, int]:
    end = content.find(">", start + 1)
    if end == -1:
        return "", len(content)

    hex_data = "".join(content[start + 1 : end].split())
    if len(hex_data) % 2:
        hex_data += "0"

    try:
        decoded = bytes.fromhex(hex_data).decode("latin-1", errors="ignore")
    except ValueError:
        decoded = ""

    return _normalize_pdf_text(decoded), end + 1


def _consume_number(content: str, start: int) -> tuple[float | None, int]:
    match = re.match(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", content[start:])
    if not match:
        return None, start + 1

    return float(match.group(0)), start + len(match.group(0))


def _consume_array(content: str, start: int) -> tuple[str, int]:
    index = start + 1
    parts: list[str] = []
    pending_space = False

    while index < len(content):
        char = content[index]

        if char == "]":
            index += 1
            break

        if char.isspace():
            index += 1
            continue

        if char == "(":
            literal, index = _consume_literal(content, index)
            if literal:
                if pending_space and parts and not parts[-1].endswith((" ", "\n")):
                    parts.append(" ")
                parts.append(literal)
                pending_space = False
            continue

        if char == "<":
            hex_text, index = _consume_hex_string(content, index)
            if hex_text:
                if pending_space and parts and not parts[-1].endswith((" ", "\n")):
                    parts.append(" ")
                parts.append(hex_text)
                pending_space = False
            continue

        if char in "+-.0123456789":
            value, index = _consume_number(content, index)
            if value is not None and value <= WORD_BREAK_THRESHOLD:
                pending_space = True
            continue

        index += 1

    return "".join(parts), index


def _extract_text_from_block(block: str) -> list[str]:
    lines: list[str] = []
    index = 0

    while index < len(block):
        char = block[index]

        if char == "[":
            text, next_index = _consume_array(block, index)
            trailer = block[next_index:].lstrip()
            if trailer.startswith("TJ") and text.strip():
                lines.append(text.strip())
                index = next_index + len(block[next_index:]) - len(trailer) + 2
                continue

        if char == "(":
            text, next_index = _consume_literal(block, index)
            trailer = block[next_index:].lstrip()
            if (trailer.startswith("Tj") or trailer.startswith("'") or trailer.startswith('"')) and text.strip():
                lines.append(text.strip())
                index = next_index + len(block[next_index:]) - len(trailer) + 1
                continue

        if char == "<" and index + 1 < len(block) and block[index + 1] != "<":
            text, next_index = _consume_hex_string(block, index)
            trailer = block[next_index:].lstrip()
            if (trailer.startswith("Tj") or trailer.startswith("'") or trailer.startswith('"')) and text.strip():
                lines.append(text.strip())
                index = next_index + len(block[next_index:]) - len(trailer) + 1
                continue

        index += 1

    return lines


def _extract_flate_stream_text(payload: bytes) -> list[str]:
    lines: list[str] = []

    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", payload, re.DOTALL):
        stream = match.group(1).strip(b"\r\n")
        try:
            decompressed = zlib.decompress(stream).decode("latin-1", errors="ignore")
        except zlib.error:
            continue

        for block in re.findall(r"BT(.*?)ET", decompressed, re.DOTALL):
            lines.extend(_extract_text_from_block(block))

    return lines


def _extract_ascii_runs(payload: bytes, minimum_length: int = 6) -> list[str]:
    pattern = rb"[A-Za-z0-9][A-Za-z0-9\s,\.\-\:\;\(\)\'\"\/]{%d,}" % (minimum_length - 1)
    matches = re.findall(pattern, payload)
    return [_clean_text(match.decode("latin-1", errors="ignore")) for match in matches]


def _extract_with_pypdf(path: Path) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    text = "\n\n".join(page for page in pages if page)
    return _clean_text(text) or None


def _find_liteparse_cli() -> str | None:
    local_candidates = [
        Path("node_modules/.bin/liteparse.cmd"),
        Path("node_modules/.bin/liteparse"),
        Path("node_modules/.bin/lit.cmd"),
        Path("node_modules/.bin/lit"),
    ]
    for candidate in local_candidates:
        if candidate.is_file():
            return str(candidate)

    path_candidates = [
        shutil.which("liteparse.cmd"),
        shutil.which("liteparse"),
        shutil.which("lit.cmd"),
        shutil.which("lit"),
    ]
    for candidate in path_candidates:
        if candidate:
            return candidate

    return None


def _get_ocr_server_url() -> str | None:
    return (
        os.getenv("LITEPARSE_OCR_SERVER_URL")
        or os.getenv("EASYOCR_SERVER_URL")
        or os.getenv("OCR_SERVER_URL")
    )


def _get_ocr_language() -> str:
    return os.getenv("LITEPARSE_OCR_LANGUAGE", "en")


def _has_command(command_name: str) -> bool:
    return bool(shutil.which(command_name))


def _find_local_tessdata_dir() -> str | None:
    candidates = [
        Path("node_modules/@tesseract.js-data/eng/4.0.0_best_int"),
        Path("node_modules/@tesseract.js-data/eng/4.0.0"),
    ]

    for candidate in candidates:
        traineddata = candidate / "eng.traineddata"
        if traineddata.is_file():
            return str(candidate.resolve())

    return None


def _run_liteparse(path: Path, *, use_ocr: bool) -> str | None:
    cli_path = _find_liteparse_cli()
    if not cli_path:
        return None

    cmd = [
        cli_path,
        "parse",
        str(path.resolve()),
        "--format",
        "json",
        "-q",
    ]
    if not use_ocr:
        cmd.append("--no-ocr")
    else:
        cmd.extend(["--ocr-language", _get_ocr_language()])

        ocr_server_url = _get_ocr_server_url()
        if ocr_server_url:
            cmd.extend(["--ocr-server-url", ocr_server_url])

    env = os.environ.copy()
    tessdata_dir = _find_local_tessdata_dir()
    if use_ocr and tessdata_dir and not _get_ocr_server_url():
        env.setdefault("TESSDATA_PREFIX", tessdata_dir)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=120,
            check=False,
            env=env,
        )
    except OSError:
        return None
    except subprocess.TimeoutExpired:
        return None

    if result.returncode != 0 or not result.stdout.strip():
        return None

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None

    pages = [page.get("text", "").strip() for page in payload.get("pages", []) if page.get("text")]
    text = _clean_text("\n\n".join(pages))
    return text or None


def _extract_with_liteparse(path: Path) -> str | None:
    text = _run_liteparse(path, use_ocr=False)
    if text:
        return text

    return _run_liteparse(path, use_ocr=True)


def _extract_image_with_ocr_server(path: Path) -> str | None:
    ocr_server_url = _get_ocr_server_url()
    if not ocr_server_url:
        return None

    try:
        with path.open("rb") as handle:
            response = httpx.post(
                ocr_server_url,
                files={"file": (path.name, handle, "application/octet-stream")},
                data={"language": _get_ocr_language()},
                timeout=120.0,
            )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return None

    results = payload.get("results", [])
    if not isinstance(results, list) or not results:
        return None

    def _sort_key(item: dict) -> tuple[float, float]:
        bbox = item.get("bbox") or [0, 0, 0, 0]
        if len(bbox) != 4:
            return (0.0, 0.0)
        return (float(bbox[1]), float(bbox[0]))

    ordered_lines = [
        str(item.get("text", "")).strip()
        for item in sorted(results, key=_sort_key)
        if str(item.get("text", "")).strip()
    ]
    text = _clean_text("\n".join(ordered_lines))
    return text or None


def _extract_image_with_local_easyocr(path: Path) -> tuple[str | None, str | None]:
    try:
        from app.easyocr_utils import extract_image_ocr_results
    except ImportError:
        return None, "The local EasyOCR helper could not be imported."

    try:
        results = extract_image_ocr_results(path.read_bytes(), _get_ocr_language())
    except (RuntimeError, ValueError) as exc:
        return None, str(exc)

    ordered_lines = [
        str(item.get("text", "")).strip()
        for item in results
        if str(item.get("text", "")).strip()
    ]
    text = _clean_text("\n".join(ordered_lines))
    if text:
        return text, None

    return None, "EasyOCR did not detect any readable text in the image."


def _extract_with_liteparse_for_suffix(path: Path, suffix: str) -> str:
    if suffix in IMAGE_FILE_SUFFIXES:
        text = _extract_image_with_ocr_server(path)
        if text:
            return text

        text, easyocr_error = _extract_image_with_local_easyocr(path)
        if text:
            return text

        if not _has_command("magick"):
            raise ValueError(
                "Could not extract text from this image. Configure LITEPARSE_OCR_SERVER_URL for the OCR server, "
                "or rely on the local EasyOCR fallback by keeping easyocr, pillow, and numpy installed in the active venv. "
                f"Last local OCR error: {easyocr_error or 'ImageMagick is also not installed.'} "
                "If you want LiteParse image conversion instead, install ImageMagick and restart your terminal."
            )

        text = _run_liteparse(path, use_ocr=True)
        if text:
            return text

        raise ValueError(
            "Could not extract text from this image. Make sure the OCR server is running, or that local EasyOCR is installed correctly, "
            f"or install ImageMagick for LiteParse image conversion. Last local OCR error: {easyocr_error or 'none'}"
        )

    if suffix in OFFICE_FILE_SUFFIXES:
        if not _has_command("soffice"):
            raise ValueError(
                "LibreOffice is required for Office files with LiteParse. Install LibreOffice and make sure 'soffice' is on PATH."
            )

        text = _run_liteparse(path, use_ocr=False)
        if text:
            return text

        text = _run_liteparse(path, use_ocr=True)
        if text:
            return text

        raise ValueError(
            "LiteParse could not extract text from this Office file. Make sure LibreOffice is available and your EasyOCR server is running."
        )

    raise ValueError(f"LiteParse handling is not configured for files like: {path.name}")


def _looks_like_gibberish(text: str) -> bool:
    if not text.strip():
        return True

    printable_ratio = sum(1 for char in text if char == "\n" or 32 <= ord(char) <= 126) / max(len(text), 1)
    words = re.findall(r"[A-Za-z]{3,}", text)
    suspicious_chars = len(re.findall(r"[^\x09\x0A\x0D\x20-\x7E]", text))

    if printable_ratio < 0.85:
        return True
    if suspicious_chars > max(10, len(text) * 0.02):
        return True
    if len(words) < 20:
        return True

    return False


def _extract_without_dependencies(path: Path) -> str:
    payload = path.read_bytes()
    lines = _extract_flate_stream_text(payload)
    if lines:
        text = _clean_text("\n".join(line for line in lines if line))
        if text and not _looks_like_gibberish(text):
            return text

    candidates = _extract_ascii_runs(payload)
    text = _clean_text(" ".join(part for part in candidates if part))
    if not text or _looks_like_gibberish(text):
        raise ValueError(
            "Could not extract readable text from the PDF. This file likely needs OCR, so make sure LiteParse OCR data is installed or use a text-based PDF."
        )
    return text


def extract_text_from_pdf(file_path: str | Path) -> str:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    text = _extract_with_liteparse(path)
    if text:
        return text

    text = _extract_with_pypdf(path)
    if text:
        return text

    return _extract_without_dependencies(path)


def _extract_text_from_csv(path: Path) -> str:
    rows: list[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        for row in reader:
            cleaned = [cell.strip() for cell in row if cell.strip()]
            if cleaned:
                rows.append(", ".join(cleaned))

    text = _clean_text("\n".join(rows))
    if not text:
        raise ValueError(f"Could not extract readable text from CSV: {path.name}")
    return text


def _extract_text_from_plain_file(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = path.read_text(encoding=encoding)
            cleaned = _clean_text(text)
            if cleaned:
                return cleaned
        except UnicodeDecodeError:
            continue

    raise ValueError(f"Could not extract readable text from file: {path.name}")


def _xlsx_column_label(index: int) -> str:
    label = []
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        label.append(chr(65 + remainder))
    return "".join(reversed(label))


def _extract_text_from_xlsx(path: Path) -> str:
    if path.stat().st_size == 0:
        raise ValueError(f"The uploaded spreadsheet is empty: {path.name}")
    if not zipfile.is_zipfile(path):
        raise ValueError(f"The uploaded spreadsheet is not a valid .xlsx/.xlsm file: {path.name}")

    namespace = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "pkg": "http://schemas.openxmlformats.org/package/2006/relationships",
    }

    with zipfile.ZipFile(path) as archive:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("main:si", namespace):
                text_parts = [node.text or "" for node in item.findall(".//main:t", namespace)]
                shared_strings.append("".join(text_parts).strip())

        sheet_names: dict[str, str] = {}
        workbook_xml = "xl/workbook.xml"
        workbook_rels_xml = "xl/_rels/workbook.xml.rels"
        if workbook_xml in archive.namelist() and workbook_rels_xml in archive.namelist():
            workbook_root = ET.fromstring(archive.read(workbook_xml))
            rels_root = ET.fromstring(archive.read(workbook_rels_xml))

            rel_targets = {
                rel.attrib.get("Id"): rel.attrib.get("Target", "")
                for rel in rels_root.findall("pkg:Relationship", namespace)
            }

            for sheet in workbook_root.findall("main:sheets/main:sheet", namespace):
                rel_id = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                name = sheet.attrib.get("name", "Sheet")
                target = rel_targets.get(rel_id, "")
                if target:
                    normalized = target.replace("\\", "/")
                    if not normalized.startswith("xl/"):
                        normalized = f"xl/{normalized.lstrip('/')}"
                    sheet_names[normalized] = name

        rows_output: list[str] = []
        worksheet_paths = sorted(
            name for name in archive.namelist() if name.startswith("xl/worksheets/") and name.endswith(".xml")
        )

        for worksheet_path in worksheet_paths:
            sheet_name = sheet_names.get(worksheet_path, Path(worksheet_path).stem)
            worksheet_root = ET.fromstring(archive.read(worksheet_path))

            sheet_rows: list[str] = []
            for row in worksheet_root.findall(".//main:sheetData/main:row", namespace):
                cell_values: dict[int, str] = {}

                for cell in row.findall("main:c", namespace):
                    cell_ref = cell.attrib.get("r", "")
                    letters = "".join(char for char in cell_ref if char.isalpha())
                    column_index = 0
                    for char in letters:
                        column_index = column_index * 26 + (ord(char.upper()) - 64)

                    cell_type = cell.attrib.get("t")
                    value = ""

                    if cell_type == "s":
                        raw = cell.findtext("main:v", default="", namespaces=namespace).strip()
                        if raw.isdigit():
                            idx = int(raw)
                            if 0 <= idx < len(shared_strings):
                                value = shared_strings[idx]
                    elif cell_type == "inlineStr":
                        text_parts = [node.text or "" for node in cell.findall(".//main:is//main:t", namespace)]
                        value = "".join(text_parts).strip()
                    else:
                        value = cell.findtext("main:v", default="", namespaces=namespace).strip()

                    if value:
                        key = column_index if column_index > 0 else len(cell_values) + 1
                        cell_values[key] = value

                if cell_values:
                    ordered_values = [
                        f"{_xlsx_column_label(column)}: {cell_values[column]}" for column in sorted(cell_values)
                    ]
                    sheet_rows.append(" | ".join(ordered_values))

            if sheet_rows:
                rows_output.append(f"[Sheet: {sheet_name}]")
                rows_output.extend(sheet_rows)

    text = _clean_text("\n".join(rows_output))
    if not text:
        raise ValueError(f"Could not extract readable text from spreadsheet: {path.name}")
    return text


def extract_text_from_file(file_path: str | Path) -> str:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if path.stat().st_size == 0:
        raise ValueError(f"The uploaded file is empty: {path.name}")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_text_from_pdf(path)
    if suffix == ".csv":
        return _extract_text_from_csv(path)
    if suffix in {".xlsx", ".xlsm"}:
        return _extract_text_from_xlsx(path)
    if suffix in TEXT_FILE_SUFFIXES:
        return _extract_text_from_plain_file(path)
    if suffix in IMAGE_FILE_SUFFIXES or suffix in OFFICE_FILE_SUFFIXES:
        return _extract_with_liteparse_for_suffix(path, suffix)

    raise ValueError(
        f"Unsupported file type: {path.suffix or 'unknown'}. Supported types are PDF, CSV, TXT, MD, JSON, LOG, images, and common Office files."
    )
