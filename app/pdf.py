"""Resume PDF Generator: resume JSON to HTML to PDF."""

import io
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, async_playwright
from pypdf import PdfReader

from app.config import ServiceError, Settings
from app.models import Resume

_templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent), autoescape=True
)

# Short details such as "Remote" share one line with the location.
_templates.tests["short_line"] = lambda line: len(line) <= 45

COMPACT = (0.93, 0.9)
"""Text scales to try, in order, until one saves a page: 10pt becomes 9.3pt, then 9pt."""


async def _print(page: Page, scale: float) -> tuple[bytes, int]:
    pdf = await page.pdf(prefer_css_page_size=True, tagged=True, scale=scale)
    return pdf, len(PdfReader(io.BytesIO(pdf)).pages)


async def make_pdf(resume: Resume, settings: Settings) -> tuple[bytes, int]:
    """Return the PDF and its page count."""
    html = _templates.get_template("resume.html").render(r=resume)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                channel=settings.pdf_browser_channel or None
            )
            try:
                page = await browser.new_page(java_script_enabled=False)
                await page.set_content(html)
                pdf, pages = await _print(page, 1)
                for scale in COMPACT if pages > 1 else ():
                    smaller = await _print(page, scale)
                    if smaller[1] < pages:
                        pdf, pages = smaller
                        break
            finally:
                await browser.close()
    except PlaywrightError as error:
        raise ServiceError(
            "Could not create the PDF. Is Google Chrome installed?", 500
        ) from error
    return pdf, pages
