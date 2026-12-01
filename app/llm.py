import json, httpx
from .config import settings

SYSTEM = (
"You are a careful website UI analyst. Use only supplied browser evidence. "
"Never invent attributes, selectors, providers, or findings. Distinguish detected, "
"not_detected, and unknown; absence of a marker does not prove absence. "
"Do not provide CAPTCHA bypass, anti-bot evasion, credential submission, or login automation. "
"This is passive inspection. Return valid JSON with keys page_type, captcha_assessment, "
"anti_bot_assessment, cookie_consent_assessment, form_assessment, summary, limitations."
)

def endpoint():
    base=settings.llm_base_url.rstrip("/")
    if not base: return ""
    return base if base.endswith("/chat/completions") else base+"/chat/completions"

async def run_llm(dom, rule_report, screenshot_b64=None):
    url=endpoint()
    if not url or not settings.llm_model:
        return {"status":"skipped","reason":"Configure LLM_BASE_URL and LLM_MODEL."}
    evidence={k:dom.get(k) for k in ("title","url","body_text","forms","controls","scripts","iframes")}
    evidence["body_text"]=(evidence.get("body_text") or "")[:settings.max_html_chars]
    evidence["html_excerpt"]=(dom.get("html") or "")[:settings.max_html_chars]
    content=[{"type":"text","text":json.dumps({"evidence":evidence,"rule_findings":rule_report},ensure_ascii=False)}]
    if screenshot_b64:
        content.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+screenshot_b64}})
    payload={"model":settings.llm_model,"temperature":0.1,"response_format":{"type":"json_object"},
             "messages":[{"role":"system","content":SYSTEM},{"role":"user","content":content}]}
    headers={"Content-Type":"application/json"}
    if settings.llm_api_key: headers["Authorization"]="Bearer "+settings.llm_api_key
    try:
        async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
            response=await client.post(url,headers=headers,json=payload); response.raise_for_status()
        raw=response.json()["choices"][0]["message"]["content"]
        if isinstance(raw,list): raw="".join(x.get("text","") for x in raw if isinstance(x,dict))
        return {"status":"completed","result":json.loads(raw)}
    except Exception as e:
        return {"status":"error","reason":f"{type(e).__name__}: {str(e)[:400]}"}
