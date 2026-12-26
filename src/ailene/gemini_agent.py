"""Optional Gemini API advisor. Model output is advisory and cannot authorize trades."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def review_opportunity(opportunity: dict) -> dict:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return {"available": False, "approved": False, "reason": "GEMINI_API_KEY is not configured"}

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + model
        + ":generateContent?key="
        + api_key
    )
    prompt = (
        "You are an advisory market-monitoring agent for a paper-only arbitrage simulator. "
        "Review the supplied opportunity for obvious data inconsistencies and execution risks. "
        "Return JSON only with keys: proceed (boolean), concerns (array of strings), "
        "summary (string). Never claim certainty or profitability. "
        "This output is advisory; deterministic risk checks remain authoritative.\n"
        + json.dumps(opportunity, default=str)
    )
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        result = json.loads(text)
        if not isinstance(result, dict) or not isinstance(result.get("proceed"), bool):
            raise ValueError("Gemini response did not match the expected JSON schema")
        return {
            "available": True,
            "approved": result["proceed"],
            "concerns": result.get("concerns", []),
            "summary": result.get("summary", ""),
            "model": model,
        }
    except (HTTPError, URLError, TimeoutError, KeyError, IndexError, ValueError, json.JSONDecodeError) as exc:
        return {
            "available": False,
            "approved": False,
            "reason": "Gemini advisor unavailable or returned invalid data: " + type(exc).__name__,
        }
