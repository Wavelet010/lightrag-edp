"""Bounded text extraction for trusted, workspace-scoped prompt uploads."""
from __future__ import annotations

import io
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

MAX_PROMPT_FILE_BYTES = 2 * 1024 * 1024
MAX_PROMPT_CHARS = 30000
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".yaml", ".yml", ".json", ".csv", ".tsv", ".rst", ".log", ".xml", ".html"}
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def decode_prompt_upload(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if not content or len(content) > MAX_PROMPT_FILE_BYTES:
        raise ValueError("Prompt file is empty or exceeds 2 MiB")
    if suffix == ".docx":
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > MAX_PROMPT_FILE_BYTES:
                    raise ValueError("Uncompressed Word prompt exceeds 2 MiB")
                raw = archive.read(info)
            # Reject document type declarations rather than accepting entity expansion.
            if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                raise ValueError("Unsupported XML declaration in Word prompt")
            root = ET.fromstring(raw)
            paragraphs = []
            for paragraph in root.iter(WORD_NS + "p"):
                text = "".join(node.text or "" for node in paragraph.iter(WORD_NS + "t"))
                if text.strip():
                    paragraphs.append(text)
            decoded = "\n".join(paragraphs)
        except (BadZipFile, KeyError, ET.ParseError, RuntimeError) as exc:
            raise ValueError("Invalid .docx prompt file") from exc
    elif suffix in TEXT_EXTENSIONS:
        encodings = ("utf-16",) if content.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
        for encoding in encodings:
            try:
                decoded = content.decode(encoding)
                break
            except UnicodeDecodeError:
                pass
        else:
            raise ValueError("Prompt must be UTF-8, UTF-16 with BOM, or GB18030")
    else:
        raise ValueError("Unsupported prompt format; use .docx, .txt, .md, .yaml, .json, or another supported text format (convert legacy .doc to .docx)")
    decoded = decoded.strip()
    if not decoded or "\x00" in decoded:
        raise ValueError("Prompt must contain readable, non-empty text")
    if len(decoded) > MAX_PROMPT_CHARS:
        raise ValueError(f"Extracted prompt exceeds {MAX_PROMPT_CHARS} characters")
    return decoded
