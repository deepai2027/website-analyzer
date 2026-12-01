import argparse,asyncio,json
from pathlib import Path
from .analyzer import analyze

def main():
    p=argparse.ArgumentParser(description="Passive website analyzer")
    p.add_argument("url"); p.add_argument("--out",default="report.json")
    p.add_argument("--no-screenshot",action="store_true")
    a=p.parse_args()
    report=asyncio.run(analyze(a.url,not a.no_screenshot))
    Path(a.out).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    print(f"Saved: {a.out}")

if __name__=="__main__": main()
