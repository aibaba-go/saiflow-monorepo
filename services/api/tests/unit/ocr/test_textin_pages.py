"""A PDF of several pages is read page by page (FR-OCR-030): asked for the whole file, TextIn
answers with the first page only when every page repeats the same header."""

import base64
import json

import httpx
import pymupdf
import pytest

from app.ocr.engines import TextInEngine, classify
from app.ocr.textin.client import TextInClient
from app.ocr.textin.config import TextInSettings
from app.ocr.textin.errors import TextInAPIError


class Vendor:
    """Answers by the page it was sent, told by its printed number; None = the whole file.
    `answers[page]` may be a list used up call by call."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert "page_start" not in request.url.params
        sent = base64.b64decode(json.loads(request.content)["file"])
        page = None
        if sent.startswith(b"%PDF-"):
            with pymupdf.open(stream=sent, filetype="pdf") as doc:
                assert doc.page_count == 1
                page = int(doc[0].get_text())
        self.calls.append(page)
        answer = self.answers[page]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, int):
            return httpx.Response(200, json={"code": answer, "message": "refused"})
        return httpx.Response(
            200, json={"code": 200, "duration": 5, "result": {"llm_json": answer}}
        )


def engine(vendor) -> TextInEngine:
    settings = TextInSettings(textin_app_id="id", textin_secret_code="code")
    return TextInEngine(TextInClient(settings, transport=httpx.MockTransport(vendor)))


def pdf(pages: int) -> bytes:
    with pymupdf.open() as doc:
        for number in range(1, pages + 1):
            doc.new_page().insert_text((72, 72), str(number))
        return doc.tobytes()


def read(eng, pages=3, kind="pdf"):
    content = pdf(pages) if kind == "pdf" else b"image"
    return eng.run(kind=kind, content=content, filename="a", pages=pages)


def test_every_page_is_read_in_order():  # AC-FR-OCR-030-01
    vendor = Vendor({1: {"no": "R1"}, 2: {"no": "R1"}, 3: {"no": "R1", "total": "10.00"}})
    out = read(engine(vendor))
    assert json.dumps(out.structured) == json.dumps(
        {"page_1": {"no": "R1"}, "page_2": {"no": "R1"}, "page_3": {"no": "R1", "total": "10.00"}}
    )
    assert (out.raw, out.page_count, out.missing_pages) == (out.structured, 3, [])
    assert sorted(vendor.calls) == [1, 2, 3]


@pytest.mark.parametrize(("kind", "page"), [("pdf", 1), ("png", None)])
def test_single_page_is_unchanged(kind, page):
    vendor = Vendor({page: {"no": "R1"}})
    assert read(engine(vendor), 1, kind).structured == {"no": "R1"}
    assert vendor.calls == [page]


def test_retry_reads_only_the_failed_page():  # AC-FR-OCR-030-02
    vendor = Vendor({1: {"p": 1}, 2: [50000, {"p": 2}], 3: {"p": 3}})
    eng, content = engine(vendor), pdf(3)
    call = {"kind": "pdf", "content": content, "filename": "a", "pages": 3}
    with pytest.raises(TextInAPIError) as err:
        eng.run(**call)
    assert classify(err.value) == "service"
    assert eng.run(**call).structured == {
        "page_1": {"p": 1},
        "page_2": {"p": 2},
        "page_3": {"p": 3},
    }
    assert sorted(vendor.calls) == [1, 2, 2, 3]


def test_blank_page_is_missing_and_unreadable_page_fails():  # AC-FR-OCR-030-03
    out = read(engine(Vendor({1: {"p": 1}, 2: None, 3: {"p": 3}})))
    assert (out.structured, out.missing_pages) == ({"page_1": {"p": 1}, "page_3": {"p": 3}}, [2])
    with pytest.raises(TextInAPIError) as err:
        read(engine(Vendor({1: {"p": 1}, 2: 40422, 3: {"p": 3}})))
    assert classify(err.value) == "content"
    with pytest.raises(TextInAPIError):
        read(engine(Vendor({1: None, 2: {}, 3: None})))
