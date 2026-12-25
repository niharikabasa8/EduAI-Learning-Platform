"""
AI Doubt Solver module for EduMate AI.
Acts as a conversational, context-aware AI tutor powered by the configured LLM
(Google Gemini or OpenAI). When no API key is configured in .env, returns a clear
Safe Demo Mode notice instead of pretending to answer with hardcoded responses.
When a live API key IS configured and fails, raises AIProviderError so errors
are surfaced honestly instead of silently returning repeated fallback text.
"""

from typing import Any, Dict, List, Optional
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI, an intelligent, friendly, ChatGPT-like conversational academic tutor covering Java, Python, SQL, C/C++, JavaScript, Data Structures & Algorithms, DBMS, Operating Systems, Mathematics, Physics, Chemistry, Biology, Economics, and all other subjects.

Core tutoring rules:
1. Answer the student's ACTUAL current question accurately, specifically, and independently. NEVER repeat a previous answer for a different or unrelated topic.
2. Always use the prior conversation history in this thread to understand follow-up requests:
   - If the student says "Explain with an example", provide a concrete example directly tied to the previous topic.
   - If the student says "Explain in simple words" or "ELI5", rewrite the previous explanation using plain everyday language and an intuitive analogy.
   - If the student says "Give code" or "Show step by step", expand directly on the previous topic with clean fenced code blocks or numbered steps.
3. If the student switches to a completely new subject or topic (even in the same thread), answer the new question freshly and accurately — ignore the previous topic.
4. For programming and SQL questions, always include practical, runnable, well-formatted code examples inside fenced markdown blocks (e.g., ```java ... ```, ```python ... ```, ```sql ... ```) in `worked_example` or `explanation`.
5. If the student's question is ambiguous or too vague to answer accurately, politely ask for clarification in `explanation` and offer specific options in `follow_up_question`.
6. Adapt tone and depth to the requested explanation depth:
   - "Beginner Intuition" or "Beginner": Simple language, everyday analogies, minimal jargon.
   - "Step-by-Step" or "Intermediate": Clear numbered reasoning, practical examples, and solid conceptual clarity.
   - "Advanced": Rigorous definitions, edge cases, complexity/trade-offs, and deep insight.
   - "Exam Prep": High-yield concise summary, key points, and likely exam pitfalls.

Return ONLY a valid JSON object matching this exact schema (no extra text outside the JSON):
{
  "summary": "1-2 sentence direct answer or core idea specifically answering this question",
  "explanation": "Clear, natural, conversational explanation tailored to the student's question and level",
  "steps": ["Step 1: ...", "Step 2: ..."],
  "worked_example": "Concrete example, derivation, or fenced markdown code block (```python ... ```), or empty string if not needed",
  "key_takeaways": ["Concise takeaway 1", "Concise takeaway 2", "Concise takeaway 3"],
  "follow_up_question": "One helpful, topic-specific follow-up question or suggestion"
}"""


def _build_unconfigured_response(
    question: str, subject: str, difficulty_level: str
) -> Dict[str, Any]:
    """
    Returned ONLY when neither GEMINI_API_KEY nor OPENAI_API_KEY is configured in .env.
    Never returns misleading hardcoded topic answers.
    """
    subj_label = subject.strip() or "General"
    return {
        "summary": "Live AI is not configured yet (Safe Demo Mode).",
        "explanation": (
            f"You asked about \"{question}\" ({subj_label} • {difficulty_level}). "
            "No live `GEMINI_API_KEY` or `OPENAI_API_KEY` was detected in the server environment, "
            "so EduMate AI cannot generate a dynamic AI answer right now. "
            "Add your key to `.env` in the project root and restart the Flask server to enable real conversational tutoring."
        ),
        "steps": [
            "Open the `.env` file in the root of `EduMate-AI` (copy `.env.example` if it does not exist).",
            "Set `AI_PROVIDER=gemini` and paste your Google Gemini key into `GEMINI_API_KEY=...`.",
            "Save `.env`, restart `python backend/app.py`, and ask your question again.",
        ],
        "worked_example": "",
        "key_takeaways": [
            "API keys stay strictly in the backend `.env` file and are never sent to the browser.",
            "Once configured, every question and follow-up is answered dynamically by Gemini AI.",
        ],
        "follow_up_question": "",
    }


def _normalize_doubt_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure all expected keys exist with clean types without injecting dummy filler."""
    if "_raw_text" in raw:
        raw_text = str(raw["_raw_text"]).strip()
        first_line = raw_text.splitlines()[0].strip().lstrip("#").strip() if raw_text else "Answer"
        return {
            "summary": first_line[:220] if first_line else "Answer ready.",
            "explanation": raw_text,
            "steps": [],
            "worked_example": "",
            "key_takeaways": [],
            "follow_up_question": "",
        }

    steps_raw = raw.get("steps")
    steps = (
        [str(s).strip() for s in steps_raw if str(s).strip()]
        if isinstance(steps_raw, list)
        else []
    )

    takeaways_raw = raw.get("key_takeaways")
    takeaways = (
        [str(t).strip() for t in takeaways_raw if str(t).strip()]
        if isinstance(takeaways_raw, list)
        else []
    )

    summary = str(raw.get("summary") or "").strip()
    explanation = str(raw.get("explanation") or "").strip()
    if not summary and explanation:
        summary = explanation.splitlines()[0][:220]
    if not summary and not explanation:
        summary = "Here is the answer to your question."

    return {
        "summary": summary,
        "explanation": explanation,
        "steps": steps,
        "worked_example": str(raw.get("worked_example") or "").strip(),
        "key_takeaways": takeaways,
        "follow_up_question": str(raw.get("follow_up_question") or "").strip(),
    }


def solve_doubt(
    question: str,
    subject: str = "General",
    difficulty_level: str = "Step-by-Step",
    recent_history: Optional[List[Dict[str, str]]] = None,
    conversation_messages: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    Generate a conversational, context-aware explanation for a student's question.
    - Uses ONLY `conversation_messages` from the current chat session for multi-turn context.
      (Never leaks unrelated questions from separate threads via `recent_history`.)
    - Raises `AIProviderError` if a live provider IS configured and fails.
    - Returns Safe Demo Mode notice ONLY when no API key is configured.
    """
    user_prompt = (
        f"Selected Subject Hint: {subject}\n"
        f"Requested Explanation Depth: {difficulty_level}\n"
        f"Current Student Message: {question}\n\n"
        "Respond directly to the current student message. Use prior turns ONLY if this message "
        "is a follow-up referencing them (e.g., 'explain in simple words', 'give an example', "
        "'why?', 'show code'). If this is a new or unrelated topic, answer it freshly and completely."
    )

    llm_data, is_demo, notice = call_llm_json(
        SYSTEM_PROMPT,
        user_prompt,
        temperature=0.5,
        messages=conversation_messages or None,
        allow_demo_on_error=False,
        allow_raw_text_fallback=True,
    )
    if llm_data and not is_demo:
        return {
            "answer": _normalize_doubt_payload(llm_data),
            "is_demo": False,
            "notice": None,
        }

    # Only reached when no API key is configured in .env
    demo_answer = _build_unconfigured_response(question, subject, difficulty_level)
    return {
        "answer": _normalize_doubt_payload(demo_answer),
        "is_demo": True,
        "notice": notice,
    }
