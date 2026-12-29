import io

from pypdf import PdfReader

from app import pdf, writer
from tests.test_app import claude


async def test_smaller_text_is_used_when_it_saves_a_page(
    python_base, settings, monkeypatch
):
    resume = python_base.resume.model_copy(deep=True)
    for count in range(20, 40):  # find the first length that needs a second page
        resume.jobs[0].bullets = [f"Built service number {n}." for n in range(count)]
        with monkeypatch.context() as patch:
            patch.setattr(pdf, "COMPACT", ())
            _, normal_pages = await pdf.make_pdf(resume, settings)
        if normal_pages == 2:
            break
    assert normal_pages == 2

    document, pages = await pdf.make_pdf(resume, settings)
    assert pages == 1
    text = PdfReader(io.BytesIO(document)).pages[0].extract_text()
    assert f"Built service number {count - 1}." in text and "English" in text


async def test_certificate_links_survive_the_pdf_and_the_upload(python_base, settings):
    document, _ = await pdf.make_pdf(python_base.resume, settings)
    links = writer._pdf_links(document)
    assert links["https://example.com/cert"] == "Example Cert"
    assert not any("javascript" in uri for uri in links)

    answer = python_base.resume.model_dump()
    answer["certifications"][1]["url"] = "https://example.com/made-up"
    seen = []
    client = claude(answer, seen=seen)
    resume = await writer.read_resume_pdf(document, client, settings)
    assert [c.url for c in resume.certifications] == ["https://example.com/cert", ""]
    sent = seen[0]["messages"][0]["content"][1]["text"]
    assert "Example Cert: https://example.com/cert" in sent
