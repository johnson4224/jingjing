import time
import requests
from config import API_KEY, BASE_URL, LLM_OFFLINE_FALLBACK, MODEL_NAME


_SESSION = requests.Session()
_SESSION.headers.update({
    "Content-Type": "application/json",
    "User-Agent": "jtt-family-secretary/1.0",
})


class LLMError(RuntimeError):
    """Raised when the configured chat-completions API cannot return a usable response."""


def _build_error_message(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.HTTPError):
        response = exc.response
        status = response.status_code if response is not None else "未知"
        body = response.text[:500] if response is not None else ""
        return f"大模型接口返回 HTTP {status}。{body}"
    if isinstance(exc, requests.exceptions.Timeout):
        return "大模型接口请求超时，请检查网络或稍后重试。"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "无法连接大模型接口，请检查 OPENAI_BASE_URL 或网络代理。"
    return str(exc)


def _offline_fallback(system_prompt: str, user_prompt: str, reason: str) -> str:
    lowered = system_prompt + "\n" + user_prompt
    if "总结助手" in lowered or "整合" in lowered:
        return (
            "当前无法连接大模型接口，已先生成本地兜底版建议。\n\n"
            "早上：先确认固定安排和天气情况，给自己预留 20-30 分钟缓冲时间。\n\n"
            "中午：饮食尽量选择清淡、稳定的组合，如果冰箱有现成食材，优先消耗易坏食材。\n\n"
            "下午：把需要外出的事项集中处理，减少来回折返；如果天气不好，优先选择公共交通或延后非必要安排。\n\n"
            "晚上：提前整理第二天需要带的东西，睡前减少高强度任务，尽量按你填写的睡觉时间休息。\n\n"
            "一句话提醒：接口恢复后可以重新规划一次，获得更精确的个性化方案。\n\n"
            f"接口状态：{reason}"
        )

    return (
        "当前无法连接大模型接口，已使用本地兜底逻辑继续流程。\n"
        "建议先按已填写的信息保守安排，关键事项预留缓冲时间。\n"
        f"接口状态：{reason}"
    )


def ask_llm(system_prompt, user_prompt):
    global _SESSION

    if not API_KEY:
        reason = "未配置 OPENAI_API_KEY。请在本地 .env 或 GitHub Actions Secrets 中配置。"
        if LLM_OFFLINE_FALLBACK:
            return _offline_fallback(system_prompt, user_prompt, reason)
        raise LLMError(reason)

    base_url = BASE_URL.rstrip("/")
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
    }

    max_retries = 4
    delay = 1.5
    last_error = None

    for attempt in range(max_retries):
        try:
            response = _SESSION.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {API_KEY}"},
                json=payload,
                timeout=(10, 60),
            )

            if response.status_code == 429:
                last_error = requests.exceptions.HTTPError(response=response)
                if attempt < max_retries - 1:
                    time.sleep(delay)
                    delay *= 2
                    continue
                break

            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            if not content:
                raise ValueError("Empty LLM response content")
            return content

        except requests.exceptions.Timeout as exc:
            last_error = exc
        except requests.exceptions.ConnectionError as exc:
            last_error = exc
            try:
                _SESSION.close()
            finally:
                _SESSION = requests.Session()
                _SESSION.headers.update({
                    "Content-Type": "application/json",
                    "User-Agent": "jtt-family-secretary/1.0",
                })
        except requests.exceptions.RequestException as exc:
            last_error = exc
        except (KeyError, IndexError, ValueError) as exc:
            last_error = exc
            break

        if attempt < max_retries - 1:
            time.sleep(delay)
            delay *= 2
            continue
        break

    reason = _build_error_message(last_error or RuntimeError("Max retries exceeded"))
    if LLM_OFFLINE_FALLBACK:
        return _offline_fallback(system_prompt, user_prompt, reason)
    raise LLMError(reason) from last_error
