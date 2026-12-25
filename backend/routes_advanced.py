"""
Modular Flask Blueprint for EduMate AI's advanced learning features:
- AI Code Debugger
- AI Personal Tutor (adaptive)
- Multi-turn AI Conversations & Chat History
- Smart Notes Generator (with downloadable Markdown)
- PDF Study Assistant (upload, page extraction, summarization, Q&A with page refs)
"""

import json
import os
import uuid
from functools import wraps
from typing import Any, Dict, List

from flask import (
    Blueprint,
    Response,
    jsonify,
    redirect,
    request,
    send_from_directory,
    session,
)
from werkzeug.utils import secure_filename

from backend.ai_assistant import AIProviderError, get_ai_config
from backend.code_debugger import debug_code
from backend.doubt_solver import solve_doubt
from backend.notes_generator import generate_smart_notes, notes_to_markdown
from backend.pdf_assistant import (
    answer_pdf_question,
    build_pdf_context_text,
    extract_pdf_pages,
    summarize_pdf,
)
from backend.personal_tutor import tutor_respond
from database.database import BASE_DIR, get_db_connection, utc_now_iso

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
UPLOAD_ROOT = os.path.join(BASE_DIR, "uploads", "pdfs")
MAX_PDF_BYTES = 15 * 1024 * 1024  # 15 MB

advanced_bp = Blueprint("advanced", __name__)


