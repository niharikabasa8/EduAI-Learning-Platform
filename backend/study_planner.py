"""
AI Study Planner module for EduMate AI.
Generates personalized daily and weekly schedules based on subjects, topics,
available study hours, and goals, using the configured LLM or Safe Demo Mode.
"""

from typing import Any, Dict, List
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI, an academic productivity coach for college students.
Design a realistic, balanced, actionable daily & weekly study schedule.
Return ONLY a valid JSON object matching this exact schema:
{
  "title": "Concise plan title",
  "summary": "2-sentence overview of the study strategy",
  "tasks": [
    {
      "day_number": 1,
      "day_label": "Day 1 - Mon",
      "subject": "Subject name",
      "topic": "Specific subtopic",
      "task_title": "Concrete actionable study task (e.g. Derive 3 equations + solve 5 problems)",
      "duration_minutes": 60,
      "priority": "High"
    }
  ]
}
Priority must be one of: "High", "Medium", "Low".
Keep daily total duration_minutes aligned with the student's available hours per day."""


DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _build_demo_plan(
    subjects: List[Dict[str, str]],
    hours_per_day: float,
    plan_days: int,
    preferred_time: str,
    goal_note: str,
) -> Dict[str, Any]:
    """Generate a structured, balanced Safe Demo Mode study schedule."""
    clean_subjects = [
        {
            "subject": (s.get("subject") or "General Study").strip(),
            "topic": (s.get("topic") or "Core Concepts & Practice").strip(),
        }
        for s in subjects
        if (s.get("subject") or "").strip()
    ]
    if not clean_subjects:
        clean_subjects = [{"subject": "Core Coursework", "topic": "Concept Review & Practice"}]

    daily_minutes = max(30, int(round(hours_per_day * 60)))
    tasks: List[Dict[str, Any]] = []

    session_templates = [
        ("Concept Deep-Dive & Notes", "High"),
        ("Active Problem Solving", "High"),
        ("Spaced Recall & Flashcards", "Medium"),
        ("Practice Quiz & Error Log", "Medium"),
        ("Summary Sheet & Synthesis", "Low"),
    ]

    for day in range(1, plan_days + 1):
        day_label = f"Day {day} - {DAY_NAMES[(day - 1) % 7]}"
        # Split daily time into 2 or 3 focused Pomodoro-friendly blocks
        blocks = 2 if daily_minutes <= 120 else 3
        block_mins = max(25, round((daily_minutes / blocks) / 5) * 5)

        for b in range(blocks):
            subj_item = clean_subjects[(day + b - 1) % len(clean_subjects)]
            if day == plan_days and b == blocks - 1:
                task_title = f"Timed Mock Quiz & Weak-Area Review ({subj_item['topic']})"
                priority = "High"
            else:
                tmpl, priority = session_templates[(day + b) % len(session_templates)]
                task_title = f"{tmpl}: {subj_item['topic']} ({preferred_time} block)"

            tasks.append(
                {
                    "day_number": day,
                    "day_label": day_label,
                    "subject": subj_item["subject"],
                    "topic": subj_item["topic"],
                    "task_title": task_title,
                    "duration_minutes": block_mins,
                    "priority": priority,
                }
            )

    subject_names = ", ".join(dict.fromkeys(s["subject"] for s in clean_subjects))
    goal_suffix = f" tailored for '{goal_note.strip()}'" if goal_note.strip() else ""
    return {
        "title": f"{plan_days}-Day Smart Plan: {subject_names[:45]}",
        "summary": (
            f"Balanced {plan_days}-day schedule ({hours_per_day:g} hrs/day, {preferred_time} focus){goal_suffix}. "
            "Alternates deep concept blocks with active recall and end-of-cycle self-testing."
        ),
        "tasks": tasks,
    }


def _normalize_plan(raw: Dict[str, Any], plan_days: int) -> Dict[str, Any]:
    """Validate and sanitize LLM-generated study plan output."""
    raw_tasks = raw.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        return {}

    cleaned_tasks: List[Dict[str, Any]] = []
    for item in raw_tasks:
        if not isinstance(item, dict):
            continue
        try:
            day_num = max(1, min(plan_days, int(item.get("day_number", 1))))
        except (TypeError, ValueError):
            day_num = 1

        day_label = str(
            item.get("day_label") or f"Day {day_num} - {DAY_NAMES[(day_num - 1) % 7]}"
        ).strip()
        subject = str(item.get("subject") or "General").strip()
        topic = str(item.get("topic") or "Core Concepts").strip()
        task_title = str(item.get("task_title") or f"Study {topic}").strip()
        try:
            mins = max(15, min(240, int(item.get("duration_minutes", 45))))
        except (TypeError, ValueError):
            mins = 45

        prio = str(item.get("priority") or "Medium").strip().title()
        if prio not in ("High", "Medium", "Low"):
            prio = "Medium"

        cleaned_tasks.append(
            {
                "day_number": day_num,
                "day_label": day_label,
                "subject": subject,
                "topic": topic,
                "task_title": task_title,
                "duration_minutes": mins,
                "priority": prio,
            }
        )

    if not cleaned_tasks:
        return {}

    return {
        "title": str(raw.get("title") or f"{plan_days}-Day AI Study Plan").strip(),
        "summary": str(raw.get("summary") or "Personalized study schedule generated by EduMate AI.").strip(),
        "tasks": cleaned_tasks,
    }


def generate_study_plan(
    subjects: List[Dict[str, str]],
    hours_per_day: float = 2.5,
    plan_days: int = 7,
    preferred_time: str = "Evening",
    goal_note: str = "",
) -> Dict[str, Any]:
    """
    Generate a personalized study schedule via configured LLM or Safe Demo Mode.
    Returns: {plan: {title, summary, tasks}, is_demo: bool, notice: str | None}
    """
    hours_per_day = max(0.5, min(12.0, float(hours_per_day)))
    plan_days = max(1, min(14, int(plan_days)))

    subject_lines = "\n".join(
        f"- {s.get('subject', 'General')}: {s.get('topic', 'Core Topics')}"
        for s in subjects
    )
    user_prompt = (
        f"Subjects and Topics:\n{subject_lines}\n\n"
        f"Available Study Time: {hours_per_day} hours per day\n"
        f"Plan Duration: {plan_days} days\n"
        f"Preferred Study Window: {preferred_time}\n"
        f"Student Goal / Exam Note: {goal_note or 'Build consistent mastery'}\n\n"
        f"Generate 2 to 3 focused study tasks per day across all {plan_days} days."
    )

    llm_data, is_demo, notice = call_llm_json(SYSTEM_PROMPT, user_prompt, temperature=0.4)
    if llm_data and not is_demo:
        normalized = _normalize_plan(llm_data, plan_days)
        if normalized:
            return {"plan": normalized, "is_demo": False, "notice": None}
        notice = "AI returned an incomplete schedule format. Showing Safe Demo Mode schedule."

    demo_plan = _build_demo_plan(subjects, hours_per_day, plan_days, preferred_time, goal_note)
    return {"plan": demo_plan, "is_demo": True, "notice": notice}
