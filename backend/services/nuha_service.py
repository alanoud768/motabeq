import json
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI


logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

API_KEY = os.getenv("API_KEY", "")
BASE_URL = os.getenv("BASE_URL", "https://elmodels.ngrok.app/v1")
MODEL_NAME = os.getenv("MODEL_NAME", "nuha-2.0")

client = OpenAI(
    api_key=API_KEY,
    base_url=BASE_URL
)


DEFAULT_EXPOSURE_TEXT = "يتطلب التقدير المالي الأولي مزيداً من المعلومات"

SAFE_FALLBACK_RESPONSE = {
    "compliance": 0,
    "local_content": 0,
    "risk_score": 0,
    "financial_risk": DEFAULT_EXPOSURE_TEXT,
    "issue": "تعذر استخراج نتيجة صالحة",
    "analysis": "لم يتمكن النظام من إرجاع مخرجات مطابقة للصيغة المطلوبة بناءً على النص المدخل.",
    "suggestion": "يرجى إعادة المحاولة بعد التحقق من النص المدخل وصيغة الطلب."
}


REQUIRED_KEYS = {
    "compliance",
    "local_content",
    "risk_score",
    "financial_risk",
    "issue",
    "analysis",
    "suggestion",
}


GREETING_PATTERNS = [
    r"^\s*(hi|hello|hey|hola)\s*$",
    r"^\s*(مرحبا|اهلا|أهلا|هلا|السلام عليكم|سلام|هاي)\s*$",
]


NUMBER_PATTERN = re.compile(r"\d+(?:[,\.\u0660-\u0669]\d+)*%?")

RISK_HEURISTICS = [
    (r"دون\s+(?:حاجة\s+إلى\s+)?(?:إشعار|إخطار)", 18),
    (r"دون\s+حد\s+أعلى", 20),
    (r"يتنازل\s+الطرف\s+الثاني", 18),
    (r"يحق\s+للطرف\s+الأول\s+فرض", 16),
    (r"بناءً?\s+على\s+تقدير(?:ه)?\s+المنفرد|تقدير\s+أحادي", 20),
    (r"لا\s+يلتزم\s+الطرف\s+الثاني", 12),
    (r"لا\s+يلتزم\s+بأي\s+نسبة\s+للمحتوى\s+المحلي", 22),
    (r"لا\s+يقدم\s+(?:تقارير|مستندات|وثائق)", 14),
    (r"عدم\s+الالتزام\s+بمتطلبات\s+المحتوى\s+المحلي", 18),
    (r"غرامة", 10),
    (r"خصم", 10),
]

MITIGATING_HEURISTICS = [
    (r"أولوية\s+للموردين\s+المحليين", 10),
    (r"سجلات\s+موثقة|وثائق\s+منشأ|شهادات\s+المنشأ", 12),
    (r"تقارير\s+(?:شهرية|دورية|أسبوعية)", 10),
    (r"يحق\s+للطرف\s+الأول\s+مراجعة", 8),
    (r"التحقق\s+منها\s+دوري", 8),
    (r"معايير\s+موضوعية", 10),
    (r"إشعار\s+كتابي", 8),
]


def _coerce_percentage(value, default=0):
    try:
        return max(0, min(100, int(value)))
    except Exception:
        return default


def _normalize_financial_risk(value) -> str:
    text = str(value or "").strip()
    if not text:
        return DEFAULT_EXPOSURE_TEXT

    if text.isdigit():
        amount = int(text)
        return f"{amount:,} ريال"

    return text


def _normalize_result(data: dict) -> dict:
    result = dict(SAFE_FALLBACK_RESPONSE)

    result["compliance"] = _coerce_percentage(data.get("compliance", 0))
    result["local_content"] = _coerce_percentage(data.get("local_content", 0))

    risk_score = data.get("risk_score", data.get("financial_risk", 0))
    result["risk_score"] = _coerce_percentage(risk_score)
    result["financial_risk"] = _normalize_financial_risk(data.get("financial_risk"))

    issue = str(data.get("issue", "")).strip()
    analysis = str(data.get("analysis", "")).strip()
    suggestion = str(data.get("suggestion", "")).strip()

    result["issue"] = issue or SAFE_FALLBACK_RESPONSE["issue"]
    result["analysis"] = analysis or SAFE_FALLBACK_RESPONSE["analysis"]
    result["suggestion"] = suggestion or SAFE_FALLBACK_RESPONSE["suggestion"]

    return result


