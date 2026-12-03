import asyncio

from .browser import inspect
from .detectors import detect, forms_from_dom
from .llm import run_llm
from .schemas import ScanReport
from .config import settings
from .url_safety import validate_url

async def analyze(url, include_screenshot=True):
    await asyncio.to_thread(validate_url, url, settings.allow_private_networks)
    browser=await inspect(url,include_screenshot)
    dom=browser.get("dom") or {}
    captcha,anti,cookie=detect(dom)
    forms=forms_from_dom(dom)
    rules={"captcha":captcha.model_dump(),"anti_bot":anti.model_dump(),
           "cookie_consent":cookie.model_dump(),"forms":[f.model_dump() for f in forms]}
    llm=await run_llm(dom,rules,browser.get("screenshot_base64"))
    limitations=[
      "Passive inspection only: no form submission or credential entry.",
      "CAPTCHA was not solved or bypassed; anti-bot controls were not evaded.",
      "Consent buttons were not clicked and cookie preferences were not changed.",
      "No matching marker is classified as unknown, not proof of absence.",
      "Selectors are derived from the observed DOM and may change between sessions."
    ]
    if browser.get("browser_error"): limitations.append(browser["browser_error"])
    if llm.get("status")!="completed": limitations.append("LLM analysis did not complete; DOM/rule findings are still available.")
    report=ScanReport(url=url,final_url=browser.get("final_url"),page_title=dom.get("title"),
      page_type=(llm.get("result") or {}).get("page_type","unknown"),
      scan_status="completed" if dom else "partial_or_failed",captcha=captcha,anti_bot=anti,
      cookie_consent=cookie,forms=forms,llm_summary=llm,limitations=limitations,
      errors=[browser["browser_error"]] if browser.get("browser_error") else [])
    return report.model_dump()