def login_required_api(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Authentication required. Please sign in."}), 401
        return fn(*args, **kwargs)
    return wrapper


def login_required_page(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect("/login")
        return fn(*args, **kwargs)
    return wrapper


def _get_student_performance_profile(conn, user_id: int) -> Dict[str, Any]:
    """Assemble real quiz performance & profile preferences for adaptive tutoring."""
    user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    results = conn.execute(
        "SELECT subject, topic, percentage FROM quiz_results WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()

    total = len(results)
    avg_score = round(sum(float(r["percentage"]) for r in results) / total, 1) if total else 0.0

    topic_map: Dict[str, Dict[str, Any]] = {}
    for r in results:
        key = f"{r['subject']}::{r['topic']}"
        entry = topic_map.setdefault(key, {"subject": r["subject"], "topic": r["topic"], "scores": []})
        entry["scores"].append(float(r["percentage"]))

    weak_topics = []
    strong_topics = []
    for entry in topic_map.values():
        avg = round(sum(entry["scores"]) / len(entry["scores"]), 1)
        item = {"subject": entry["subject"], "topic": entry["topic"], "percentage": avg}
        if avg < 75.0:
            weak_topics.append(item)
        else:
            strong_topics.append(item)

    weak_topics.sort(key=lambda x: x["percentage"])
    strong_topics.sort(key=lambda x: x["percentage"], reverse=True)

    prefs = []
    if user_row and user_row["preferred_subjects_json"]:
        try:
            prefs = json.loads(user_row["preferred_subjects_json"])
        except json.JSONDecodeError:
            prefs = []

    return {
        "average_score": avg_score,
        "total_quizzes": total,
        "weak_topics": weak_topics,
        "strong_topics": strong_topics,
        "preferred_subjects": prefs if isinstance(prefs, list) else [],
        "learning_goals": (user_row["learning_goals"] or "") if user_row else "",
        "learning_level": (user_row["learning_level"] or "Intermediate") if user_row else "Intermediate",
    }


def _load_llm_thread_messages(conn, conversation_id: int, limit: int = 12) -> List[Dict[str, str]]:
    """Load recent messages from a conversation formatted for multi-turn LLM calls."""
    rows = conn.execute(
        """
        SELECT role, content_text, structured_json
        FROM chat_messages
        WHERE conversation_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (conversation_id, limit),
    ).fetchall()

    formatted: List[Dict[str, str]] = []
    for r in reversed(rows):
        content = r["content_text"]
        if r["role"] == "assistant" and r["structured_json"]:
            try:
                parsed = json.loads(r["structured_json"])
                parts: List[str] = []
                summary = (parsed.get("summary") or parsed.get("concept_overview") or "").strip()
                expl = (parsed.get("explanation") or "").strip()
                if summary:
                    parts.append(summary)
                if expl and expl != summary:
                    parts.append(expl)
                steps = parsed.get("steps")
                if isinstance(steps, list) and steps:
                    parts.append("Steps:\n" + "\n".join(f"- {s}" for s in steps[:8]))
                worked = (parsed.get("worked_example") or "").strip()
                if worked:
                    parts.append(f"Example:\n{worked}")
                takeaways = parsed.get("key_takeaways")
                if isinstance(takeaways, list) and takeaways:
                    parts.append("Key Takeaways:\n" + "\n".join(f"- {t}" for t in takeaways[:5]))
                if parts:
                    content = "\n\n".join(parts)
            except json.JSONDecodeError:
                pass
        formatted.append({"role": r["role"], "content": str(content)[:3000]})
    return formatted


# ---------------------------------------------------------------------------
# New Frontend Pages
# ---------------------------------------------------------------------------

@advanced_bp.route("/code-debugger")
@advanced_bp.route("/code-debugger.html")
@login_required_page
def serve_code_debugger():
    return send_from_directory(FRONTEND_DIR, "code-debugger.html")


@advanced_bp.route("/personal-tutor")
@advanced_bp.route("/personal-tutor.html")
@login_required_page
def serve_personal_tutor():
    return send_from_directory(FRONTEND_DIR, "personal-tutor.html")


@advanced_bp.route("/notes-generator")
@advanced_bp.route("/notes-generator.html")
@login_required_page
def serve_notes_generator():
    return send_from_directory(FRONTEND_DIR, "notes-generator.html")


@advanced_bp.route("/pdf-assistant")
@advanced_bp.route("/pdf-assistant.html")
@login_required_page
def serve_pdf_assistant():
    return send_from_directory(FRONTEND_DIR, "pdf-assistant.html")


@advanced_bp.route("/chat-history")
@advanced_bp.route("/chat-history.html")
@login_required_page
def serve_chat_history():
    return send_from_directory(FRONTEND_DIR, "chat-history.html")


# ---------------------------------------------------------------------------
# Multi-turn Conversations & AI Chat History API
# ---------------------------------------------------------------------------

@advanced_bp.route("/api/conversations", methods=["GET"])
@login_required_api
def api_list_conversations():
    mode = (request.args.get("mode") or "all").strip().lower()
    query = (request.args.get("q") or "").strip().lower()
    user_id = session["user_id"]

    conn = get_db_connection()
    try:
        sql = """
            SELECT c.id, c.mode, c.title, c.subject, c.level, c.created_at, c.updated_at,
                   COUNT(m.id) AS message_count
            FROM chat_conversations c
            LEFT JOIN chat_messages m ON m.conversation_id = c.id
            WHERE c.user_id = ?
        """
        params: List[Any] = [user_id]
        if mode in ("doubt", "tutor"):
            sql += " AND c.mode = ?"
            params.append(mode)
        sql += " GROUP BY c.id ORDER BY c.updated_at DESC, c.id DESC"

        rows = conn.execute(sql, params).fetchall()
        conversations = []
        for r in rows:
            last_msg = conn.execute(
                "SELECT role, content_text FROM chat_messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 1",
                (r["id"],),
            ).fetchone()
            preview = last_msg["content_text"][:140] if last_msg else ""

            if query:
                haystack = f"{r['title']} {r['subject']} {r['level']} {preview}".lower()
                if query not in haystack:
                    # Also search all messages inside the conversation
                    match_row = conn.execute(
                        """
                        SELECT 1 FROM chat_messages
                        WHERE conversation_id = ? AND (LOWER(content_text) LIKE ? OR LOWER(structured_json) LIKE ?)
                        LIMIT 1
                        """,
                        (r["id"], f"%{query}%", f"%{query}%"),
                    ).fetchone()
                    if not match_row:
                        continue

            conversations.append(
                {
                    "id": r["id"],
                    "mode": r["mode"],
                    "title": r["title"],
                    "subject": r["subject"],
                    "level": r["level"],
                    "message_count": r["message_count"],
                    "preview": preview,
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )

        return jsonify({"conversations": conversations, "ai_status": get_ai_config()})
    finally:
        conn.close()


@advanced_bp.route("/api/conversations", methods=["POST"])
@login_required_api
def api_create_conversation():
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode") or "doubt").strip().lower()
    if mode not in ("doubt", "tutor"):
        mode = "doubt"
    subject = str(data.get("subject") or "General").strip() or "General"
    level = str(data.get("level") or ("Intermediate" if mode == "tutor" else "Step-by-Step")).strip()
    title = str(data.get("title") or f"New {subject} Session").strip()[:100]

    now_ts = utc_now_iso()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO chat_conversations (user_id, mode, title, subject, level, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session["user_id"], mode, title, subject, level, now_ts, now_ts),
        )
        conn.commit()
        return jsonify(
            {
                "conversation": {
                    "id": cur.lastrowid,
                    "mode": mode,
                    "title": title,
                    "subject": subject,
                    "level": level,
                    "message_count": 0,
                    "created_at": now_ts,
                    "updated_at": now_ts,
                }
            }
        ), 201
    finally:
        conn.close()


@advanced_bp.route("/api/conversations/<int:conv_id>", methods=["GET"])
@login_required_api
def api_get_conversation(conv_id: int):
    conn = get_db_connection()
    try:
        conv = conn.execute(
            "SELECT * FROM chat_conversations WHERE id = ? AND user_id = ?",
            (conv_id, session["user_id"]),
        ).fetchone()
        if not conv:
            return jsonify({"error": "Conversation not found."}), 404

        msg_rows = conn.execute(
            """
            SELECT id, role, content_text, structured_json, is_demo, created_at
            FROM chat_messages
            WHERE conversation_id = ? AND user_id = ?
            ORDER BY id ASC
            """,
            (conv_id, session["user_id"]),
        ).fetchall()

        messages = []
        for m in msg_rows:
            try:
                structured = json.loads(m["structured_json"] or "{}")
            except json.JSONDecodeError:
                structured = {}
            messages.append(
                {
                    "id": m["id"],
                    "role": m["role"],
                    "content": m["content_text"],
                    "structured": structured,
                    "is_demo": bool(m["is_demo"]),
                    "created_at": m["created_at"],
                }
            )

        return jsonify(
            {
                "conversation": {
                    "id": conv["id"],
                    "mode": conv["mode"],
                    "title": conv["title"],
                    "subject": conv["subject"],
                    "level": conv["level"],
                    "created_at": conv["created_at"],
                    "updated_at": conv["updated_at"],
                },
                "messages": messages,
            }
        )
    finally:
        conn.close()


@advanced_bp.route("/api/conversations/<int:conv_id>", methods=["DELETE"])
@login_required_api
def api_delete_conversation(conv_id: int):
    conn = get_db_connection()
    try:
        cur = conn.execute(
            "DELETE FROM chat_conversations WHERE id = ? AND user_id = ?",
            (conv_id, session["user_id"]),
        )
        conn.commit()
        if cur.rowcount == 0:
            return jsonify({"error": "Conversation not found."}), 404
        return jsonify({"message": "Conversation deleted."})
    finally:
        conn.close()


@advanced_bp.route("/api/conversations/<int:conv_id>/messages", methods=["POST"])
@login_required_api
def api_post_conversation_message(conv_id: int):
    """Send a follow-up question inside an existing Doubt Solver or Personal Tutor thread."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or data.get("question") or "").strip()
    if not message:
        return jsonify({"error": "Please enter a question before sending."}), 400
    if len(message) < 2:
        return jsonify({"error": "Please enter a message (at least 2 characters)."}), 400

    conn = get_db_connection()
    try:
        conv = conn.execute(
            "SELECT * FROM chat_conversations WHERE id = ? AND user_id = ?",
            (conv_id, session["user_id"]),
        ).fetchone()
        if not conv:
            return jsonify({"error": "Conversation not found."}), 404

        subject = str(data.get("subject") or conv["subject"] or "General").strip()
        level = str(data.get("level") or data.get("difficulty_level") or conv["level"] or "Step-by-Step").strip()
        prior = _load_llm_thread_messages(conn, conv_id)

        try:
            if conv["mode"] == "tutor":
                profile = _get_student_performance_profile(conn, session["user_id"])
                res = tutor_respond(
                    message=message,
                    subject=subject,
                    learning_level=level,
                    performance_profile=profile,
                    conversation_messages=prior,
                )
                structured = res["reply"]
                assistant_text = structured.get("concept_overview") or "Here is your tailored explanation."
                is_demo = res["is_demo"]
                notice = res["notice"]
            else:
                res = solve_doubt(
                    question=message,
                    subject=subject,
                    difficulty_level=level,
                    conversation_messages=prior,
                )
                structured = res["answer"]
                assistant_text = structured.get("summary") or "Explanation generated."
                is_demo = res["is_demo"]
                notice = res["notice"]
        except AIProviderError as exc:
            return jsonify({"error": exc.message, "provider_error": True}), exc.status_code

        now_ts = utc_now_iso()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'user', ?, '{}', ?, ?)
            """,
            (conv_id, session["user_id"], message, 1 if is_demo else 0, now_ts),
        )
        user_msg_id = cur.lastrowid

        cur.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?, ?)
            """,
            (conv_id, session["user_id"], assistant_text, json.dumps(structured), 1 if is_demo else 0, now_ts),
        )
        ai_msg_id = cur.lastrowid

        # Update title if conversation had no prior messages
        new_title = conv["title"]
        if not prior:
            new_title = message[:61] + ("..." if len(message) > 61 else "")

        conn.execute(
            """
            UPDATE chat_conversations
            SET title = ?, subject = ?, level = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_title, subject, level, now_ts, conv_id),
        )
        conn.commit()

        return jsonify(
            {
                "conversation_id": conv_id,
                "title": new_title,
                "user_message": {
                    "id": user_msg_id,
                    "role": "user",
                    "content": message,
                    "structured": {},
                    "created_at": now_ts,
                },
                "assistant_message": {
                    "id": ai_msg_id,
                    "role": "assistant",
                    "content": assistant_text,
                    "structured": structured,
                    "is_demo": is_demo,
                    "created_at": now_ts,
                },
                "is_demo": is_demo,
                "notice": notice,
            }
        ), 201
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AI Personal Tutor API
# ---------------------------------------------------------------------------

@advanced_bp.route("/api/tutor/context", methods=["GET"])
@login_required_api
def api_tutor_context():
    conn = get_db_connection()
    try:
        profile = _get_student_performance_profile(conn, session["user_id"])
        return jsonify({"profile": profile, "ai_status": get_ai_config()})
    finally:
        conn.close()


@advanced_bp.route("/api/tutor/chat", methods=["POST"])
@login_required_api
def api_tutor_chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or "").strip()
    subject = str(data.get("subject") or "Computer Science").strip() or "Computer Science"
    learning_level = str(data.get("learning_level") or "Intermediate").strip()
    conv_id = data.get("conversation_id")

    if len(message) < 2:
        return jsonify({"error": "Please enter a topic or question for your tutor."}), 400

    conn = get_db_connection()
    try:
        prior: List[Dict[str, str]] = []
        if conv_id:
            conv = conn.execute(
                "SELECT * FROM chat_conversations WHERE id = ? AND user_id = ? AND mode = 'tutor'",
                (conv_id, session["user_id"]),
            ).fetchone()
            if not conv:
                return jsonify({"error": "Tutor session not found."}), 404
            prior = _load_llm_thread_messages(conn, int(conv_id))
        else:
            now_ts = utc_now_iso()
            title = message[:61] + ("..." if len(message) > 61 else "")
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO chat_conversations (user_id, mode, title, subject, level, created_at, updated_at)
                VALUES (?, 'tutor', ?, ?, ?, ?, ?)
                """,
                (session["user_id"], title, subject, learning_level, now_ts, now_ts),
            )
            conv_id = cur.lastrowid
            conn.commit()

        profile = _get_student_performance_profile(conn, session["user_id"])
        res = tutor_respond(
            message=message,
            subject=subject,
            learning_level=learning_level,
            performance_profile=profile,
            conversation_messages=prior,
        )

        now_ts = utc_now_iso()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'user', ?, '{}', ?, ?)
            """,
            (conv_id, session["user_id"], message, 1 if res["is_demo"] else 0, now_ts),
        )
        user_msg_id = cur.lastrowid

        overview = res["reply"].get("concept_overview") or "Tutor explanation ready."
        cur.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?, ?)
            """,
            (conv_id, session["user_id"], overview, json.dumps(res["reply"]), 1 if res["is_demo"] else 0, now_ts),
        )
        ai_msg_id = cur.lastrowid

        conn.execute(
            "UPDATE chat_conversations SET subject = ?, level = ?, updated_at = ? WHERE id = ?",
            (subject, learning_level, now_ts, conv_id),
        )
        conn.commit()

        return jsonify(
            {
                "conversation_id": conv_id,
                "subject": subject,
                "learning_level": learning_level,
                "user_message": {
                    "id": user_msg_id,
                    "role": "user",
                    "content": message,
                    "structured": {},
                    "created_at": now_ts,
                },
                "assistant_message": {
                    "id": ai_msg_id,
                    "role": "assistant",
                    "content": overview,
                    "structured": res["reply"],
                    "is_demo": res["is_demo"],
                    "created_at": now_ts,
                },
                "is_demo": res["is_demo"],
                "notice": res["notice"],
            }
        ), 201
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AI Code Debugger API
# ---------------------------------------------------------------------------

