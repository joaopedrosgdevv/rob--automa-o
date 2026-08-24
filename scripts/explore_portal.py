"""Script exploratorio (uso interno, nao faz parte do robo) para inspecionar
a estrutura real do Portal da Transparencia antes de escrever os seletores
definitivos do scraper. Salva HTML, screenshot e a accessibility tree de cada
etapa em scripts/_exploration/.
"""

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright, expect

OUT = Path(__file__).parent / "_exploration"
OUT.mkdir(exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


async def dump_step(page, name: str) -> None:
    await page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
    html = await page.content()
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    print(f"[dump] {name}: url={page.url}")


async def main() -> None:
    headless = "--headless" in sys.argv
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless, args=["--disable-blink-features=AutomationControlled"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, user_agent=UA, locale="pt-BR")
        page = await context.new_page()

        print("Navegando para a home...")
        await page.goto("https://portaldatransparencia.gov.br/", wait_until="domcontentloaded")
        await dump_step(page, "01_home")

        print("Navegando para pessoa-fisica/busca...")
        await page.goto(
            "https://portaldatransparencia.gov.br/pessoa-fisica/busca/lista?termo=Silva",
            wait_until="domcontentloaded",
        )
        try:
            await expect(page.locator("#countResultados")).not_to_have_text("", timeout=20000)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] timeout aguardando countResultados: {exc}")
        await dump_step(page, "02_busca_nome_silva_loaded")

        count_text = await page.locator("#countResultados").text_content()
        print(f"countResultados = {count_text!r}")

        first_link = page.locator("#resultados a").first
        href = None
        if await first_link.count() > 0:
            href = await first_link.get_attribute("href")
        print(f"primeiro link de resultado = {href!r}")

        if href:
            full_url = href if href.startswith("http") else f"https://portaldatransparencia.gov.br{href}"
            print(f"Navegando para o primeiro resultado: {full_url}")
            await page.goto(full_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            await dump_step(page, "03_panorama_pessoa")

        print("Testando nome inexistente...")
        page2 = await context.new_page()
        await page2.goto(
            "https://portaldatransparencia.gov.br/pessoa-fisica/busca/lista?termo=Xyzqwklzxcvnomeinexistente999",
            wait_until="domcontentloaded",
        )
        try:
            await expect(page2.locator("#countResultados")).not_to_have_text("", timeout=20000)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] timeout aguardando countResultados (nome inexistente): {exc}")
        await dump_step(page2, "04_busca_nome_inexistente")
        count_text2 = await page2.locator("#countResultados").text_content()
        info_termo = await page2.locator("#infoTermo").text_content()
        print(f"nome inexistente -> countResultados={count_text2!r} infoTermo={info_termo!r}")

        print("Testando CPF valido porem provavelmente inexistente...")
        page3 = await context.new_page()
        await page3.goto(
            "https://portaldatransparencia.gov.br/pessoa-fisica/busca/lista?termo=00000000191",
            wait_until="domcontentloaded",
        )
        await page3.wait_for_timeout(6000)
        await dump_step(page3, "05_busca_cpf_generico")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
