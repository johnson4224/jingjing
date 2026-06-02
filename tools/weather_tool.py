import os
import time
from urllib.parse import quote

import requests


SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "jtt-family-secretary/1.0",
    "Accept": "application/json,text/plain,*/*",
})


DEFAULT_PROXIES = [
    {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"},
    {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"},
]


def _get_proxy_list():
    proxy_url = os.environ.get("HTTP_PROXY") or os.environ.get("HTTPS_PROXY")
    proxies = []
    if proxy_url:
        proxies.append({"http": proxy_url, "https": proxy_url})
    proxies.extend(DEFAULT_PROXIES)
    proxies.append(None)
    seen = []
    for p in proxies:
        if p not in seen:
            seen.append(p)
    return seen


def _fetch(url):
    last_exc = None
    for proxies in _get_proxy_list():
        for attempt in range(3):
            try:
                resp = SESSION.get(
                    url,
                    proxies=proxies,
                    timeout=(10, 35),
                )
                resp.raise_for_status()
                return resp
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, requests.exceptions.HTTPError) as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(1.5 * (2 ** attempt))
                    continue
                break
            except Exception as exc:
                last_exc = exc
                break
    raise last_exc if last_exc else RuntimeError("weather request failed")


def get_weather(city):
    # wttr.in 对中文城市名需要 URL 编码
    encoded_city = quote((city or "").strip())
    url = f"https://wttr.in/{encoded_city}?format=j1"

    try:
        resp = _fetch(url)
    except Exception as exc:
        return {"error": f"无法获取{city}天气数据，请检查网络连接：{exc}"}

    try:
        data = resp.json()
        tomorrow = data["weather"][1]
        noon = tomorrow["hourly"][4]

        weather_desc = noon["weatherDesc"][0]["value"]
        temp = noon["tempC"]
        humidity = noon["humidity"]

        return {
            "city": city,
            "weather": weather_desc,
            "temperature": int(temp),
            "humidity": int(humidity),
        }
    except Exception:
        return {"error": "天气数据解析失败"}
