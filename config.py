import os
from pathlib import Path


def _load_dotenv():
    """Load simple KEY=VALUE pairs from a local .env file without extra dependencies."""
    env_path = Path(__file__).with_name(".env")
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

# 本地开发：在项目根目录创建 .env，写入 OPENAI_API_KEY / OPENAI_BASE_URL / MODEL_NAME。
# GitHub Actions：在仓库 Settings -> Secrets and variables -> Actions 中配置同名 Secrets。
API_KEY = os.environ.get("OPENAI_API_KEY", "")
BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
MODEL_NAME = os.environ.get("MODEL_NAME", "gpt-4.1-mini")

# 接口不可用时是否允许返回本地兜底建议，避免 App 直接中断。
LLM_OFFLINE_FALLBACK = os.environ.get("LLM_OFFLINE_FALLBACK", "1") != "0"
