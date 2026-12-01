import base64
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
from .config import settings

EXTRACT = r'''
() => {
 const clean = s => (s || "").replace(/\s+/g," ").trim().slice(0,400);
 const css = el => {
   if (el.id) return "#" + CSS.escape(el.id);
   let a=[], n=el;
   while(n && n.nodeType===1 && n!==document.documentElement){
     let x=n.tagName.toLowerCase();
     if(n.id){x+="#"+CSS.escape(n.id);a.unshift(x);break;}
     let sib=n.parentElement?[...n.parentElement.children].filter(e=>e.tagName===n.tagName):[];
     if(sib.length>1)x+=`:nth-of-type(${sib.indexOf(n)+1})`;
     a.unshift(x); n=n.parentElement;
   }
   return a.join(" > ");
 };
 const xp = el => {
   if(el.id)return `//*[@id=${JSON.stringify(el.id)}]`;
   let a=[],n=el;
   while(n&&n.nodeType===1){
     let i=1,s=n.previousElementSibling;
     while(s){if(s.tagName===n.tagName)i++;s=s.previousElementSibling;}
     a.unshift(n.tagName.toLowerCase()+`[${i}]`); n=n.parentElement;
   }
   return "/"+a.join("/");
 };
 const label = el => {
   if(el.labels?.length)return clean([...el.labels].map(x=>x.innerText).join(" "));
   if(el.getAttribute("aria-label"))return clean(el.getAttribute("aria-label"));
   let l=el.closest("label"); return l?clean(l.innerText):null;
 };
 const describe = el => ({
   tag:el.tagName.toLowerCase(), type:el.getAttribute("type"), name:el.getAttribute("name"),
   id:el.id||null, class_name:typeof el.className==="string"?el.className:null,
   label:label(el), placeholder:el.getAttribute("placeholder"),
   aria_label:el.getAttribute("aria-label"), text:clean(el.innerText||el.value||el.title),
   visible:!!(el.getClientRects().length&&getComputedStyle(el).visibility!=="hidden"),
   css_selector:css(el), xpath:xp(el), src:el.getAttribute("src"), title:el.getAttribute("title")
 });
 const forms=[...document.forms].map((f,i)=>({
   form_index:i,action:f.getAttribute("action"),method:(f.getAttribute("method")||"get").toLowerCase(),
   controls:[...f.querySelectorAll("input,button,textarea,select,[role=button]")].map(describe)
 }));
 const controls=[...document.querySelectorAll("input,button,textarea,select,[role=button],[role=checkbox],iframe")].map(describe);
 return {
   title:document.title,url:location.href,body_text:clean(document.body?.innerText),
   html:document.documentElement.outerHTML.slice(0,55000),forms,controls,
   scripts:[...document.scripts].map(s=>s.src).filter(Boolean),
   iframes:[...document.querySelectorAll("iframe")].map(describe)
 };
}
'''

async def inspect(url: str, screenshot: bool = True):
    out={"final_url":None,"dom":{},"screenshot_base64":None,"browser_error":None}
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=settings.browser_headless)
        context=await browser.new_context(viewport={"width":1440,"height":1000})
        page=await context.new_page()
        page.set_default_navigation_timeout(settings.navigation_timeout_ms)
        try:
            try: await page.goto(url,wait_until="domcontentloaded")
            except PlaywrightTimeoutError: out["browser_error"]="Navigation timed out; partial DOM may be available."
            try: await page.wait_for_load_state("networkidle",timeout=5000)
            except PlaywrightTimeoutError: pass
            await page.wait_for_timeout(settings.settle_time_ms)
            out["final_url"]=page.url
            out["dom"]=await page.evaluate(EXTRACT)
            if screenshot:
                shot=await page.screenshot(full_page=True,type="jpeg",quality=60)
                out["screenshot_base64"]=base64.b64encode(shot).decode() if len(shot)<1500000 else None
        except Exception as e:
            out["browser_error"]=f"{type(e).__name__}: {str(e)[:400]}"
        finally:
            await context.close(); await browser.close()
    return out
