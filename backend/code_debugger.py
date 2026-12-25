"""
AI Code Debugger module for EduMate AI.
Analyzes student code in Python, Java, C, C++, JavaScript, and other languages:
identifies syntax & logical errors, explains root causes, provides corrected code,
highlights important changes, explains corrected code line by line, and suggests best practices.
"""

from typing import Any, Dict, List
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI, an expert software engineer and programming instructor.
Analyze the student's code carefully for BOTH syntax errors and subtle logical/runtime bugs.
Return ONLY a valid JSON object matching this exact schema:
{
  "title": "Short 4-7 word title summarizing the bug/code",
  "language": "Detected or specified programming language",
  "has_errors": true,
  "error_types": ["Syntax", "Logical"],
  "root_cause_summary": "Clear explanation of why the error(s) occurred and how they affect execution",
  "issues": [
    {
      "line": 3,
      "type": "Syntax or Logical or Runtime",
      "severity": "High",
      "message": "Short description of the issue",
      "why": "Detailed explanation of why this causes a bug"
    }
  ],
  "corrected_code": "Full corrected source code with clean formatting and proper newlines",
  "changes": [
    {
      "line_ref": "Line 3",
      "before": "original buggy snippet",
      "after": "fixed snippet",
      "reason": "Why this change fixes the bug"
    }
  ],
  "line_by_line": [
    {
      "line_number": 1,
      "code": "exact line from corrected_code",
      "explanation": "Clear student-friendly explanation of what this line does"
    }
  ],
  "best_practices": [
    "Actionable coding practice or complexity improvement"
  ],
  "complexity": {
    "time": "e.g. O(n)",
    "space": "e.g. O(1)"
  }
}
Ensure `line_by_line` covers every meaningful line of `corrected_code`."""


def _build_demo_debug_analysis(
    code: str, language: str, error_message: str
) -> Dict[str, Any]:
    """Provide structured Safe Demo Mode debugging when no LLM API key is configured."""
    lines = code.splitlines() or [code]
    lang = language.strip() or "Python"
    numbered_lines = [
        {
            "line_number": idx + 1,
            "code": line,
            "explanation": (
                "Blank separator line."
                if not line.strip()
                else f"Executes step {idx + 1} in {lang}: `{line.strip()[:80]}`."
            ),
        }
        for idx, line in enumerate(lines[:25])
    ]

    issues = []
    if error_message.strip():
        issues.append(
            {
                "line": 1,
                "type": "Runtime/Syntax",
                "severity": "High",
                "message": error_message.strip()[:120],
                "why": "Reported compiler/runtime message indicates an invalid expression, missing delimiter, or out-of-bounds access.",
            }
        )
    else:
        issues.append(
            {
                "line": 1,
                "type": "Logical",
                "severity": "Medium",
                "message": "Safe Demo Mode inspection (configure GEMINI_API_KEY for full AST/semantic AI debugging)",
                "why": "Check loop boundary conditions, variable initialization, and return statements.",
            }
        )

    return {
        "title": f"{lang} Code Review & Debug (Safe Demo Mode)",
        "language": lang,
        "has_errors": bool(error_message.strip()),
        "error_types": ["Reported Error"] if error_message.strip() else ["Review"],
        "root_cause_summary": (
            f"Safe Demo Mode inspected your {lang} snippet ({len(lines)} lines). "
            "Add GEMINI_API_KEY in .env to enable deep AI syntax + logic bug detection and line-by-line fixes."
        ),
        "issues": issues,
        "corrected_code": code,
        "changes": [
            {
                "line_ref": "Lines 1-" + str(len(lines)),
                "before": lines[0] if lines else "",
                "after": lines[0] if lines else "",
                "reason": "Safe Demo Mode preserves your code; live Gemini AI will rewrite buggy lines automatically.",
            }
        ],
        "line_by_line": numbered_lines,
        "best_practices": [
            "Validate edge cases (empty inputs, zero, negative numbers, null/None references).",
            "Use descriptive variable names and keep functions small and testable.",
            "Write a quick unit test covering normal and boundary inputs.",
        ],
        "complexity": {"time": "Depends on input size", "space": "Depends on auxiliary structures"},
    }


def _normalize_analysis(raw: Dict[str, Any], fallback_code: str, language: str) -> Dict[str, Any]:
    """Validate and normalize LLM code debugging payload."""
    corrected_code = str(raw.get("corrected_code") or fallback_code)
    issues = raw.get("issues") if isinstance(raw.get("issues"), list) else []
    changes = raw.get("changes") if isinstance(raw.get("changes"), list) else []
    line_by_line = raw.get("line_by_line") if isinstance(raw.get("line_by_line"), list) else []
    best_practices = raw.get("best_practices") if isinstance(raw.get("best_practices"), list) else []
    error_types = raw.get("error_types") if isinstance(raw.get("error_types"), list) else []
    complexity = raw.get("complexity") if isinstance(raw.get("complexity"), dict) else {}

    norm_issues = []
    for item in issues:
        if isinstance(item, dict):
            norm_issues.append(
                {
                    "line": item.get("line", "-"),
                    "type": str(item.get("type") or "Logic"),
                    "severity": str(item.get("severity") or "Medium"),
                    "message": str(item.get("message") or ""),
                    "why": str(item.get("why") or ""),
                }
            )

    norm_changes = []
    for ch in changes:
        if isinstance(ch, dict):
            norm_changes.append(
                {
                    "line_ref": str(ch.get("line_ref") or "Change"),
                    "before": str(ch.get("before") or ""),
                    "after": str(ch.get("after") or ""),
                    "reason": str(ch.get("reason") or ""),
                }
            )

    norm_lines = []
    for idx, ln in enumerate(line_by_line, start=1):
        if isinstance(ln, dict):
            norm_lines.append(
                {
                    "line_number": ln.get("line_number", idx),
                    "code": str(ln.get("code") or ""),
                    "explanation": str(ln.get("explanation") or ""),
                }
            )

    if not norm_lines:
        norm_lines = [
            {
                "line_number": i + 1,
                "code": line,
                "explanation": "Blank line." if not line.strip() else "Part of the corrected implementation.",
            }
            for i, line in enumerate(corrected_code.splitlines())
        ]

    return {
        "title": str(raw.get("title") or f"{language} Code Debug Session")[:100],
        "language": str(raw.get("language") or language),
        "has_errors": bool(raw.get("has_errors", len(norm_issues) > 0)),
        "error_types": [str(et) for et in error_types] or (["Code Issue"] if norm_issues else ["Clean"]),
        "root_cause_summary": str(raw.get("root_cause_summary") or "Analysis complete."),
        "issues": norm_issues,
        "corrected_code": corrected_code,
        "changes": norm_changes,
        "line_by_line": norm_lines,
        "best_practices": [str(p) for p in best_practices] or ["Test edge cases and check boundary conditions."],
        "complexity": {
            "time": str(complexity.get("time") or "N/A"),
            "space": str(complexity.get("space") or "N/A"),
        },
    }


def debug_code(
    code: str,
    language: str = "Auto-Detect",
    error_message: str = "",
    expected_behavior: str = "",
) -> Dict[str, Any]:
    """Analyze and debug student source code via LLM or Safe Demo Mode."""
    numbered_src = "\n".join(f"{i + 1}: {line}" for i, line in enumerate(code.splitlines()))
    user_prompt = (
        f"Programming Language: {language}\n"
        f"Compiler / Runtime Error (if any): {error_message or 'None provided (check both syntax and logic carefully)'}\n"
        f"Expected Behavior (if any): {expected_behavior or 'Standard expected behavior for this algorithm/program'}\n\n"
        f"Source Code (with line numbers):\n```\n{numbered_src}\n```\n\n"
        "Identify all syntax and logical errors, explain why they happen, provide the full corrected code, "
        "highlight every important change (before -> after), explain the corrected code line by line, "
        "and suggest better coding practices."
    )

    llm_data, is_demo, notice = call_llm_json(SYSTEM_PROMPT, user_prompt, temperature=0.2)
    if llm_data and not is_demo:
        return {
            "analysis": _normalize_analysis(llm_data, code, language),
            "is_demo": False,
            "notice": None,
        }

    demo_analysis = _build_demo_debug_analysis(code, language, error_message)
    return {
        "analysis": _normalize_analysis(demo_analysis, code, language),
        "is_demo": True,
        "notice": notice,
    }
