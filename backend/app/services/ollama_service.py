import json
import logging
from typing import Any, Dict, Optional
import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.procurement import LLMCandidateExtraction, OllamaStatusResponse

logger = logging.getLogger(__name__)

class OllamaServiceError(Exception):
    """Base error for local Ollama adapter failures."""

class OllamaUnavailableError(OllamaServiceError):
    """Raised when local Ollama service cannot be reached or times out."""

class OllamaMalformedOutputError(OllamaServiceError):
    """Raised when the local model returns non-JSON or schema-incompatible output."""

EXTRACTION_SYSTEM_PROMPT = """You are a procurement requirement extraction assistant for an Indian SME.
Extract ONLY the procurement details explicitly stated in the NEW user message into a single valid JSON object.
The user message may be an initial request OR a short follow-up reply answering clarification questions (for example, providing quantity, delivery city, delivery days, unit price, or total budget).

CRITICAL RULES:
1. NEVER invent or guess numbers. If a number is not stated in the new user message, set it to null.
2. Keep "max_unit_price" (price ceiling per single item, e.g., "under 8000 each", "per chair") strictly separate from "total_budget" (overall spend ceiling for the entire order, e.g., "total budget 200000"). NEVER calculate one from the other.
3. Vague words like "cheap", "low cost", "urgent", "fast", or "good quality" are NOT numbers. Leave numeric fields null when only vague words are used.
4. Set "cleared_fields" to [] unless the user explicitly asks to remove or clear a previously set constraint (e.g., "no budget", "remove brand preference"). NEVER put newly provided or updated fields into "cleared_fields".
5. Output ONLY a JSON object with these keys:
{
  "item_name": string or null,
  "category": string or null,
  "quantity": integer or null,
  "max_unit_price": number or null,
  "total_budget": number or null,
  "currency": "INR",
  "delivery_location": string or null,
  "delivery_deadline_days": integer or null,
  "specifications": object (key-value pairs of item attributes) or {},
  "brand_preference": string or null,
  "minimum_supplier_rating": number or null,
  "supplier_preferences": string or null,
  "priority_focus": "price" | "delivery_speed" | "quality" | "balanced" | null,
  "cleared_fields": [],
  "ambiguous_notes": []
}"""

def check_ollama_status() -> OllamaStatusResponse:
    """Check whether local Ollama runtime is reachable and whether configured model is present."""
    base_url = settings.OLLAMA_BASE_URL.rstrip("/")
    model_name = settings.OLLAMA_MODEL
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("models", [])
            installed_names = [m.get("name", "") for m in models if isinstance(m, dict)]
            model_present = any(
                name == model_name or name.startswith(f"{model_name}:")
                for name in installed_names
            )
            return OllamaStatusResponse(
                available=True,
                base_url=base_url,
                configured_model=model_name,
                model_present=model_present,
                error=None if model_present else f"Model '{model_name}' not found in local Ollama tags.",
            )
    except Exception as exc:
        logger.warning("Ollama status check failed: %s", exc.__class__.__name__)
        return OllamaStatusResponse(
            available=False,
            base_url=base_url,
            configured_model=model_name,
            model_present=False,
            error="Local Ollama service is unreachable.",
        )

