"""Segunda rodada de exploracao: fluxo mais 'humano' (via UI, com pausas naturais)
para reduzir a chance de acionar o desafio do AWS WAF, buscando especificamente
um caso com beneficio social (Bolsa Familia / Auxilio Brasil / Auxilio Emergencial)
para entendermos a estrutura da secao 'Beneficios Sociais' no panorama.
"""

import asyncio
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


def is_waf_challenge(html: str) -> bool:
    markers = ["Vamos confirmar que você é humano", "awswaf", "AwsWafIntegration"]
    return any(m in html for m in markers)


async def main() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, user_agent=UA, locale="pt-BR")
        page = await context.new_page()

        print("1) Home")
        await page.goto("https://portaldatransparencia.gov.br/", wait_until="domcontentloaded")
        await page.wait_for_timeout(1500)

        print("2) Ir para consulta de pessoa fisica via menu")
        await page.goto(
            "https://portaldatransparencia.gov.br/pessoa-fisica/busca/lista", wait_until="domcontentloaded"
        )
        await page.wait_for_timeout(1500)

        html_now = await page.content()
        if is_waf_challenge(html_now):
            print("!! WAF challenge detectado na etapa 2 !!")
            await dump_step(page, "waf_challenge_step2")
            await browser.close()
            return

        print("3) Preencher termo de busca")
        await page.fill("#termo", "Souza")
        await page.wait_for_timeout(500)

        print("4) Expandir 'Refine a busca' e marcar filtro social")
        await page.click("text=REFINE A BUSCA")
        await page.wait_for_timeout(500)
        await page.check("#beneficiarioProgramaSocial")
        await page.wait_for_timeout(500)

        print("5) Clicar em Consultar")
        await page.click("#btnConsultarPF")

        try:
            await expect(page.locator("#countResultados")).not_to_have_text("", timeout=25000)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] timeout countResultados: {exc}")

        html_now = await page.content()
        if is_waf_challenge(html_now):
            print("!! WAF challenge detectado apos consultar !!")
            await dump_step(page, "waf_challenge_step5")
            await browser.close()
            return

        await dump_step(page, "10_busca_souza_social")
        count = await page.locator("#countResultados").text_content()
        print(f"count={count!r}")

        n = await page.locator("#resultados a").count()
        print(f"num links = {n}")
        hrefs = []
        for i in range(min(n, 5)):
            href = await page.locator("#resultados a").nth(i).get_attribute("href")
            hrefs.append(href)
            print(i, href)

        if hrefs:
            await page.wait_for_timeout(1500)
            first_url = f"https://portaldatransparencia.gov.br{hrefs[0]}"
            print(f"6) Abrindo primeiro resultado: {first_url}")
            await page.goto(first_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(2500)
            html_now = await page.content()
            if is_waf_challenge(html_now):
                print("!! WAF challenge detectado no panorama !!")
                await dump_step(page, "waf_challenge_panorama")
            else:
                await dump_step(page, "11_panorama_beneficiario")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
