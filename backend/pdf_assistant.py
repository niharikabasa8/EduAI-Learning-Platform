"""
PDF Study Assistant module for EduMate AI.
Extracts page-indexed text from uploaded PDF documents using pypdf,
summarizes chapters with page references, answers document-grounded questions,
and provides page-tagged context for quiz and note generation.
"""

import re
from typing import Any, Dict, List
from pypdf import PdfReader
from backend.ai_assistant import call_llm_json


SUMMARY_SYSTEM_PROMPT = """You are EduMate AI, an academic document analyst.
Summarize the provided PDF pages into a clean, chapter/section-aware study overview with explicit page references.
Return ONLY a valid JSON object matching this exact schema:
{
  "overview": "2-4 sentence summary of the document's main topic and purpose",
  "chapters": [
    {
      "title": "Section or chapter heading",
      "pages": "e.g. Pages 1-3",
      "summary": "Concise summary of this section's key concepts"
    }
  ],
  "key_topics": ["Topic 1", "Topic 2", "Topic 3"]
}"""


QA_SYSTEM_PROMPT = """You are EduMate AI, a precise PDF Study Assistant.
Answer the student's question strictly using the provided PDF page excerpts.
Always cite exact page numbers (e.g. Page 2, Pages 4-5) in your explanation and in `page_references`.
If the document does not contain enough information to answer, clearly state that instead of fabricating.
Return ONLY a valid JSON object matching this exact schema:
{
  "answer": "Clear, thorough answer grounded in the PDF content with inline page citations like (Page 3)",
  "page_references": [1, 2],
  "cited_excerpts": [
    {
      "page": 1,
      "quote": "Short relevant snippet or paraphrase from that page"
    }
  ],
  "follow_up_question": "Suggested follow-up question to explore deeper in this PDF"
}"""


def extract_pdf_pages(file_path: str) -> List[Dict[str, Any]]:
    """Extract clean text per page from a PDF file."""
    reader = PdfReader(file_path)
    pages: List[Dict[str, Any]] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except Exception:
            raw_text = ""
        cleaned = re.sub(r"[ \t]+", " ", raw_text)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        pages.append({"page_number": idx, "text_content": cleaned})
    return pages


def build_pdf_context_text(
    pages: List[Dict[str, Any]], max_chars: int = 14000
) -> str:
    """Concatenate PDF pages with explicit [Page N] markers up to max_chars."""
    chunks: List[str] = []
    used = 0
    for p in pages:
        txt = (p.get("text_content") or "").strip()
        if not txt:
            continue
        block = f"[Page {p['page_number']}]\n{txt}\n\n"
        if used + len(block) > max_chars:
            remaining = max_chars - used
            if remaining > 120:
                chunks.append(block[:remaining] + "...")
            break
        chunks.append(block)
        used += len(block)
    return "".join(chunks).strip()


def select_relevant_pages(
    pages: List[Dict[str, Any]], question: str, max_chars: int = 14000
) -> List[Dict[str, Any]]:
    """Rank PDF pages by keyword overlap with the question while preserving order."""
    non_empty = [p for p in pages if (p.get("text_content") or "").strip()]
    if not non_empty:
        return []

    total_len = sum(len(p["text_content"]) for p in non_empty)
    if total_len <= max_chars:
        return non_empty

    q_words = {
        w for w in re.findall(r"[a-z0-9]{3,}", question.lower())
        if w not in {"what", "when", "where", "which", "about", "explain", "from", "this", "that", "with"}
    }

    scored = []
    for p in non_empty:
        txt_lower = p["text_content"].lower()
        hits = sum(txt_lower.count(w) for w in q_words) if q_words else 1
        scored.append((hits, p))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["page_number"]))
    chosen: List[Dict[str, Any]] = []
    used = 0
    for _, p in scored:
        length = len(p["text_content"]) + 20
        if used + length > max_chars and chosen:
            continue
        chosen.append(p)
        used += length
        if used >= max_chars:
            break

    chosen.sort(key=lambda p: p["page_number"])
    return chosen