def extract_requirements_with_llm(
    user_message: str,
    current_state: Optional[Dict[str, Any]] = None,
) -> LLMCandidateExtraction:
    """Call local Ollama model to extract candidate procurement fields and validate with Pydantic."""
    base_url = settings.OLLAMA_BASE_URL.rstrip("/")
    model_name = settings.OLLAMA_MODEL
    timeout_sec = settings.OLLAMA_TIMEOUT_SECONDS

    context_summary = {}
    if current_state:
        for k in (
            "item_name",
            "category",
            "quantity",
            "max_unit_price",
            "total_budget",
            "delivery_location",
            "delivery_deadline_days",
            "specifications",
            "brand_preference",
            "minimum_supplier_rating",
            "priority_focus",
        ):
            if current_state.get(k) is not None:
                context_summary[k] = current_state[k]

    user_prompt = (
        f"Previously extracted known state: {json.dumps(context_summary, default=str)}\n\n"
        f"New user message: {user_message}\n\n"
        "Extract the updated JSON fields based on the new user message."
    )

    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "format": "json",
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 512,
        },
    }

    try:
        with httpx.Client(timeout=timeout_sec) as client:
            response = client.post(f"{base_url}/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
    except httpx.TimeoutException as exc:
        logger.error("Ollama extraction timed out after %ss", timeout_sec)
        raise OllamaUnavailableError("Local AI model timed out while processing the request.") from exc
    except httpx.HTTPError as exc:
        logger.error("Ollama HTTP error: %s", exc.__class__.__name__)
        raise OllamaUnavailableError("Local Ollama service is currently unavailable.") from exc
    except Exception as exc:
        logger.error("Unexpected Ollama error: %s", exc.__class__.__name__)
        raise OllamaUnavailableError("Failed to communicate with local AI service.") from exc

    raw_content = body.get("message", {}).get("content", "")
    if not raw_content or not isinstance(raw_content, str):
        raise OllamaMalformedOutputError("Local AI model returned an empty response.")

    try:
        parsed_json = json.loads(raw_content)
        if not isinstance(parsed_json, dict):
            raise OllamaMalformedOutputError("Local AI model JSON output was not an object.")
        return LLMCandidateExtraction.model_validate(parsed_json)
    except (json.JSONDecodeError, ValidationError) as exc:
        logger.warning("Malformed LLM output rejected: %s", exc.__class__.__name__)
        raise OllamaMalformedOutputError("Local AI model returned invalid structured output.") from exc


def generate_grounded_recommendation_rationale(
    deterministic_rationale: str,
    recommended_supplier_name: Optional[str],
    recommended_unit_price_str: Optional[str],
    recommended_total_price_str: Optional[str],
    recommended_delivery_days: Optional[int],
    ineligible_supplier_names: list[str],
) -> tuple[str, str]:
    """
    Optionally ask local Ollama to polish the recommendation rationale while enforcing strict
    fact grounding.
    Returns (final_rationale_text, explanation_source) where explanation_source is
    'ollama_grounded' or 'deterministic'.
    Never decides eligibility or ranking, and falls back to deterministic_rationale if Ollama
    is unavailable, slow, or omits/alters any verified supplier name or numeric fact.
    """
    if not recommended_supplier_name:
        return deterministic_rationale, "deterministic"

    base_url = settings.OLLAMA_BASE_URL.rstrip("/")
    model_name = settings.OLLAMA_MODEL

    system_prompt = (
        "You are a procurement analyst assistant. Rewrite the provided backend-verified "
        "recommendation summary into 2-3 concise, clear sentences. "
        "CRITICAL: You MUST include the exact recommended supplier name, the exact unit price, "
        "the exact total price, and the exact delivery days verbatim as given. "
        "NEVER invent numbers, discounts, or supplier facts. NEVER recommend an excluded supplier."
    )
    user_prompt = f"Backend-verified summary:\n{deterministic_rationale}"

    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 220,
        },
    }

    try:
        with httpx.Client(timeout=8.0) as client:
            response = client.post(f"{base_url}/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
    except Exception as exc:
        logger.info("Ollama rationale generation unavailable (%s); using deterministic rationale.", exc.__class__.__name__)
        return deterministic_rationale, "deterministic"

    candidate_text = (body.get("message", {}) or {}).get("content", "")
    if not candidate_text or not isinstance(candidate_text, str):
        return deterministic_rationale, "deterministic"

    cleaned = candidate_text.strip()
    lower_text = cleaned.lower()

    # Strict fact verification:
    # 1. Recommended supplier name must appear verbatim (case-insensitive)
    if recommended_supplier_name.lower() not in lower_text:
        return deterministic_rationale, "deterministic"

    # 2. Numeric unit price and total price digits must appear in the text
    normalized_digits_text = cleaned.replace(",", "")
    if recommended_unit_price_str:
        raw_unit = recommended_unit_price_str.replace(",", "").split(".")[0]
        if raw_unit not in normalized_digits_text:
            return deterministic_rationale, "deterministic"

    if recommended_total_price_str:
        raw_total = recommended_total_price_str.replace(",", "").split(".")[0]
        if raw_total not in normalized_digits_text:
            return deterministic_rationale, "deterministic"

    if recommended_delivery_days is not None:
        if str(recommended_delivery_days) not in normalized_digits_text:
            return deterministic_rationale, "deterministic"

    # 3. Ensure no ineligible supplier is falsely claimed as "recommended"
    for inelig_name in ineligible_supplier_names:
        inelig_lower = inelig_name.lower()
        if f"recommend {inelig_lower}" in lower_text or f"recommended supplier is {inelig_lower}" in lower_text:
            return deterministic_rationale, "deterministic"

    # Append deterministic breakdown so full audit details are always preserved
    combined = f"{cleaned}\n\nVerified Breakdown: {deterministic_rationale}"
    return combined, "ollama_grounded"

