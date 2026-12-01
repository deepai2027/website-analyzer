from fastapi import FastAPI, HTTPException
from .schemas import ScanRequest
from .analyzer import analyze

app=FastAPI(title="Website Analyzer",version="1.0.0",
 description="Passive inspection of website forms, CAPTCHA indicators, anti-bot markers and cookie-consent UI.")

@app.get("/health")
async def health(): return {"status":"ok"}

@app.post("/analyze")
async def analyze_route(request: ScanRequest):
    try: return await analyze(str(request.url),request.include_screenshot)
    except HTTPException: raise
    except Exception as e: raise HTTPException(500,f"{type(e).__name__}: {str(e)[:300]}")