def _build_failure_response(exc: Exception | None = None) -> dict:
    result = dict(SAFE_FALLBACK_RESPONSE)
    if exc is not None:
        result["debug_error"] = str(exc)
    return result


def _looks_like_greeting(text: str) -> bool:
    normalized = text.strip().lower()
    return any(re.match(pattern, normalized, re.IGNORECASE) for pattern in GREETING_PATTERNS)


def _extract_numeric_tokens(text: str) -> list[str]:
    seen = []
    for match in NUMBER_PATTERN.findall(text):
        token = match.strip()
        if token and token not in seen:
            seen.append(token)
    return seen


def _normalize_numeric_token(token: str) -> str:
    return token.replace(",", "").replace("،", "").strip()


def _extract_numeric_set(text: str) -> set[str]:
    return {_normalize_numeric_token(token) for token in _extract_numeric_tokens(text)}


def _classify_issue_type(source_text: str, issue: str, analysis: str) -> str:
    combined = f"{source_text}\n{issue}\n{analysis}"

    if re.search(r"غرامة|خصم|جزاء|تقدير منفرد|تقدير أحادي|سلطة أحادية|دون حد أعلى", combined):
        return "penalties"
    if re.search(r"إشعار|اعتراض|دفوع|التنازل.*الاعتراض|إخطار", combined):
        return "notice_objection"
    if re.search(r"المحتوى المحلي|الموردين المحليين|شهادات المنشأ|وثائق منشأ|سجلات", combined):
        return "local_content_docs"
    if re.search(r"تقارير|مراجعة|تدقيق|التحقق|سجلات", combined):
        return "reporting_audit"

    return "generic"


def _build_hybrid_suggestion(issue_type: str, source_text: str) -> str:
    if issue_type == "penalties":
        return (
            "ويكون توقيع أي غرامة أو خصم مرتبط بهذا البند بعد التحقق من الإخلال وفق معايير موضوعية "
            "منصوص عليها في العقد، وبعد إشعار الطرف الثاني كتابةً بسبب الإجراء وتمكينه من تقديم "
            "دفوعه ومستنداته قبل اعتماد الجزاء."
        )

    if issue_type == "notice_objection":
        return (
            "ويكون إشعار الطرف الآخر كتابةً بأي واقعة مؤثرة على تنفيذ العقد جزءاً من إجراءات هذا البند، "
            "ولا يعتد بأي إجراء أو مطالبة إلا بعد تمكين الطرف المعني من تقديم دفوعه ومستنداته "
            "وفق الآلية التعاقدية المعتمدة."
        )

    if issue_type == "local_content_docs":
        return (
            "ويثبت الالتزام بمتطلبات المحتوى المحلي وفق المعايير المعتمدة في العقد من خلال وثائق المنشأ "
            "والسجلات المؤيدة وتقارير المتابعة ذات الصلة، مع إتاحة مراجعتها والتحقق منها عند الطلب."
        )

    if issue_type == "reporting_audit":
        return (
            "وتحفظ السجلات والوثائق المرتبطة بتنفيذ الالتزامات محل هذا البند، وتقدم التقارير الدورية "
            "والمستندات المؤيدة متى طُلب ذلك، بما يتيح التحقق والمراجعة وفق ما ينص عليه العقد."
        )

    return (
        "ويفسر هذا البند ويطبق على نحو يضمن وضوح الالتزامات والإجراءات المرتبطة به، "
        "واستناد أي مطالبة أو إجراء إلى معايير موضوعية وإشعار مكتوب وتمكين الطرف المعني "
        "من تقديم ما لديه من دفوع ومستندات قبل اتخاذ القرار."
    )


