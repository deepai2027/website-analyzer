import re
from .schemas import Detection, Evidence, FormInfo, FieldInfo, ButtonInfo

CAPTCHA={
 "recaptcha":[r"google\.com/recaptcha",r"g-recaptcha",r"recaptcha/api"],
 "hcaptcha":[r"hcaptcha\.com",r"h-captcha"],
 "cloudflare_turnstile":[r"challenges\.cloudflare\.com/turnstile",r"cf-turnstile",r"turnstile"],
 "friendly_captcha":[r"friendlycaptcha",r"frc-captcha"]
}
BOT={
 "cloudflare":[r"cdn-cgi/challenge-platform",r"cf-chl-",r"cloudflare ray id"],
 "datadome":[r"datadome",r"captcha-delivery\.com"],
 "perimeterx_human":[r"perimeterx",r"px-captcha",r"_pxhd"],
 "akamai":[r"akamai bot manager",r"akamai-bot"]
}
CMP={
 "OneTrust":[r"onetrust",r"optanon"],"Cookiebot":[r"cookiebot","CybotCookiebotDialog"],
 "Usercentrics":[r"usercentrics",r"uc-banner"],"Didomi":[r"didomi"],
 "Quantcast":[r"quantcast",r"qc-cmp"],"Sourcepoint":[r"sourcepoint",r"sp_message"]
}

def scan(text, patterns, source="dom"):
    hits=[]
    for provider, regexes in patterns.items():
        for regex in regexes:
            if re.search(regex,text,re.I):
                hits.append((provider, Evidence(source=source,description=f"Indicator matched: {provider}",value=regex)))
                break
    return hits

def detect(dom):
    combined="\\n".join([dom.get("html",""),dom.get("body_text","")," ".join(dom.get("scripts",[])),
                        str(dom.get("iframes",[]))])
    ch=scan(combined,CAPTCHA); bh=scan(combined,BOT); mh=scan(combined,CMP)
    captcha=Detection(status="detected" if ch else "unknown",
        kind=ch[0][0] if ch else None,provider=ch[0][0] if ch else None,
        confidence=.96 if ch else 0,evidence=[x[1] for x in ch])
    anti=Detection(status="detected" if bh else "unknown",kind="anti_bot",
        provider=bh[0][0] if bh else None,confidence=.9 if bh else 0,
        evidence=[x[1] for x in bh])
    visible_consent=any(c.get("visible") and re.search(r"cookie|consent|privacy", " ".join(str(c.get(k) or "") for k in ("id","class_name","text","aria_label")),re.I) for c in dom.get("controls",[]))
    if mh or visible_consent:
        cookie=Detection(status="detected",kind="cookie_consent_ui",provider=mh[0][0] if mh else None,
            confidence=.9 if mh else .65,evidence=[x[1] for x in mh]+(
            [Evidence(source="visible_dom",description="Visible consent-related control detected")] if visible_consent else []))
    else: cookie=Detection(status="unknown")
    return captcha,anti,cookie

def forms_from_dom(dom):
    result=[]
    for f in dom.get("forms",[]):
        fields=[]; buttons=[]
        for c in f.get("controls",[]):
            tag=c.get("tag"); typ=(c.get("type") or "").lower()
            hay=" ".join(str(c.get(k) or "") for k in ("name","id","label","placeholder","aria_label","text")).lower()
            role="other"
            if typ=="password" or "password" in hay: role="password"
            elif re.search(r"user|username|login|email|identifier",hay) and tag in ("input","textarea"): role="username"
            elif typ=="submit" or (tag=="button" and re.search(r"log in|sign in|submit|continue",c.get("text") or "",re.I)): role="submit"
            if role=="submit":
                buttons.append(ButtonInfo(text=c.get("text"),type=typ or None,name=c.get("name"),id=c.get("id"),css_selector=c["css_selector"],xpath=c["xpath"]))
            elif tag in ("input","textarea","select"):
                fields.append(FieldInfo(role=role,tag=tag,type=typ or None,name=c.get("name"),id=c.get("id"),
                    class_name=c.get("class_name"),label=c.get("label"),placeholder=c.get("placeholder"),
                    aria_label=c.get("aria_label"),text=c.get("text"),css_selector=c["css_selector"],xpath=c["xpath"]))
        result.append(FormInfo(form_index=f.get("form_index",0),action=f.get("action"),method=f.get("method"),fields=fields,submit_buttons=buttons))
    return result
