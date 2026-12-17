"""User-facing OCR failure reasons (FR-OCR-029): vendor codes stay internal."""

import pytest

from app.ocr.engines import TEXTIN_CONTENT
from app.ocr.failure_reasons import REASON_CODES, public_code, reason_code

ALL = {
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


def test_reason_codes_are_the_documented_set():
    assert REASON_CODES == ALL


# AC-FR-OCR-029-02
@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("40301", "OCR_FILE_UNSUPPORTED"),
        ("40302", "OCR_FILE_UNSUPPORTED"),
        ("40303", "OCR_FILE_UNSUPPORTED"),
        ("40304", "OCR_FILE_UNSUPPORTED"),
        ("40422", "OCR_FILE_CORRUPTED"),
        ("40428", "OCR_FILE_CORRUPTED"),
        ("40423", "OCR_FILE_ENCRYPTED"),
        ("40004", "OCR_CONTENT_FAILED"),
        ("40305", "OCR_CONTENT_FAILED"),
        ("40424", "OCR_CONTENT_FAILED"),
        ("40425", "OCR_CONTENT_FAILED"),
    ],
)
def test_textin_file_codes(code, reason):
    assert reason_code(f"TEXTIN_ERROR_{code}", "content") == reason
    assert public_code(f"TEXTIN_ERROR_{code}") == reason


def test_every_textin_content_code_has_a_file_reason():
    for code in TEXTIN_CONTENT:
        assert public_code(f"TEXTIN_ERROR_{code}") != "OCR_UNAVAILABLE"


# AC-FR-OCR-029-01
@pytest.mark.parametrize("code", ["40431", "40003", "40101", "50207", "49999", "-1", "400"])
def test_other_textin_codes_are_unavailable(code):
    assert reason_code(f"TEXTIN_ERROR_{code}", "service") == "OCR_UNAVAILABLE"
    assert public_code(f"TEXTIN_ERROR_{code}") == "OCR_UNAVAILABLE"


@pytest.mark.parametrize("code", ["400", "413", "DOCUMENT"])
def test_docai_content(code):
    assert reason_code(f"DOCAI_ERROR_{code}", "content") == "OCR_CONTENT_FAILED"


@pytest.mark.parametrize("code", ["401", "403", "429", "503", "CREDENTIALS", "RESPONSE"])
def test_docai_service(code):
    assert reason_code(f"DOCAI_ERROR_{code}", "service") == "OCR_UNAVAILABLE"


# AC-FR-OCR-029-05: stored history has no kind; it is inferred as classify() does
@pytest.mark.parametrize(
    ("stored", "reason"),
    [
        ("DOCAI_ERROR_400", "OCR_CONTENT_FAILED"),
        ("DOCAI_ERROR_413", "OCR_CONTENT_FAILED"),
        ("DOCAI_ERROR_DOCUMENT", "OCR_CONTENT_FAILED"),
        ("DOCAI_ERROR_401", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_403", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_404", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_408", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_429", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_503", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_CREDENTIALS", "OCR_UNAVAILABLE"),
        ("DOCAI_ERROR_RESPONSE", "OCR_UNAVAILABLE"),
        ("TEXTIN_ERROR_40431", "OCR_UNAVAILABLE"),
        ("TEXTIN_ERROR_40423", "OCR_FILE_ENCRYPTED"),
        ("WORKER_ERROR", "OCR_INTERNAL_ERROR"),
    ],
)
def test_history(stored, reason):
    assert public_code(stored) == reason


def test_timeout_and_transport_keep_their_reason():  # AC-FR-OCR-029-01
    assert reason_code("VENDOR_TIMEOUT", "service") == "VENDOR_TIMEOUT"
    assert reason_code("VENDOR_TRANSPORT", "service") == "VENDOR_TRANSPORT"


@pytest.mark.parametrize("code", sorted(ALL))
def test_reason_codes_pass_through(code):
    assert public_code(code) == code
    assert reason_code(code, "service") == code


def test_unknown_and_missing():
    assert public_code("SOMETHING_NEW") == "OCR_UNAVAILABLE"
    assert reason_code("SOMETHING_NEW", "service") == "OCR_UNAVAILABLE"
    assert reason_code("", "service") == "OCR_UNAVAILABLE"
    assert public_code(None) is None
