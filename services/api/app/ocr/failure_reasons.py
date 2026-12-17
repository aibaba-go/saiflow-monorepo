"""User-facing reasons for a failed OCR job (FR-OCR-029). Vendor codes such as
`TEXTIN_ERROR_40431` stay in the job's internal error message; tenants only see these."""

from app.ocr.engines import Kind

REASON_CODES = frozenset(
    {
        "OCR_UNAVAILABLE",
        "VENDOR_TIMEOUT",
        "VENDOR_TRANSPORT",
        "OCR_CONTENT_FAILED",
        "OCR_FILE_UNSUPPORTED",
        "OCR_FILE_CORRUPTED",
        "OCR_FILE_ENCRYPTED",
        "FILE_MISSING",
        "FILE_NOT_READY",
        "VENDOR_UNCERTAIN",
        "OCR_INTERNAL_ERROR",
    }
)

_TEXTIN_REASON = {
    "40301": "OCR_FILE_UNSUPPORTED",
    "40302": "OCR_FILE_UNSUPPORTED",
    "40303": "OCR_FILE_UNSUPPORTED",
    "40304": "OCR_FILE_UNSUPPORTED",
    "40422": "OCR_FILE_CORRUPTED",
    "40428": "OCR_FILE_CORRUPTED",
    "40423": "OCR_FILE_ENCRYPTED",
    "40004": "OCR_CONTENT_FAILED",
    "40305": "OCR_CONTENT_FAILED",
    "40424": "OCR_CONTENT_FAILED",
    "40425": "OCR_CONTENT_FAILED",
}


def _docai_history_kind(suffix: str) -> Kind:
    """Stored history has no kind: infer it as classify() does for a DocAIError."""
    if suffix.isdigit():
        status = int(suffix)
        return "service" if status in (401, 403, 404, 408, 429) or status >= 500 else "content"
    return "content" if suffix == "DOCUMENT" else "service"


def reason_code(code: str | None, kind: Kind | None) -> str:
    """The reason for an engine failure code; `kind` is None for stored history."""
    code = code or ""
    if code in REASON_CODES:
        return code
    if code == "WORKER_ERROR":
        return "OCR_INTERNAL_ERROR"
    if code.startswith("TEXTIN_ERROR_"):
        return _TEXTIN_REASON.get(code.removeprefix("TEXTIN_ERROR_"), "OCR_UNAVAILABLE")
    if code.startswith("DOCAI_ERROR_"):
        if kind is None:
            kind = _docai_history_kind(code.removeprefix("DOCAI_ERROR_"))
        return "OCR_CONTENT_FAILED" if kind == "content" else "OCR_UNAVAILABLE"
    return "OCR_UNAVAILABLE"


def public_code(stored: str | None) -> str | None:
    """The code a tenant may see for a stored `ocr_jobs.error_code`, old or new."""
    return None if stored is None else reason_code(stored, None)
