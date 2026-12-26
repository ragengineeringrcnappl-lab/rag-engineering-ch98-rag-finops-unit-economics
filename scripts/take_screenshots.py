"""Captures screenshots of the running UI into docs/screenshots/ for the README.

Usage (stack running on http://localhost:8207):
  pip install playwright && python -m playwright install chromium
  python scripts/take_screenshots.py
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8207"
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def sign_in(page, user_id: str) -> None:
    page.select_option("select[aria-label='demo identity']", user_id)
    page.wait_for_timeout(1200)


def nav(page, label: str) -> None:
    page.locator(".sidebar .nav-item", has_text=label).first.click()
    page.wait_for_timeout(800)


def ask(page, question: str | None = None) -> None:
    if question:
        page.fill("textarea[aria-label='question']", question)
    page.get_by_role("button", name="Ask", exact=True).click()
    page.wait_for_timeout(1800)


def shot(page, name: str) -> None:
    page.wait_for_timeout(1000)
    page.screenshot(path=str(OUT / name), full_page=True)
    print("saved", name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE)
        page.wait_for_timeout(1500)

        sign_in(page, "fin-lee")
        shot(page, "01-unit-economics.png")

        sign_in(page, "end-acme")
        ask(page)
        shot(page, "02-ask-grounded.png")
        ask(page, "What is the weekly fishing forecast for Lisbon?")
        shot(page, "03-ask-refused-ungrounded.png")

        sign_in(page, "end-cobalt")
        ask(page, "When is a delayed shipment escalated to the duty dispatcher?")
        shot(page, "04-ask-approval-required.png")

        sign_in(page, "fin-lee")
        nav(page, "Budgets & forecast")
        shot(page, "05-budgets-forecast.png")

        sign_in(page, "fin-ortiz")
        nav(page, "Chargeback & reconciliation")
        page.get_by_role("button", name="2. Reconcile to invoice").click()
        page.wait_for_timeout(1500)
        shot(page, "06-reconciliation.png")
        page.get_by_role("button", name="3. Chargeback export").click()
        page.wait_for_timeout(1200)
        shot(page, "07-chargeback-export.png")

        nav(page, "Rate cards & routes")
        shot(page, "08-rate-cards-routes.png")

        sign_in(page, "eng-novak")
        nav(page, "Telemetry & ingestion")
        page.get_by_role("button", name="Send sample batch").click()
        page.wait_for_timeout(1500)
        shot(page, "09-telemetry-duplicates.png")

        sign_in(page, "aud-yilmaz")
        nav(page, "Audit trail")
        shot(page, "10-audit-trail.png")

        nav(page, "API reference")
        shot(page, "11-api-reference.png")

        nav(page, "About this Project")
        shot(page, "12-kb-about.png")
        nav(page, "Term Glossary")
        shot(page, "13-kb-glossary.png")
        nav(page, "Tools & Frameworks")
        shot(page, "14-kb-tools.png")
        nav(page, "Explain the Code")
        shot(page, "15-kb-code.png")
        page.locator(".menu-bottom .nav-item").first.click()
        page.wait_for_timeout(800)
        shot(page, "16-check-understanding.png")
        browser.close()


if __name__ == "__main__":
    main()