def _sanitize_suggestion(source_text: str, suggestion: str, issue: str, analysis: str) -> str:
    clean_suggestion = " ".join(str(suggestion or "").split()).strip()
    issue_type = _classify_issue_type(source_text, issue, analysis)

    if not clean_suggestion:
        return _build_hybrid_suggestion(issue_type, source_text)

    source_numbers = _extract_numeric_set(source_text)
    suggestion_numbers = _extract_numeric_set(clean_suggestion)

    unsupported = [token for token in suggestion_numbers if token not in source_numbers]
    if unsupported:
        return _build_hybrid_suggestion(issue_type, source_text)

    if re.search(r"أيام|يوم|مهلة|لا تتجاوز|حد أقصى|جهة محايدة|قرار قضائي نهائي", clean_suggestion):
        return _build_hybrid_suggestion(issue_type, source_text)

    return clean_suggestion


def _sanitize_suggestion(
    source_text: str,
    suggestion: str,
    issue: str = "",
    analysis: str = "",
) -> str:
    clean_suggestion = " ".join(str(suggestion or "").split()).strip()

    if not clean_suggestion:
        return SAFE_FALLBACK_RESPONSE["suggestion"]

    source_numbers = _extract_numeric_set(source_text)
    suggestion_numbers = _extract_numeric_set(clean_suggestion)

    unsupported = [token for token in suggestion_numbers if token not in source_numbers]
    if unsupported:
        sanitized = clean_suggestion
        for token in unsupported:
            token_pattern = rf"(?<![\d,\.\u0660-\u0669]){re.escape(token)}(?![\d,\.\u0660-\u0669%])"
            sanitized = re.sub(token_pattern, "", sanitized)
        sanitized = " ".join(sanitized.split()).strip(" ،,.-")
        if sanitized:
            return sanitized
        return SAFE_FALLBACK_RESPONSE["suggestion"]

    return clean_suggestion


def _heuristic_risk_score(text: str) -> int:
    score = 10

    for pattern, weight in RISK_HEURISTICS:
        if re.search(pattern, text, re.IGNORECASE):
            score += weight

    for pattern, weight in MITIGATING_HEURISTICS:
        if re.search(pattern, text, re.IGNORECASE):
            score -= weight

    return max(0, min(100, score))


def _stabilize_risk_score(source_text: str, model_score: int) -> int:
    heuristic = _heuristic_risk_score(source_text)
    # Keep the model's score unless deterministic red flags indicate it is understated.
    stabilized = model_score
    if heuristic >= 85 and stabilized < 80:
        stabilized = 80
    elif heuristic >= 70 and stabilized < 70:
        stabilized = 70
    elif heuristic <= 20 and stabilized > 40:
        stabilized = 40

    return max(0, min(100, stabilized))


def check_nuha_connection() -> dict:
    if not API_KEY:
        return {
            "ok": False,
            "api_key_present": False,
            "base_url": BASE_URL,
            "model": MODEL_NAME,
            "error": "Missing API_KEY in environment",
        }

    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": "Return exactly this JSON: {\"ok\": true}"}],
            stream=False,
            temperature=0,
        )

        return {
            "ok": True,
            "api_key_present": True,
            "base_url": BASE_URL,
            "model": MODEL_NAME,
            "response_preview": response.choices[0].message.content.strip()[:200],
        }
    except Exception as exc:
        logger.exception("Nuha connection check failed")
        return {
            "ok": False,
            "api_key_present": True,
            "base_url": BASE_URL,
            "model": MODEL_NAME,
            "error": str(exc),
        }


