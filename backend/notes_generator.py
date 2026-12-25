"""
Smart Notes Generator module for EduMate AI.
Transforms lengthy lecture transcripts, textbook passages, or PDF documents
into organized study notes: summary, key points, definitions, and exam Q&A.
"""

import re
from typing import Any, Dict, List
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI, an expert academic note-taker and study designer.
Transform the provided study material into clean, well-organized, high-yield college study notes.
Return ONLY a valid JSON object matching this exact schema:
{
  "title": "Concise descriptive title for these notes",
  "summary": "Clear 2-4 sentence executive summary capturing the core thesis and scope",
  "key_points": [
    "Important concept or takeaway (clear and concise)",
    "Another key point with page reference if present in source"
  ],
  "definitions": [
    {
      "term": "Key Term or Formula",
      "definition": "Clear, accurate definition or explanation"
    }
  ],
  "important_questions": [
    {
      "question": "High-yield exam or review question",
      "answer": "Concise, accurate model answer"
    }
  ]
}"""


def _build_demo_notes(
    source_text: str, subject: str, title_hint: str
) -> Dict[str, Any]:
    """Generate structured Safe Demo Mode notes extracted from the provided text."""
    clean = re.sub(r"\s+", " ", source_text).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if len(s.strip()) > 20]
    summary = " ".join(sentences[:3]) if sentences else clean[:320]
    if not summary:
        summary = f"Organized study summary for {subject}."

    key_points = sentences[:6] if len(sentences) >= 2 else [
        f"Core concepts covered in {title_hint or subject}.",
        "Review definitions and work through sample problems.",
        "Configure GEMINI_API_KEY in .env to generate deep AI-synthesized notes.",
    ]

    return {
        "title": title_hint.strip() or f"{subject} Study Notes",
        "summary": summary[:600],
        "key_points": [kp[:220] for kp in key_points],
        "definitions": [
            {
                "term": f"{subject} Core Concept",
                "definition": "Key foundational idea extracted from the uploaded/pasted study material.",
            }
        ],
        "important_questions": [
            {
                "question": f"What are the primary takeaways from {title_hint or subject}?",
                "answer": summary[:300],
            },
            {
                "question": "How do the main concepts in this material apply to exam problems?",
                "answer": "Connect each core definition to boundary cases and worked examples.",
            },
        ],
    }


def _normalize_notes(raw: Dict[str, Any], subject: str, title_hint: str) -> Dict[str, Any]:
    key_points = raw.get("key_points")
    if not isinstance(key_points, list) or not key_points:
        key_points = ["Review the core concepts summarized above."]

    definitions: List[Dict[str, str]] = []
    if isinstance(raw.get("definitions"), list):
        for d in raw["definitions"][:15]:
            if isinstance(d, dict) and (d.get("term") or d.get("definition")):
                definitions.append(
                    {
                        "term": str(d.get("term") or "Key Term").strip(),
                        "definition": str(d.get("definition") or "").strip(),
                    }
                )

    questions: List[Dict[str, str]] = []
    if isinstance(raw.get("important_questions"), list):
        for q in raw["important_questions"][:10]:
            if isinstance(q, dict) and q.get("question"):
                questions.append(
                    {
                        "question": str(q.get("question") or "").strip(),
                        "answer": str(q.get("answer") or "").strip(),
                    }
                )

    return {
        "title": str(raw.get("title") or title_hint or f"{subject} Study Notes").strip()[:120],
        "summary": str(raw.get("summary") or "").strip(),
        "key_points": [str(kp).strip() for kp in key_points if str(kp).strip()],
        "definitions": definitions,
        "important_questions": questions,
    }


def generate_smart_notes(
    source_text: str,
    subject: str = "General",
    title_hint: str = "",
    focus_style: str = "Comprehensive",
) -> Dict[str, Any]:
    """Generate structured study notes from raw text or PDF content."""
    excerpt = source_text.strip()[:16000]
    user_prompt = (
        f"Subject: {subject}\n"
        f"Title Hint: {title_hint or 'Auto-generate a clear title'}\n"
        f"Note Style: {focus_style}\n\n"
        f"Study Material:\n{excerpt}\n\n"
        "Convert this material into structured study notes with summary, key_points, "
        "definitions, and important_questions."
    )

    llm_data, is_demo, notice = call_llm_json(SYSTEM_PROMPT, user_prompt, temperature=0.3)
    if llm_data and not is_demo:
        return {
            "notes": _normalize_notes(llm_data, subject, title_hint),
            "is_demo": False,
            "notice": None,
        }

    demo_notes = _build_demo_notes(excerpt, subject, title_hint)
    return {
        "notes": _normalize_notes(demo_notes, subject, title_hint),
        "is_demo": True,
        "notice": notice,
    }


def notes_to_markdown(title: str, subject: str, notes: Dict[str, Any]) -> str:
    """Format structured notes as clean downloadable Markdown."""
    lines = [
        f"# {title}",
        f"**Subject:** {subject}",
        "",
        "## Summary",
        notes.get("summary", ""),
        "",
        "## Key Points",
    ]
    for kp in notes.get("key_points", []):
        lines.append(f"- {kp}")

    defs = notes.get("definitions", [])
    if defs:
        lines.extend(["", "## Important Definitions & Formulas"])
        for d in defs:
            lines.append(f"- **{d.get('term', '')}:** {d.get('definition', '')}")

    qs = notes.get("important_questions", [])
    if qs:
        lines.extend(["", "## Important Exam Questions"])
        for idx, q in enumerate(qs, start=1):
            lines.append(f"### Q{idx}. {q.get('question', '')}")
            lines.append(f"**Answer:** {q.get('answer', '')}")
            lines.append("")

    return "\n".join(lines).strip() + "\n"
