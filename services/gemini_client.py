"""
Unified LLM client — Gemini primary, Groq fallback.

Flow:
1. Try all Gemini API keys × all Gemini models
2. If everything is quota-exhausted → fall back to Groq
3. Groq uses Llama 3 / Mixtral (free tier: 30 req/min, 14.4K req/day)

All agents call generate_text() — they never know which provider served the response.
"""
import re
import time
import logging
from config import get_settings

logger = logging.getLogger("services.llm")

# ── Gemini state ──
_gemini_keys: list[str] = []
_gemini_key_index = 0
_gemini_exhausted: dict[str, float] = {}

GEMINI_MODELS = [
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
]

GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "mixtral-8x7b-32768",
]

MAX_RETRIES = 3
BASE_RETRY_DELAY = 15.0


# ═══════════════════════════════════════════
#  Gemini
# ═══════════════════════════════════════════

def _load_gemini_keys():
    global _gemini_keys
    if not _gemini_keys:
        raw = get_settings().gemini_api_key
        _gemini_keys = [k.strip() for k in raw.split(",") if k.strip()]
        if _gemini_keys:
            logger.info(f"Loaded {len(_gemini_keys)} Gemini API key(s)")


def _next_gemini_key() -> str | None:
    global _gemini_key_index
    _load_gemini_keys()
    if not _gemini_keys:
        return None

    now = time.time()
    for _ in range(len(_gemini_keys)):
        key = _gemini_keys[_gemini_key_index % len(_gemini_keys)]
        _gemini_key_index += 1

        exhausted_at = _gemini_exhausted.get(key)
        if exhausted_at and (now - exhausted_at) < 300:
            continue
        elif exhausted_at:
            del _gemini_exhausted[key]

        return key
    return None


def _parse_retry_delay(error_msg: str) -> float:
    match = re.search(r'retry in (\d+\.?\d*)', str(error_msg), re.IGNORECASE)
    if match:
        return min(float(match.group(1)) + 2.0, 60.0)
    return BASE_RETRY_DELAY


def _try_gemini(prompt: str, max_tokens: int) -> str | None:
    """Attempt generation via Gemini. Returns None if all keys/models exhausted."""
    import google.generativeai as genai

    _load_gemini_keys()
    if not _gemini_keys:
        return None

    for model_name in GEMINI_MODELS:
        for attempt in range(1, MAX_RETRIES + 1):
            api_key = _next_gemini_key()
            if not api_key:
                logger.warning("All Gemini keys exhausted, skipping remaining models")
                return None

            genai.configure(api_key=api_key)
            key_short = api_key[-6:]

            try:
                model = genai.GenerativeModel(model_name)
                response = model.generate_content(
                    prompt,
                    generation_config=genai.types.GenerationConfig(
                        max_output_tokens=max_tokens,
                        temperature=0.8,
                    ),
                )
                logger.info(f"Gemini OK: {model_name} (key ...{key_short})")
                return response.text.strip()

            except Exception as e:
                error_msg = str(e)
                is_rate_limit = "429" in error_msg or "quota" in error_msg.lower()

                if is_rate_limit and "limit: 0" in error_msg:
                    logger.warning(f"Key ...{key_short} daily quota exhausted on {model_name}")
                    _gemini_exhausted[api_key] = time.time()
                    break
                elif is_rate_limit:
                    delay = _parse_retry_delay(error_msg)
                    logger.warning(f"Rate limit {model_name} ...{key_short}, waiting {delay:.0f}s ({attempt}/{MAX_RETRIES})")
                    time.sleep(delay)
                else:
                    logger.error(f"Gemini error {model_name}: {e}")
                    if attempt < MAX_RETRIES:
                        time.sleep(3 * attempt)
                    else:
                        break

        logger.info(f"Gemini model {model_name} failed, trying next...")

    return None


# ═══════════════════════════════════════════
#  Groq (fallback)
# ═══════════════════════════════════════════

def _try_groq(prompt: str, max_tokens: int) -> str | None:
    """Attempt generation via Groq. Returns None if not configured or all models fail."""
    groq_key = get_settings().groq_api_key
    if not groq_key:
        logger.warning("GROQ_API_KEY is empty in .env — cannot fall back to Groq")
        return None

    logger.info(f"Attempting Groq fallback (key ...{groq_key[-6:]})")

    try:
        from groq import Groq
    except ImportError:
        logger.error("groq package not installed in venv! Run: pip install groq")
        return None

    client = Groq(api_key=groq_key)

    for model_name in GROQ_MODELS:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                logger.info(f"Groq trying {model_name} (attempt {attempt}/{MAX_RETRIES})")
                response = client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=max_tokens,
                    temperature=0.8,
                )
                text = response.choices[0].message.content.strip()
                logger.info(f"Groq OK: {model_name} — {len(text)} chars")
                return text

            except Exception as e:
                error_msg = str(e)
                is_rate_limit = "429" in error_msg or "rate" in error_msg.lower()

                if is_rate_limit:
                    delay = 10 * attempt
                    logger.warning(f"Groq rate limit {model_name}, waiting {delay}s ({attempt}/{MAX_RETRIES})")
                    time.sleep(delay)
                else:
                    logger.error(f"Groq error {model_name}: {type(e).__name__}: {e}")
                    if attempt < MAX_RETRIES:
                        time.sleep(2 * attempt)
                    else:
                        break

        logger.warning(f"Groq model {model_name} failed, trying next...")

    return None


# ═══════════════════════════════════════════
#  Public API — agents call this
# ═══════════════════════════════════════════

def generate_text(prompt: str, max_tokens: int = 1000, model: str = None) -> str:
    """
    Generate text using the best available LLM provider.
    Tries Gemini first (all keys × all models), then falls back to Groq.
    """
    # 1. Try Gemini
    result = _try_gemini(prompt, max_tokens)
    if result:
        return result

    # 2. Fall back to Groq
    logger.info("All Gemini attempts failed — falling back to Groq")
    result = _try_groq(prompt, max_tokens)
    if result:
        return result

    # 3. Nothing worked
    raise RuntimeError(
        "All LLM providers exhausted.\n"
        "Gemini: All API keys hit daily quota limit.\n"
        "Groq: Not configured or also rate-limited.\n"
        "Fix: Add GROQ_API_KEY to .env (free at https://console.groq.com/keys) "
        "or wait for Gemini quota reset."
    )