@advanced_bp.route("/api/debugger/analyze", methods=["POST"])
@login_required_api
def api_debugger_analyze():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code") or "")
    language = str(data.get("language") or "Python").strip() or "Python"
    error_message = str(data.get("error_message") or "").strip()
    expected_behavior = str(data.get("expected_behavior") or "").strip()

    if len(code.strip()) < 4:
        return jsonify({"error": "Please paste your code snippet (at least 4 characters)."}), 400
    if len(code) > 25000:
        return jsonify({"error": "Code snippet is too long (max 25,000 characters)."}), 400

    res = debug_code(
        code=code,
        language=language,
        error_message=error_message,
        expected_behavior=expected_behavior,
    )
    analysis = res["analysis"]
    now_ts = utc_now_iso()

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO code_debug_history (
                user_id, language, title, original_code, error_message, analysis_json, is_demo, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                analysis["language"],
                analysis["title"],
                code,
                error_message,
                json.dumps(analysis),
                1 if res["is_demo"] else 0,
                now_ts,
            ),
        )
        conn.commit()
        return jsonify(
            {
                "id": cur.lastrowid,
                "original_code": code,
                "error_message": error_message,
                "analysis": analysis,
                "is_demo": res["is_demo"],
                "notice": res["notice"],
                "created_at": now_ts,
            }
        ), 201
    finally:
        conn.close()