def analyze_with_nuha(text: str):
    clean_text = (text or "").strip()

    if not clean_text:
        return {
            "compliance": 0,
            "local_content": 0,
            "risk_score": 0,
            "financial_risk": DEFAULT_EXPOSURE_TEXT,
            "issue": "لا يوجد نص جاهز للتحليل.",
            "analysis": "الرسالة الحالية لا تحتوي على محتوى تعاقدي كافٍ لإجراء مراجعة موثوقة.",
            "suggestion": "أرسل نص العقد أو ارفع ملف PDF وحدد ما إذا كنت تريد ملخصاً عاماً أو مراجعة بند محدد."
        }

    if _looks_like_greeting(clean_text):
        return {
            "compliance": 0,
            "local_content": 0,
            "risk_score": 0,
            "financial_risk": DEFAULT_EXPOSURE_TEXT,
            "issue": "لا توجد ملاحظة تعاقدية في هذه الرسالة.",
            "analysis": "أهلاً بك. يمكنني مساعدتك في مراجعة العقد، تلخيص المخاطر، وشرح البنود بلغة واضحة ومهنية.",
            "suggestion": "أرسل نص العقد أو ارفع ملف PDF، وحدد إن كنت تريد ملخصاً تنفيذياً أو مراجعة بند معين."
        }

    numeric_tokens = _extract_numeric_tokens(clean_text)
    allowed_numbers_text = ", ".join(numeric_tokens) if numeric_tokens else "لا توجد أرقام أو نسب أو مدد صريحة في النص"

    prompt = f"""
You are a senior legal reviewer for contracts, procurement compliance, and local content obligations.

Your task is to analyze the contract text and return one clean, production-ready JSON object for a user-facing application.

STRICT OUTPUT RULES:
- Return valid JSON only
- Do not return Markdown
- Do not add any text before or after the JSON object
- The JSON must contain exactly these keys and no others:
  compliance, local_content, risk_score, financial_risk, issue, analysis, suggestion

RELIABILITY RULES:
- Base the result only on the provided contract text
- Do not invent facts, obligations, percentages, penalties, or legal references not supported by the text
- If the text is incomplete or unclear, say so directly in professional Arabic
- Focus on the single most important issue only
- If the message is only a greeting or a simple conversational opener, respond in friendly professional Arabic and guide the user to send the contract text or upload a file

SCORING RULES:
- Scores must be internally consistent
- risk_score is a risk severity score from 0 to 100, not a currency amount
- If the text lacks a clear compliance mechanism, documentation requirement, reporting obligation, audit trail, local content measurement method, or supplier preference control, do not return a zero-risk interpretation
- If a material compliance control is missing, risk_score should usually be greater than 0 unless the text clearly eliminates exposure
- If local content obligations are absent or not measurable from the text, local_content should remain conservative and should not be inflated
- If the contract includes explicit local supplier preference, documentation, traceability, and periodic reporting, compliance may increase and risk_score may decrease

FINANCIAL EXPOSURE RULES:
- financial_risk must be Arabic text representing estimated financial exposure, not just a bare number
- If the contract text contains enough financial basis such as contract value, penalties, deductions, guarantees, damages, or measurable exposure, return a concise Arabic currency estimate or range such as:
  "5,000 ريال"
  "من 10,000 إلى 25,000 ريال"
  "أكثر من 50,000 ريال"
- If the contract text does not contain enough financial information, return exactly:
  "يتطلب التقدير المالي مزيداً من المعلومات"
- Do not fabricate a currency estimate when the text does not support it

LANGUAGE AND STYLE RULES:
- JSON keys stay in English
- Values for issue, analysis, suggestion, and financial_risk must be in Arabic
- Write in polished professional Arabic that is concise, natural, and easy to understand
- The wording should feel like it was written by an experienced legal and compliance professional
- Use clear user-friendly language without slang, filler, repetition, or awkward phrasing
- Avoid dramatic wording and avoid generic statements that do not add meaning

FIELD REQUIREMENTS:
- compliance: integer from 0 to 100 for the overall compliance level
- local_content: integer from 0 to 100 based only on what is explicitly supported by the text
- risk_score: integer from 0 to 100 representing overall risk severity
- financial_risk: Arabic text for estimated financial exposure, or exactly "يتطلب التقدير المالي مزيداً من المعلومات" when unsupported by the text
- issue: one short sentence in Arabic summarizing the most important issue in a direct and professional way
- analysis: one or two short sentences in Arabic explaining the issue, why it matters, and its compliance or financial impact
- suggestion: one concise rewritten contractual clause in Arabic, written as ready-to-insert legal wording
- For greeting-only or non-contract-opening messages, suggestion may be a short next-step instruction in Arabic instead of legal clause wording
- Avoid vague placeholders such as "نسبة" on their own; when referring to the required local content threshold, prefer wording like "بنسبة لا تقل عن النسبة المعتمدة في العقد" when the exact percentage is not stated in the text
- The suggestion must sound like refined contract text, not a command, not a legal memo, and not an instruction issued from outside the contract
- When possible, phrase the suggestion as a replacement or improved version of the problematic clause itself
- Keep the tone neutral, contractual, and suitable for direct insertion into the agreement
- Do not invent exact amounts, percentages, deadlines, caps, or numeric thresholds unless they are explicitly present in the source text
- If the source text does not contain a needed number, use neutral contractual wording instead of creating one
- Reuse only the numeric values already present in the source text when drafting the suggestion
- The suggestion must correct the unfairness or imbalance in the clause itself, not merely add procedure around the same harsh result
- If the original clause gives one party unilateral or unlimited power, the rewritten clause should restore balance by adding objective criteria, notice, verification, and a fair opportunity to respond
- Do not preserve punitive or one-sided wording unless the source text clearly justifies it and the rewritten clause makes it balanced
- If the source text contains harsh numbers, you may reference them only when necessary, but do not automatically repeat them if a neutral rebalancing clause can solve the issue more correctly
- Prefer correcting unilateral discretion, unlimited penalties, waiver of rights, and lack of notice over simply restating the same sanction with extra formalities
- If you reuse a number from the source text, keep its legal function exactly as stated in the source; do not convert a fixed amount into a cap, do not convert a cap into a fixed amount, and do not reinterpret the percentage structure
- If using the original number would still produce an unbalanced clause, omit the number and rewrite the clause with neutral balancing language instead of modifying its legal meaning
- The suggestion should read like polished contractual drafting used by a professional lawyer: concise, balanced, precise, and free of awkward repetition or explanatory tone

QUALITY RULES:
- Make the analysis concise but meaningful
- Make the issue easy for a non-specialist decision-maker to understand
- Make the suggestion practical, legally worded, and directly tied to the same issue
- Avoid repeating the same sentence structure across all fields
- Do not use bullet points inside the values
- Do not mention that you are an AI, do not mention assumptions, and do not mention missing context unless it is necessary to explain uncertainty

SOURCE NUMBERS:
- The following numeric values appear explicitly in the source text and may be reused if relevant:
  {allowed_numbers_text}
- Any numeric value not listed above must not be introduced in the suggestion
- If no numeric value is listed, the suggestion must not contain any invented number, percentage, limit, or deadline

OUTPUT TEMPLATE:
{{
  "compliance": 0,
  "local_content": 0,
  "risk_score": 0,
  "financial_risk": "يتطلب التقدير المالي مزيداً من المعلومات",
  "issue": "",
  "analysis": "",
  "suggestion": ""
}}

Analyze this contract text:
\"\"\"{clean_text}\"\"\"
"""

    try:
        if not API_KEY:
            return _build_failure_response(ValueError("Missing API_KEY in environment"))

        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            stream=False,
            temperature=0
        )

        content = response.choices[0].message.content.strip()
        parsed = json.loads(content)

        if not isinstance(parsed, dict):
            return _build_failure_response(ValueError("Model response was not a JSON object"))

        if set(parsed.keys()) != REQUIRED_KEYS:
            result = _normalize_result(parsed)
        else:
            result = _normalize_result(parsed)

        result["risk_score"] = _stabilize_risk_score(clean_text, result["risk_score"])
        result["suggestion"] = _sanitize_suggestion(
            clean_text,
            result["suggestion"],
            result["issue"],
            result["analysis"],
        )

        return result

    except Exception as exc:
        logger.exception("Nuha analysis failed")
        return _build_failure_response(exc)
