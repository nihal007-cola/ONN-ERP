from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent.parent / ".env"
load_dotenv(_ROOT_ENV)

class Settings(BaseSettings):

    erpnext_internal_url: str = ''
    erpnext_site_name: str = ''
    erpnext_api_key: str = ''
    erpnext_api_secret: str = ''
    model_config = SettingsConfigDict(env_file=str(_ROOT_ENV), env_file_encoding="utf-8", extra="ignore")
    database_url: str
    jwt_secret: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    tolerance: float = 0.001
    issue_buffer_percent: float = 1.05
    default_sizes: str = "26,28,30,32,34,36,38,40,42,44,46,48,50,52,54"
    company_name: str = "ONN Apparel"
    company_address: str = "83 SP Mukherjee Road, 4th Floor, Devi Market, Kolkata - 700026, West Bengal, India"
    company_gst: str = "19BAWPN9916R1Z6"
    company_state: str = "West Bengal"
    workflow: str = "BUYER_ORDER,BOM,MATERIAL_REQUIREMENT,RM_ORDER,GRN,ISSUE_RM,LIFECYCLE"
    app_name: str = "ONNerp"
    scan_base_url: str = "https://onnerp.officesofnawnitnihal.com"
    cors_origin_list: list[str] = ["*"]
    def get_default_sizes_list(self) -> List[int]:
        return [int(x.strip()) for x in self.default_sizes.split(",") if x.strip()]
    def get_workflow_list(self) -> List[str]:
        return [x.strip() for x in self.workflow.split(",") if x.strip()]

settings = Settings()