@advanced_bp.route("/api/debugger/history", methods=["GET"])
@login_required_api
def api_debugger_history():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, language, title, original_code, error_message, analysis_json, is_demo, created_at
            FROM code_debug_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 25
            """,
            (session["user_id"],),
        ).fetchall()

        history = []
        for r in rows:
            try:
                analysis = json.loads(r["analysis_json"])
            except json.JSONDecodeError:
                analysis = {}
            history.append(
                {
                    "id": r["id"],
                    "language": r["language"],
                    "title": r["title"],
                    "original_code": r["original_code"],
                    "error_message": r["error_message"],
                    "analysis": analysis,
                    "is_demo": bool(r["is_demo"]),
                    "created_at": r["created_at"],
                }
            )
        return jsonify({"history": history})
    finally:
        conn.close()


@advanced_bp.route("/api/debugger/history/<int:debug_id>", methods=["DELETE"])
@login_required_api
def api_debugger_delete(debug_id: int):
    conn = get_db_connection()
    try:
        cur = conn.execute(
            "DELETE FROM code_debug_history WHERE id = ? AND user_id = ?",
            (debug_id, session["user_id"]),
        )
        conn.commit()
        if cur.rowcount == 0:
            return jsonify({"error": "Debug session not found."}), 404
        return jsonify({"message": "Debug session deleted."})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Smart Notes Generator API
# ---------------------------------------------------------------------------

@advanced_bp.route("/api/notes/generate", methods=["POST"])
@login_required_api
def api_generate_notes():
    data = request.get_json(silent=True) or {}
    subject = str(data.get("subject") or "General").strip() or "General"
    title_hint = str(data.get("title") or "").strip()
    focus_style = str(data.get("focus_style") or "Comprehensive").strip()
    content = str(data.get("content") or "").strip()
    pdf_id = data.get("pdf_id")

    source_type = "text"
    source_pdf_id = None

    conn = get_db_connection()
    try:
        if pdf_id:
            pdf_row = conn.execute(
                "SELECT * FROM pdf_documents WHERE id = ? AND user_id = ?",
                (pdf_id, session["user_id"]),
            ).fetchone()
            if not pdf_row:
                return jsonify({"error": "Selected PDF document was not found."}), 404
            page_rows = conn.execute(
                "SELECT page_number, text_content FROM pdf_pages WHERE pdf_id = ? ORDER BY page_number ASC",
                (pdf_id,),
            ).fetchall()
            pages = [{"page_number": p["page_number"], "text_content": p["text_content"]} for p in page_rows]
            content = build_pdf_context_text(pages, max_chars=16000)
            source_type = "pdf"
            source_pdf_id = int(pdf_id)
            if not title_hint:
                title_hint = f"Notes: {pdf_row['filename'].rsplit('.', 1)[0]}"

        if len(content) < 30:
            return jsonify({"error": "Please provide at least 30 characters of study material (or select a PDF)."}), 400

        res = generate_smart_notes(
            source_text=content,
            subject=subject,
            title_hint=title_hint,
            focus_style=focus_style,
        )
        notes = res["notes"]
        now_ts = utc_now_iso()

        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO study_notes (
                user_id, title, subject, source_type, source_pdf_id, source_excerpt, notes_json, is_demo, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                notes["title"],
                subject,
                source_type,
                source_pdf_id,
                content[:400],
                json.dumps(notes),
                1 if res["is_demo"] else 0,
                now_ts,
            ),
        )
        conn.commit()
        return jsonify(
            {
                "note": {
                    "id": cur.lastrowid,
                    "title": notes["title"],
                    "subject": subject,
                    "source_type": source_type,
                    "source_pdf_id": source_pdf_id,
                    "notes": notes,
                    "is_demo": res["is_demo"],
                    "created_at": now_ts,
                },
                "is_demo": res["is_demo"],
                "notice": res["notice"],
            }
        ), 201
    finally:
        conn.close()


@advanced_bp.route("/api/notes", methods=["GET"])
@login_required_api
def api_list_notes():
    q = (request.args.get("q") or "").strip().lower()
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, title, subject, source_type, source_pdf_id, notes_json, is_demo, created_at
            FROM study_notes
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (session["user_id"],),
        ).fetchall()

        items = []
        for r in rows:
            try:
                notes_obj = json.loads(r["notes_json"])
            except json.JSONDecodeError:
                notes_obj = {}
            if q:
                hay = f"{r['title']} {r['subject']} {notes_obj.get('summary', '')}".lower()
                if q not in hay:
                    continue
            items.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "subject": r["subject"],
                    "source_type": r["source_type"],
                    "source_pdf_id": r["source_pdf_id"],
                    "notes": notes_obj,
                    "is_demo": bool(r["is_demo"]),
                    "created_at": r["created_at"],
                }
            )
        return jsonify({"notes": items})
    finally:
        conn.close()


@advanced_bp.route("/api/notes/<int:note_id>/download", methods=["GET"])
@login_required_api
def api_download_note(note_id: int):
    fmt = (request.args.get("format") or "md").strip().lower()
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT * FROM study_notes WHERE id = ? AND user_id = ?",
            (note_id, session["user_id"]),
        ).fetchone()
        if not row:
            return jsonify({"error": "Note not found."}), 404

        notes_obj = json.loads(row["notes_json"])
        md_text = notes_to_markdown(row["title"], row["subject"], notes_obj)
        safe_name = secure_filename(row["title"]) or f"edumate-notes-{note_id}"
        ext = "txt" if fmt == "txt" else "md"
        return Response(
            md_text,
            mimetype="text/markdown; charset=utf-8" if ext == "md" else "text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.{ext}"'},
        )
    finally:
        conn.close()


@advanced_bp.route("/api/notes/<int:note_id>", methods=["DELETE"])
@login_required_api
def api_delete_note(note_id: int):
    conn = get_db_connection()
    try:
        cur = conn.execute(
            "DELETE FROM study_notes WHERE id = ? AND user_id = ?",
            (note_id, session["user_id"]),
        )
        conn.commit()
        if cur.rowcount == 0:
            return jsonify({"error": "Note not found."}), 404
        return jsonify({"message": "Note deleted."})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# PDF Study Assistant API
# ---------------------------------------------------------------------------

@advanced_bp.route("/api/pdfs/upload", methods=["POST"])
@login_required_api
def api_upload_pdf():
    if "file" not in request.files:
        return jsonify({"error": "Please select a PDF file to upload."}), 400

    file = request.files["file"]
    if not file or not file.filename:
        return jsonify({"error": "No PDF file selected."}), 400

    orig_name = secure_filename(file.filename)
    if not orig_name.lower().endswith(".pdf"):
        return jsonify({"error": "Only .pdf files are supported."}), 400

    # Check size
    file.seek(0, os.SEEK_END)
    size_bytes = file.tell()
    file.seek(0)
    if size_bytes <= 0:
        return jsonify({"error": "Uploaded PDF file is empty."}), 400
    if size_bytes > MAX_PDF_BYTES:
        return jsonify({"error": "PDF file exceeds the 15 MB size limit."}), 400

    user_dir = os.path.join(UPLOAD_ROOT, str(session["user_id"]))
    os.makedirs(user_dir, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}_{orig_name}"
    saved_path = os.path.join(user_dir, stored_name)
    file.save(saved_path)

    try:
        pages = extract_pdf_pages(saved_path)
    except Exception as exc:
        if os.path.exists(saved_path):
            os.remove(saved_path)
        return jsonify({"error": f"Could not parse PDF document: {exc}"}), 400

    if not pages:
        if os.path.exists(saved_path):
            os.remove(saved_path)
        return jsonify({"error": "PDF contains no readable pages."}), 400

    summary_res = summarize_pdf(pages, orig_name)
    now_ts = utc_now_iso()

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO pdf_documents (user_id, filename, stored_filename, file_size, page_count, summary_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                orig_name,
                stored_name,
                size_bytes,
                len(pages),
                json.dumps(summary_res["summary"]),
                now_ts,
            ),
        )
        pdf_id = cur.lastrowid

        for p in pages:
            cur.execute(
                "INSERT INTO pdf_pages (pdf_id, page_number, text_content) VALUES (?, ?, ?)",
                (pdf_id, p["page_number"], p["text_content"]),
            )
        conn.commit()

        return jsonify(
            {
                "pdf": {
                    "id": pdf_id,
                    "filename": orig_name,
                    "file_size": size_bytes,
                    "page_count": len(pages),
                    "summary": summary_res["summary"],
                    "created_at": now_ts,
                },
                "is_demo": summary_res["is_demo"],
                "notice": summary_res["notice"],
            }
        ), 201
    finally:
        conn.close()


@advanced_bp.route("/api/pdfs", methods=["GET"])
@login_required_api
def api_list_pdfs():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, filename, file_size, page_count, summary_json, created_at
            FROM pdf_documents
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (session["user_id"],),
        ).fetchall()

        pdfs = []
        for r in rows:
            try:
                summary = json.loads(r["summary_json"] or "{}")
            except json.JSONDecodeError:
                summary = {}
            pdfs.append(
                {
                    "id": r["id"],
                    "filename": r["filename"],
                    "file_size": r["file_size"],
                    "page_count": r["page_count"],
                    "summary": summary,
                    "created_at": r["created_at"],
                }
            )
        return jsonify({"pdfs": pdfs})
    finally:
        conn.close()


@advanced_bp.route("/api/pdfs/<int:pdf_id>", methods=["GET"])
@login_required_api
def api_get_pdf(pdf_id: int):
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT * FROM pdf_documents WHERE id = ? AND user_id = ?",
            (pdf_id, session["user_id"]),
        ).fetchone()
        if not row:
            return jsonify({"error": "PDF document not found."}), 404

        qa_rows = conn.execute(
            """
            SELECT id, question, answer_json, is_demo, created_at
            FROM pdf_qa_history
            WHERE pdf_id = ? AND user_id = ?
            ORDER BY id ASC
            """,
            (pdf_id, session["user_id"]),
        ).fetchall()

        qa_list = []
        for q in qa_rows:
            try:
                ans = json.loads(q["answer_json"])
            except json.JSONDecodeError:
                ans = {}
            qa_list.append(
                {
                    "id": q["id"],
                    "question": q["question"],
                    "answer": ans,
                    "is_demo": bool(q["is_demo"]),
                    "created_at": q["created_at"],
                }
            )

        page_rows = conn.execute(
            "SELECT page_number, text_content FROM pdf_pages WHERE pdf_id = ? ORDER BY page_number ASC",
            (pdf_id,),
        ).fetchall()

        return jsonify(
            {
                "pdf": {
                    "id": row["id"],
                    "filename": row["filename"],
                    "file_size": row["file_size"],
                    "page_count": row["page_count"],
                    "summary": json.loads(row["summary_json"] or "{}"),
                    "created_at": row["created_at"],
                },
                "pages": [
                    {
                        "page_number": p["page_number"],
                        "excerpt": p["text_content"][:350] + ("..." if len(p["text_content"]) > 350 else ""),
                    }
                    for p in page_rows
                ],
                "qa_history": qa_list,
            }
        )
    finally:
        conn.close()


@advanced_bp.route("/api/pdfs/<int:pdf_id>/ask", methods=["POST"])
@login_required_api
def api_ask_pdf(pdf_id: int):
    data = request.get_json(silent=True) or {}
    question = str(data.get("question") or "").strip()
    if len(question) < 3:
        return jsonify({"error": "Please enter a question about the document (at least 3 characters)."}), 400

    conn = get_db_connection()
    try:
        pdf_row = conn.execute(
            "SELECT * FROM pdf_documents WHERE id = ? AND user_id = ?",
            (pdf_id, session["user_id"]),
        ).fetchone()
        if not pdf_row:
            return jsonify({"error": "PDF document not found."}), 404

        page_rows = conn.execute(
            "SELECT page_number, text_content FROM pdf_pages WHERE pdf_id = ? ORDER BY page_number ASC",
            (pdf_id,),
        ).fetchall()
        pages = [{"page_number": p["page_number"], "text_content": p["text_content"]} for p in page_rows]

        res = answer_pdf_question(pages, question, pdf_row["filename"])
        now_ts = utc_now_iso()

        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO pdf_qa_history (pdf_id, user_id, question, answer_json, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                pdf_id,
                session["user_id"],
                question,
                json.dumps(res["answer"]),
                1 if res["is_demo"] else 0,
                now_ts,
            ),
        )
        conn.commit()
        return jsonify(
            {
                "id": cur.lastrowid,
                "question": question,
                "answer": res["answer"],
                "is_demo": res["is_demo"],
                "notice": res["notice"],
                "created_at": now_ts,
            }
        ), 201
    finally:
        conn.close()


@advanced_bp.route("/api/pdfs/<int:pdf_id>/summarize", methods=["POST"])
@login_required_api
def api_resummarize_pdf(pdf_id: int):
    conn = get_db_connection()
    try:
        pdf_row = conn.execute(
            "SELECT * FROM pdf_documents WHERE id = ? AND user_id = ?",
            (pdf_id, session["user_id"]),
        ).fetchone()
        if not pdf_row:
            return jsonify({"error": "PDF document not found."}), 404

        page_rows = conn.execute(
            "SELECT page_number, text_content FROM pdf_pages WHERE pdf_id = ? ORDER BY page_number ASC",
            (pdf_id,),
        ).fetchall()
        pages = [{"page_number": p["page_number"], "text_content": p["text_content"]} for p in page_rows]
        res = summarize_pdf(pages, pdf_row["filename"])

        conn.execute(
            "UPDATE pdf_documents SET summary_json = ? WHERE id = ?",
            (json.dumps(res["summary"]), pdf_id),
        )
        conn.commit()
        return jsonify({"summary": res["summary"], "is_demo": res["is_demo"], "notice": res["notice"]})
    finally:
        conn.close()


@advanced_bp.route("/api/pdfs/<int:pdf_id>", methods=["DELETE"])
@login_required_api
def api_delete_pdf(pdf_id: int):
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT stored_filename FROM pdf_documents WHERE id = ? AND user_id = ?",
            (pdf_id, session["user_id"]),
        ).fetchone()
        if not row:
            return jsonify({"error": "PDF document not found."}), 404

        conn.execute("DELETE FROM pdf_documents WHERE id = ? AND user_id = ?", (pdf_id, session["user_id"]))
        conn.commit()

        file_path = os.path.join(UPLOAD_ROOT, str(session["user_id"]), row["stored_filename"])
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass
        return jsonify({"message": "PDF document deleted."})
    finally:
        conn.close()
