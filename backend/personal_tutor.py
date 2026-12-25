"""
AI Personal Tutor module for EduMate AI.
Adapts explanations, analogies, practical examples, and follow-up suggestions
to each student's selected subject, learning level, and real SQLite performance history.
"""

from typing import Any, Dict, List, Optional
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI Personal Tutor — a dedicated 1-on-1 academic mentor.
Tailor every explanation to the student's selected subject, topic, learning level, and past performance profile:
- Beginner: Start from everyday analogies, avoid heavy jargon, reinforce fundamentals gently.
- Intermediate: Balance intuitive mental models with formal definitions and practical applications.
- Advanced: Dive deep into rigorous edge cases, mathematical/algorithmic trade-offs, and synthesis.
If the student has weak topics or low recent quiz scores in this subject, proactively clarify common misconceptions.
Return ONLY a valid JSON object matching this exact schema:
{
  "adaptive_note": "1 short sentence explaining how this lesson was adapted to the student's level/performance",
  "concept_overview": "Clear, engaging explanation using simple analogies and intuition",
  "practical_examples": [
    {
      "title": "Example title",
      "content": "Concrete worked example, code snippet, or numerical walkthrough",
      "takeaway": "Why this example matters"
    }
  ],
  "common_pitfalls": ["Misconception or mistake to avoid"],
  "learning_suggestions": [
    "Follow-up learning action or question to explore next",
    "Another suggested next step"
  ],
  "quick_check_question": "One quick self-check question for the student to answer in the next turn"
}"""


def _build_demo_tutor_response(
    message: str,
    subject: str,
    learning_level: str,
    performance_profile: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate an adaptive Safe Demo Mode tutoring response."""
    avg_score = performance_profile.get("average_score", 0.0)
    weak = performance_profile.get("weak_topics", [])
    weak_hint = (
        f"Focusing extra care on weak areas like {weak[0]['topic']} ({weak[0]['percentage']}%)."
        if weak
        else f"Tailored for {learning_level} level (current quiz avg: {avg_score}%)."
    )

    return {
        "adaptive_note": f"{weak_hint} (Safe Demo Mode — add GEMINI_API_KEY in .env for live adaptive tutoring.)",
        "concept_overview": (
            f"Let's break down '{message[:90]}' in {subject} at the {learning_level} level. "
            "Think of the core concept like organizing a library: first establish the rule that governs how items relate, "
            "then test how edge cases behave when inputs scale or change."
        ),
        "practical_examples": [
            {
                "title": f"Worked {subject} Example ({learning_level})",
                "content": (
                    f"1. Start with a minimal input or base case for '{message[:50]}'.\n"
                    "2. Trace one transformation step at a time while checking invariants.\n"
                    "3. Verify the final state against the core definition."
                ),
                "takeaway": "Small, concrete traces turn abstract rules into lasting intuition.",
            }
        ],
        "common_pitfalls": [
            "Jumping to formulas or code before verifying boundary conditions.",
            "Confusing correlation or surface syntax with the underlying mechanism.",
        ],
        "learning_suggestions": [
            f"Ask me to walk through a harder {subject} problem step by step",
            f"Compare this concept with a related topic in {subject}",
            "Take a 5-question practice quiz to lock in mastery",
        ],
        "quick_check_question": f"In your own words, what is the main condition or rule behind '{message[:60]}'?",
    }


def _normalize_tutor_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    examples = raw.get("practical_examples")
    norm_examples: List[Dict[str, str]] = []
    if isinstance(examples, list):
        for ex in examples[:4]:
            if isinstance(ex, dict):
                norm_examples.append(
                    {
                        "title": str(ex.get("title") or "Worked Example"),
                        "content": str(ex.get("content") or ""),
                        "takeaway": str(ex.get("takeaway") or ""),
                    }
                )
    if not norm_examples:
        norm_examples = [
            {
                "title": "Practical Walkthrough",
                "content": "Apply the core rule to a small concrete input and trace each step.",
                "takeaway": "Concrete examples verify your mental model.",
            }
        ]

    pitfalls = raw.get("common_pitfalls")
    if not isinstance(pitfalls, list) or not pitfalls:
        pitfalls = ["Double-check edge cases and core assumptions."]

    suggestions = raw.get("learning_suggestions")
    if not isinstance(suggestions, list) or not suggestions:
        suggestions = ["Ask for another worked example", "Test yourself with a practice quiz"]

    return {
        "adaptive_note": str(raw.get("adaptive_note") or "Tailored to your learning profile."),
        "concept_overview": str(raw.get("concept_overview") or ""),
        "practical_examples": norm_examples,
        "common_pitfalls": [str(p) for p in pitfalls],
        "learning_suggestions": [str(s) for s in suggestions],
        "quick_check_question": str(
            raw.get("quick_check_question")
            or "Try explaining the key idea in 1-2 sentences — I'll check your understanding!"
        ),
    }


def tutor_respond(
    message: str,
    subject: str = "Computer Science",
    learning_level: str = "Intermediate",
    performance_profile: Optional[Dict[str, Any]] = None,
    conversation_messages: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Generate an adaptive personal tutor response."""
    profile = performance_profile or {}
    weak_str = ", ".join(
        f"{w['topic']} ({w['percentage']}%)" for w in profile.get("weak_topics", [])[:4]
    ) or "None identified yet"
    strong_str = ", ".join(
        f"{s['topic']} ({s['percentage']}%)" for s in profile.get("strong_topics", [])[:3]
    ) or "None yet"

    user_prompt = (
        f"Student Profile:\n"
        f"- Subject Focus: {subject}\n"
        f"- Selected Learning Level: {learning_level}\n"
        f"- Overall Quiz Average: {profile.get('average_score', 0)}%\n"
        f"- Weak Topics: {weak_str}\n"
        f"- Strong Topics: {strong_str}\n"
        f"- Student Learning Goals: {profile.get('learning_goals') or 'Build strong conceptual mastery'}\n\n"
        f"Student Message / Question:\n{message}\n\n"
        "Respond as their personal 1-on-1 AI tutor with simple analogies, practical examples, and next-step guidance."
    )

    llm_data, is_demo, notice = call_llm_json(
        SYSTEM_PROMPT,
        user_prompt,
        temperature=0.45,
        messages=conversation_messages,
    )
    if llm_data and not is_demo:
        return {
            "reply": _normalize_tutor_payload(llm_data),
            "is_demo": False,
            "notice": None,
        }

    demo_reply = _build_demo_tutor_response(message, subject, learning_level, profile)
    return {
        "reply": _normalize_tutor_payload(demo_reply),
        "is_demo": True,
        "notice": notice,
    }