def summarize_pdf(pages: List[Dict[str, Any]], filename: str) -> Dict[str, Any]:
    """Generate a chapter/section summary with page references for an uploaded PDF."""
    context = build_pdf_context_text(pages, max_chars=15000)
    if not context:
        return {
            "summary": {
                "overview": f"'{filename}' contains no extractable text (it may be a scanned image PDF).",
                "chapters": [],
                "key_topics": [],
            },
            "is_demo": True,
            "notice": "No readable text found in PDF.",
        }

    user_prompt = (
        f"Document Filename: {filename}\n"
        f"Total Pages: {len(pages)}\n\n"
        f"Extracted Pages:\n{context}\n\n"
        "Summarize the document's structure, chapters/sections with page ranges, and key topics."
    )
    llm_data, is_demo, notice = call_llm_json(SUMMARY_SYSTEM_PROMPT, user_prompt, temperature=0.25)
    if llm_data and not is_demo:
        chapters = []
        if isinstance(llm_data.get("chapters"), list):
            for ch in llm_data["chapters"][:12]:
                if isinstance(ch, dict):
                    chapters.append(
                        {
                            "title": str(ch.get("title") or "Section"),
                            "pages": str(ch.get("pages") or "Pages 1+"),
                            "summary": str(ch.get("summary") or ""),
                        }
                    )
        return {
            "summary": {
                "overview": str(llm_data.get("overview") or f"Summary of {filename}"),
                "chapters": chapters,
                "key_topics": [str(t) for t in (llm_data.get("key_topics") or [])[:10]],
            },
            "is_demo": False,
            "notice": None,
        }

    # Safe Demo fallback
    chapters = []
    for p in pages[:5]:
        txt = (p.get("text_content") or "").strip()
        if txt:
            chapters.append(
                {
                    "title": f"Page {p['page_number']} Highlights",
                    "pages": f"Page {p['page_number']}",
                    "summary": txt[:260] + ("..." if len(txt) > 260 else ""),
                }
            )
    return {
        "summary": {
            "overview": f"Extracted {len(pages)} page(s) from '{filename}'. Configure GEMINI_API_KEY in .env for full AI chapter synthesis.",
            "chapters": chapters,
            "key_topics": [filename.rsplit(".", 1)[0]],
        },
        "is_demo": True,
        "notice": notice,
    }


def answer_pdf_question(
    pages: List[Dict[str, Any]], question: str, filename: str
) -> Dict[str, Any]:
    """Answer a student question grounded in the PDF with page references."""
    relevant = select_relevant_pages(pages, question, max_chars=14000)
    context = build_pdf_context_text(relevant, max_chars=14000)
    if not context:
        return {
            "answer": {
                "answer": "This PDF does not contain extractable text to answer questions from.",
                "page_references": [],
                "cited_excerpts": [],
                "follow_up_question": "",
            },
            "is_demo": True,
            "notice": "No extractable text in PDF.",
        }

    user_prompt = (
        f"Document: {filename}\n"
        f"Student Question: {question}\n\n"
        f"Relevant PDF Pages:\n{context}\n\n"
        "Answer accurately with page references."
    )
    llm_data, is_demo, notice = call_llm_json(QA_SYSTEM_PROMPT, user_prompt, temperature=0.25)
    if llm_data and not is_demo:
        refs: List[int] = []
        for r in llm_data.get("page_references") or []:
            try:
                refs.append(int(r))
            except (TypeError, ValueError):
                continue
        excerpts = []
        for ex in llm_data.get("cited_excerpts") or []:
            if isinstance(ex, dict) and ex.get("quote"):
                try:
                    pg = int(ex.get("page", 1))
                except (TypeError, ValueError):
                    pg = 1
                excerpts.append({"page": pg, "quote": str(ex["quote"])[:280]})
        return {
            "answer": {
                "answer": str(llm_data.get("answer") or ""),
                "page_references": sorted(set(refs)),
                "cited_excerpts": excerpts[:4],
                "follow_up_question": str(llm_data.get("follow_up_question") or ""),
            },
            "is_demo": False,
            "notice": None,
        }

    # Safe Demo fallback with real page matches
    top_page = relevant[0] if relevant else {"page_number": 1, "text_content": ""}
    snippet = (top_page.get("text_content") or "")[:320]
    return {
        "answer": {
            "answer": (
                f"[Safe Demo Mode] Most relevant match found on Page {top_page['page_number']} of '{filename}': "
                f"{snippet}"
            ),
            "page_references": [top_page["page_number"]],
            "cited_excerpts": [
                {"page": top_page["page_number"], "quote": snippet[:220]}
            ],
            "follow_up_question": "Would you like to generate a practice quiz or smart notes from this PDF?",
        },
        "is_demo": True,
        "notice": notice,
    }
