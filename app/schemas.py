from typing import Any, Literal
from pydantic import BaseModel, Field, HttpUrl

Status = Literal["detected", "not_detected", "unknown"]

class Evidence(BaseModel):
    source: str
    description: str
    value: str | None = None

class Detection(BaseModel):
    status: Status = "unknown"
    kind: str | None = None
    provider: str | None = None
    confidence: float = Field(0, ge=0, le=1)
    evidence: list[Evidence] = Field(default_factory=list)

class FieldInfo(BaseModel):
    role: str
    tag: str
    type: str | None = None
    name: str | None = None
    id: str | None = None
    class_name: str | None = None
    label: str | None = None
    placeholder: str | None = None
    aria_label: str | None = None
    text: str | None = None
    css_selector: str
    xpath: str

class ButtonInfo(BaseModel):
    text: str | None = None
    type: str | None = None
    name: str | None = None
    id: str | None = None
    css_selector: str
    xpath: str

class FormInfo(BaseModel):
    form_index: int
    action: str | None = None
    method: str | None = None
    fields: list[FieldInfo] = []
    submit_buttons: list[ButtonInfo] = []

class ScanRequest(BaseModel):
    url: HttpUrl
    include_screenshot: bool = True

class ScanReport(BaseModel):
    url: str
    final_url: str | None = None
    page_title: str | None = None
    page_type: str = "unknown"
    scan_status: str = "unknown"
    captcha: Detection = Detection()
    anti_bot: Detection = Detection()
    cookie_consent: Detection = Detection()
    forms: list[FormInfo] = []
    llm_summary: dict[str, Any] = {}
    limitations: list[str] = []
    errors: list[str] = []
