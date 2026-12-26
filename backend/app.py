"""
EduMate AI – Smart Learning Assistant
Main Flask application serving frontend pages, static assets, and REST APIs.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Dict, List

from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    redirect,
    request,
    send_from_directory,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash

# Ensure project root is on sys.path regardless of how the script is invoked
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

load_dotenv(os.path.join(BASE_DIR, ".env"))

from backend.ai_assistant import AIProviderError, call_llm_json, get_ai_config
from backend.doubt_solver import solve_doubt
from backend.pdf_assistant import build_pdf_context_text
from backend.quiz_generator import evaluate_quiz, generate_quiz
from backend.routes_advanced import _load_llm_thread_messages, advanced_bp
from backend.study_planner import generate_study_plan
from database.database import get_db_connection, init_db, utc_now_iso

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
CSS_DIR = os.path.join(BASE_DIR, "css")
JS_DIR = os.path.join(BASE_DIR, "js")

app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get("SECRET_KEY", "edumate-ai-dev-secret-key-change-in-prod")
app.config["JSON_SORT_KEYS"] = False
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB max upload

# Initialize database & demo account at startup
init_db()
app.register_blueprint(advanced_bp)


# ---------------------------------------------------------------------------
# Helpers & Auth Decorators
# ---------------------------------------------------------------------------

def login_required_api(fn):
    """Protect API endpoints and return 401 JSON when unauthenticated."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Authentication required. Please sign in."}), 401
        return fn(*args, **kwargs)
    return wrapper


def login_required_page(fn):
    """Protect HTML dashboard pages and redirect unauthenticated users to /login."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect("/login")
        return fn(*args, **kwargs)
    return wrapper


def _serialize_user(row) -> Dict[str, Any]:
    keys = row.keys()
    prefs = []
    if "preferred_subjects_json" in keys and row["preferred_subjects_json"]:
        try:
            prefs = json.loads(row["preferred_subjects_json"])
        except json.JSONDecodeError:
            prefs = []
    if not isinstance(prefs, list):
        prefs = []

    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "college": row["college"] or "",
        "major": row["major"] or "",
        "semester": row["semester"] or "",
        "daily_study_goal": float(row["daily_study_goal"] or 3.0),
        "bio": row["bio"] or "",
        "preferred_subjects": [str(s) for s in prefs if str(s).strip()],
        "learning_goals": (row["learning_goals"] or "") if "learning_goals" in keys else "",
        "learning_level": (row["learning_level"] or "Intermediate") if "learning_level" in keys else "Intermediate",
        "reminders_enabled": bool(row["reminders_enabled"]) if "reminders_enabled" in keys else True,
        "created_at": row["created_at"],
    }


def _compute_progress_metrics(conn, user_id: int) -> Dict[str, Any]:
    """Compute core dashboard & performance metrics from SQLite for a user."""
    results = conn.execute(
        """
        SELECT id, quiz_id, subject, topic, score, total_questions, percentage,
               time_taken_seconds, created_at
        FROM quiz_results
        WHERE user_id = ?
        ORDER BY created_at ASC
        """,
        (user_id,),
    ).fetchall()

    tasks = conn.execute(
        """
        SELECT id, plan_id, day_number, day_label, subject, topic, task_title,
               duration_minutes, priority, due_date, reminder_time, reminder_enabled,
               completed, completed_at, created_at
        FROM study_tasks
        WHERE user_id = ?
        ORDER BY day_number ASC, id ASC
        """,
        (user_id,),
    ).fetchall()

    doubts_count_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM chat_messages WHERE user_id = ? AND role = 'user'",
        (user_id,),
    ).fetchone()
    legacy_doubts_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM doubt_history WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    doubts_count = max(
        int(doubts_count_row["cnt"]) if doubts_count_row else 0,
        int(legacy_doubts_row["cnt"]) if legacy_doubts_row else 0,
    )

    debugs_count = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM code_debug_history WHERE user_id = ?", (user_id,)).fetchone()["cnt"]
    )
    notes_count = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM study_notes WHERE user_id = ?", (user_id,)).fetchone()["cnt"]
    )
    pdfs_count = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM pdf_documents WHERE user_id = ?", (user_id,)).fetchone()["cnt"]
    )
    conversations_count = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM chat_conversations WHERE user_id = ?", (user_id,)).fetchone()["cnt"]
    )

    total_quizzes = len(results)
    avg_score = (
        round(sum(float(r["percentage"]) for r in results) / total_quizzes, 1)
        if total_quizzes > 0
        else 0.0
    )

    tasks_total = len(tasks)
    tasks_completed = sum(1 for t in tasks if int(t["completed"]) == 1)
    task_minutes_completed = sum(
        int(t["duration_minutes"]) for t in tasks if int(t["completed"]) == 1
    )
    quiz_seconds = sum(int(r["time_taken_seconds"] or 0) for r in results)
    study_hours = round((task_minutes_completed / 60.0) + (quiz_seconds / 3600.0), 1)

    task_completion_pct = (
        round((tasks_completed / tasks_total) * 100, 1) if tasks_total > 0 else 0.0
    )

    # Weighted learning progress: combines quiz performance, task completion, and engagement
    if total_quizzes > 0 and tasks_total > 0:
        learning_progress = round((avg_score * 0.55) + (task_completion_pct * 0.45), 1)
    elif total_quizzes > 0:
        learning_progress = round(avg_score, 1)
    elif tasks_total > 0:
        learning_progress = round(task_completion_pct, 1)
    else:
        learning_progress = min(100.0, (doubts_count + notes_count + debugs_count) * 10.0)

    completed_topics = sorted({f"{t['subject']}: {t['topic']}" for t in tasks if int(t["completed"]) == 1})

    return {
        "results": results,
        "tasks": tasks,
        "total_quizzes": total_quizzes,
        "average_score": avg_score,
        "study_hours": study_hours,
        "learning_progress": learning_progress,
        "tasks_completed": tasks_completed,
        "tasks_total": tasks_total,
        "task_completion_pct": task_completion_pct,
        "doubts_asked": doubts_count,
        "code_debugs": debugs_count,
        "notes_created": notes_count,
        "pdfs_uploaded": pdfs_count,
        "conversations_count": conversations_count,
        "completed_topics": completed_topics,
    }


def _build_analytical_recommendations(
    subject_perf: List[Dict[str, Any]],
    weak_topics: List[Dict[str, Any]],
    tasks_completed: int,
    tasks_total: int,
    avg_score: float,
) -> List[Dict[str, str]]:
    """Generate actionable study coaching suggestions grounded in real student data."""
    recs: List[Dict[str, str]] = []

    if weak_topics:
        top_weak = weak_topics[0]
        recs.append(
            {
                "title": f"Target {top_weak['topic']} ({top_weak['subject']})",
                "detail": (
                    f"Your average score on {top_weak['topic']} is {top_weak['percentage']}%. "
                    "Use AI Doubt Solver to break down core definitions, then retake a 5-question Medium quiz."
                ),
                "action_type": "quiz",
                "subject": top_weak["subject"],
                "topic": top_weak["topic"],
            }
        )

    if tasks_total > tasks_completed:
        remaining = tasks_total - tasks_completed
        recs.append(
            {
                "title": f"Complete {remaining} Pending Study Task{'s' if remaining > 1 else ''}",
                "detail": (
                    "Consistent daily task completion builds exam readiness. Knock out your highest-priority "
                    "45-minute block in Study Planner today."
                ),
                "action_type": "planner",
                "subject": "",
                "topic": "",
            }
        )

    if len(subject_perf) >= 2:
        strongest = max(subject_perf, key=lambda x: x["average_score"])
        recs.append(
            {
                "title": f"Maintain Momentum in {strongest['subject']}",
                "detail": (
                    f"You are averaging {strongest['average_score']}% in {strongest['subject']}. "
                    "Try switching Quiz Generator difficulty to 'Hard' to stress-test edge cases."
                ),
                "action_type": "quiz",
                "subject": strongest["subject"],
                "topic": "Advanced Practice",
            }
        )

    if not recs:
        recs.append(
            {
                "title": "Start Your First Diagnostic Quiz",
                "detail": (
                    "Generate a 5-question quiz in your toughest college subject so EduMate AI can map your "
                    "strengths and pinpoint topics needing extra practice."
                ),
                "action_type": "quiz",
                "subject": "Computer Science",
                "topic": "Core Fundamentals",
            }
        )

    if avg_score >= 85 and len(recs) < 3:
        recs.append(
            {
                "title": "Level Up with Spaced Active Recall",
                "detail": (
                    f"Your overall quiz average is an impressive {avg_score}%. Schedule weekly mixed-topic "
                    "reviews in Study Planner to lock in long-term retention."
                ),
                "action_type": "planner",
                "subject": "",
                "topic": "",
            }
        )

    return recs


# ---------------------------------------------------------------------------
# Frontend Page & Static Asset Routes
# ---------------------------------------------------------------------------

@app.route("/")
@app.route("/index.html")
def serve_landing():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/login")
@app.route("/login.html")
def serve_login():
    if session.get("user_id"):
        return redirect("/dashboard")
    return send_from_directory(FRONTEND_DIR, "login.html")


@app.route("/register")
@app.route("/register.html")
def serve_register():
    if session.get("user_id"):
        return redirect("/dashboard")
    return send_from_directory(FRONTEND_DIR, "register.html")


@app.route("/dashboard")
@app.route("/dashboard.html")
@login_required_page
def serve_dashboard():
    return send_from_directory(FRONTEND_DIR, "dashboard.html")


@app.route("/doubt-solver")
@app.route("/doubt-solver.html")
@login_required_page
def serve_doubt_solver():
    return send_from_directory(FRONTEND_DIR, "doubt-solver.html")


@app.route("/quiz-generator")
@app.route("/quiz-generator.html")
@login_required_page
def serve_quiz_generator():
    return send_from_directory(FRONTEND_DIR, "quiz-generator.html")


@app.route("/study-planner")
@app.route("/study-planner.html")
@login_required_page
def serve_study_planner():
    return send_from_directory(FRONTEND_DIR, "study-planner.html")


@app.route("/progress")
@app.route("/progress.html")
@login_required_page
def serve_progress():
    return send_from_directory(FRONTEND_DIR, "progress.html")


@app.route("/profile")
@app.route("/profile.html")
@login_required_page
def serve_profile():
    return send_from_directory(FRONTEND_DIR, "profile.html")


@app.route("/css/<path:filename>")
def serve_css(filename):
    return send_from_directory(CSS_DIR, filename)


@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory(JS_DIR, filename)


# ---------------------------------------------------------------------------
# Auth & Profile API
# ---------------------------------------------------------------------------

@app.route("/api/ai/status", methods=["GET"])
def api_ai_status():
    return jsonify(get_ai_config())


@app.route("/api/auth/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    full_name = str(data.get("full_name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    college = str(data.get("college") or "").strip()
    major = str(data.get("major") or "").strip()
    semester = str(data.get("semester") or "").strip()

    if len(full_name) < 2:
        return jsonify({"error": "Please enter your full name (at least 2 characters)."}), 400
    if "@" not in email or "." not in email.split("@")[-1]:
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400

    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return jsonify({"error": "An account with this email already exists."}), 409

        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO users (
                full_name, email, password_hash, college, major, semester, daily_study_goal, bio, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                full_name,
                email,
                generate_password_hash(password),
                college,
                major,
                semester,
                3.0,
                "",
                utc_now_iso(),
            ),
        )
        conn.commit()
        user_id = cursor.lastrowid
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        session["user_id"] = user_id
        return jsonify({"message": "Account created successfully.", "user": _serialize_user(user_row)}), 201
    finally:
        conn.close()


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    conn = get_db_connection()
    try:
        user_row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user_row or not check_password_hash(user_row["password_hash"], password):
            return jsonify({"error": "Invalid email or password."}), 401

        session["user_id"] = user_row["id"]
        return jsonify({"message": "Welcome back!", "user": _serialize_user(user_row)})
    finally:
        conn.close()


@app.route("/api/auth/demo", methods=["POST"])
def api_demo_login():
    """One-click sign-in to the pre-populated demo student account."""
    conn = get_db_connection()
    try:
        user_row = conn.execute(
            "SELECT * FROM users WHERE email = ?", ("alex@edumate.edu",)
        ).fetchone()
        if not user_row:
            init_db()
            user_row = conn.execute(
                "SELECT * FROM users WHERE email = ?", ("alex@edumate.edu",)
            ).fetchone()

        session["user_id"] = user_row["id"]
        return jsonify({"message": "Signed in as Demo Student.", "user": _serialize_user(user_row)})
    finally:
        conn.close()


@app.route("/api/auth/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"message": "Logged out successfully."})


@app.route("/api/auth/me", methods=["GET"])
@login_required_api
def api_me():
    conn = get_db_connection()
    try:
        user_row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if not user_row:
            session.clear()
            return jsonify({"error": "User not found."}), 401
        return jsonify({"user": _serialize_user(user_row), "ai_status": get_ai_config()})
    finally:
        conn.close()


@app.route("/api/profile", methods=["PUT"])
@login_required_api
def api_update_profile():
    data = request.get_json(silent=True) or {}
    full_name = str(data.get("full_name") or "").strip()
    college = str(data.get("college") or "").strip()
    major = str(data.get("major") or "").strip()
    semester = str(data.get("semester") or "").strip()
    bio = str(data.get("bio") or "").strip()
    learning_goals = str(data.get("learning_goals") or "").strip()
    learning_level = str(data.get("learning_level") or "Intermediate").strip()
    if learning_level not in ("Beginner", "Intermediate", "Advanced"):
        learning_level = "Intermediate"

    raw_prefs = data.get("preferred_subjects")
    if isinstance(raw_prefs, list):
        preferred_subjects = [str(s).strip() for s in raw_prefs if str(s).strip()][:15]
    elif isinstance(raw_prefs, str):
        preferred_subjects = [s.strip() for s in raw_prefs.split(",") if s.strip()][:15]
    else:
        preferred_subjects = None

    reminders_enabled = 1 if data.get("reminders_enabled", True) else 0

    try:
        daily_goal = float(data.get("daily_study_goal", 3.0))
        daily_goal = max(0.5, min(16.0, daily_goal))
    except (TypeError, ValueError):
        return jsonify({"error": "Daily study goal must be a valid number."}), 400

    if len(full_name) < 2:
        return jsonify({"error": "Full name must be at least 2 characters."}), 400

    conn = get_db_connection()
    try:
        if preferred_subjects is not None:
            conn.execute(
                """
                UPDATE users
                SET full_name = ?, college = ?, major = ?, semester = ?, daily_study_goal = ?,
                    bio = ?, preferred_subjects_json = ?, learning_goals = ?, learning_level = ?,
                    reminders_enabled = ?
                WHERE id = ?
                """,
                (
                    full_name,
                    college,
                    major,
                    semester,
                    daily_goal,
                    bio,
                    json.dumps(preferred_subjects),
                    learning_goals,
                    learning_level,
                    reminders_enabled,
                    session["user_id"],
                ),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET full_name = ?, college = ?, major = ?, semester = ?, daily_study_goal = ?,
                    bio = ?, learning_goals = ?, learning_level = ?, reminders_enabled = ?
                WHERE id = ?
                """,
                (
                    full_name,
                    college,
                    major,
                    semester,
                    daily_goal,
                    bio,
                    learning_goals,
                    learning_level,
                    reminders_enabled,
                    session["user_id"],
                ),
            )
        conn.commit()
        user_row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        return jsonify({"message": "Profile updated successfully.", "user": _serialize_user(user_row)})
    finally:
        conn.close()


@app.route("/api/profile/password", methods=["PUT"])
@login_required_api
def api_change_password():
    data = request.get_json(silent=True) or {}
    current_pw = str(data.get("current_password") or "")
    new_pw = str(data.get("new_password") or "")

    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters."}), 400

    conn = get_db_connection()
    try:
        user_row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if not user_row or not check_password_hash(user_row["password_hash"], current_pw):
            return jsonify({"error": "Current password is incorrect."}), 400

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_pw), session["user_id"]),
        )
        conn.commit()
        return jsonify({"message": "Password updated successfully."})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Student Dashboard API
# ---------------------------------------------------------------------------

@app.route("/api/dashboard", methods=["GET"])
@login_required_api
def api_dashboard():
    user_id = session["user_id"]
    conn = get_db_connection()
    try:
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user_row:
            return jsonify({"error": "User not found."}), 404

        metrics = _compute_progress_metrics(conn, user_id)

        # Build unified Recent Activity timeline
        activities: List[Dict[str, Any]] = []
        for r in metrics["results"][-5:]:
            activities.append(
                {
                    "type": "quiz",
                    "title": f"Completed {r['subject']} Quiz",
                    "subtitle": f"{r['topic']} • Scored {r['score']}/{r['total_questions']} ({r['percentage']}%)",
                    "timestamp": r["created_at"],
                }
            )

        for t in metrics["tasks"]:
            if int(t["completed"]) == 1:
                activities.append(
                    {
                        "type": "task",
                        "title": f"Completed Study Task",
                        "subtitle": f"{t['subject']}: {t['task_title']}",
                        "timestamp": t["completed_at"] or t["created_at"],
                    }
                )

        doubts = conn.execute(
            """
            SELECT id, mode, title, subject, updated_at
            FROM chat_conversations
            WHERE user_id = ?
            ORDER BY updated_at DESC
            LIMIT 5
            """,
            (user_id,),
        ).fetchall()
        for d in doubts:
            activities.append(
                {
                    "type": "doubt",
                    "title": f"{'Personal Tutor' if d['mode'] == 'tutor' else 'AI Doubt Solver'} ({d['subject']})",
                    "subtitle": d["title"][:85] + ("..." if len(d["title"]) > 85 else ""),
                    "timestamp": d["updated_at"],
                }
            )

        debug_rows = conn.execute(
            "SELECT language, title, created_at FROM code_debug_history WHERE user_id = ? ORDER BY id DESC LIMIT 3",
            (user_id,),
        ).fetchall()
        for dbg in debug_rows:
            activities.append(
                {
                    "type": "debug",
                    "title": f"Debugged {dbg['language']} Code",
                    "subtitle": dbg["title"],
                    "timestamp": dbg["created_at"],
                }
            )

        note_rows = conn.execute(
            "SELECT subject, title, created_at FROM study_notes WHERE user_id = ? ORDER BY id DESC LIMIT 3",
            (user_id,),
        ).fetchall()
        for nt in note_rows:
            activities.append(
                {
                    "type": "notes",
                    "title": f"Generated Smart Notes ({nt['subject']})",
                    "subtitle": nt["title"],
                    "timestamp": nt["created_at"],
                }
            )

        pdf_rows = conn.execute(
            "SELECT filename, page_count, created_at FROM pdf_documents WHERE user_id = ? ORDER BY id DESC LIMIT 3",
            (user_id,),
        ).fetchall()
        for pf in pdf_rows:
            activities.append(
                {
                    "type": "pdf",
                    "title": "Uploaded Study PDF",
                    "subtitle": f"{pf['filename']} ({pf['page_count']} pages)",
                    "timestamp": pf["created_at"],
                }
            )

        activities.sort(key=lambda item: item["timestamp"], reverse=True)

        upcoming_tasks = [
            {
                "id": t["id"],
                "day_label": t["day_label"],
                "subject": t["subject"],
                "topic": t["topic"],
                "task_title": t["task_title"],
                "duration_minutes": t["duration_minutes"],
                "priority": t["priority"],
                "due_date": t["due_date"] or "",
                "reminder_time": t["reminder_time"] or "",
                "reminder_enabled": bool(t["reminder_enabled"]),
                "completed": bool(t["completed"]),
            }
            for t in metrics["tasks"]
            if int(t["completed"]) == 0
        ][:6]

        reminders = [
            t for t in upcoming_tasks if t.get("reminder_enabled") or t.get("due_date")
        ][:4]

        return jsonify(
            {
                "user": _serialize_user(user_row),
                "stats": {
                    "total_quizzes": metrics["total_quizzes"],
                    "average_score": metrics["average_score"],
                    "study_hours": metrics["study_hours"],
                    "learning_progress": metrics["learning_progress"],
                    "tasks_completed": metrics["tasks_completed"],
                    "tasks_total": metrics["tasks_total"],
                    "doubts_asked": metrics["doubts_asked"],
                    "code_debugs": metrics["code_debugs"],
                    "notes_created": metrics["notes_created"],
                    "pdfs_uploaded": metrics["pdfs_uploaded"],
                    "conversations_count": metrics["conversations_count"],
                },
                "recent_activity": activities[:10],
                "upcoming_tasks": upcoming_tasks,
                "reminders": reminders,
                "ai_status": get_ai_config(),
            }
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AI Doubt Solver API
# ---------------------------------------------------------------------------

@app.route("/api/doubts", methods=["GET"])
@login_required_api
def api_get_doubts():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, subject, difficulty_level, question, answer_json, is_demo, created_at
            FROM doubt_history
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (session["user_id"],),
        ).fetchall()

        items = []
        for r in rows:
            items.append(
                {
                    "id": r["id"],
                    "subject": r["subject"],
                    "difficulty_level": r["difficulty_level"],
                    "question": r["question"],
                    "answer": json.loads(r["answer_json"]),
                    "is_demo": bool(r["is_demo"]),
                    "created_at": r["created_at"],
                }
            )
        return jsonify({"history": items, "ai_status": get_ai_config()})
    finally:
        conn.close()


@app.route("/api/doubts/ask", methods=["POST"])
@login_required_api
def api_ask_doubt():
    data = request.get_json(silent=True) or {}
    question = str(data.get("question") or data.get("message") or "").strip()
    subject = str(data.get("subject") or "General").strip() or "General"
    difficulty_level = str(
        data.get("difficulty_level") or data.get("level") or "Step-by-Step"
    ).strip()

    if not question:
        return jsonify({"error": "Please enter a question before sending."}), 400
    if len(question) < 2:
        return jsonify({"error": "Please enter a clear academic question (at least 2 characters)."}), 400

    raw_conv_id = data.get("conversation_id")
    conv_id = None
    if raw_conv_id not in (None, "", "null", "undefined"):
        try:
            conv_id = int(raw_conv_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid conversation ID."}), 400

    conn = get_db_connection()
    try:
        conv_row = None
        conversation_messages: List[Dict[str, str]] = []
        if conv_id is not None:
            conv_row = conn.execute(
                "SELECT * FROM chat_conversations WHERE id = ? AND user_id = ? AND mode = 'doubt'",
                (conv_id, session["user_id"]),
            ).fetchone()
            if not conv_row:
                return jsonify({"error": "Conversation not found."}), 404
            conversation_messages = _load_llm_thread_messages(conn, conv_id)

        try:
            result = solve_doubt(
                question=question,
                subject=subject,
                difficulty_level=difficulty_level,
                conversation_messages=conversation_messages or None,
            )
        except AIProviderError as exc:
            return jsonify({"error": exc.message, "provider_error": True}), exc.status_code

        now_ts = utc_now_iso()
        cursor = conn.cursor()

        # Keep legacy doubt_history table updated for backward compatibility
        cursor.execute(
            """
            INSERT INTO doubt_history (user_id, subject, difficulty_level, question, answer_json, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                subject,
                difficulty_level,
                question,
                json.dumps(result["answer"]),
                1 if result["is_demo"] else 0,
                now_ts,
            ),
        )
        doubt_id = cursor.lastrowid

        # Create or update conversational thread so follow-ups retain full context
        if conv_row is None:
            conv_title = question[:61] + ("..." if len(question) > 61 else "")
            cursor.execute(
                """
                INSERT INTO chat_conversations (user_id, mode, title, subject, level, created_at, updated_at)
                VALUES (?, 'doubt', ?, ?, ?, ?, ?)
                """,
                (session["user_id"], conv_title, subject, difficulty_level, now_ts, now_ts),
            )
            conv_id = cursor.lastrowid
        else:
            conv_title = conv_row["title"]
            if not conversation_messages:
                conv_title = question[:61] + ("..." if len(question) > 61 else "")
            cursor.execute(
                """
                UPDATE chat_conversations
                SET title = ?, subject = ?, level = ?, updated_at = ?
                WHERE id = ?
                """,
                (conv_title, subject, difficulty_level, now_ts, conv_id),
            )

        assistant_text = result["answer"].get("summary") or "Explanation generated."
        cursor.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'user', ?, '{}', ?, ?)
            """,
            (conv_id, session["user_id"], question, 1 if result["is_demo"] else 0, now_ts),
        )
        user_msg_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?, ?)
            """,
            (
                conv_id,
                session["user_id"],
                assistant_text,
                json.dumps(result["answer"]),
                1 if result["is_demo"] else 0,
                now_ts,
            ),
        )
        ai_msg_id = cursor.lastrowid
        conn.commit()

        return jsonify(
            {
                "id": doubt_id,
                "conversation_id": conv_id,
                "title": conv_title,
                "subject": subject,
                "difficulty_level": difficulty_level,
                "question": question,
                "answer": result["answer"],
                "user_message": {
                    "id": user_msg_id,
                    "role": "user",
                    "content": question,
                    "structured": {},
                    "created_at": now_ts,
                },
                "assistant_message": {
                    "id": ai_msg_id,
                    "role": "assistant",
                    "content": assistant_text,
                    "structured": result["answer"],
                    "is_demo": result["is_demo"],
                    "created_at": now_ts,
                },
                "is_demo": result["is_demo"],
                "notice": result["notice"],
                "created_at": now_ts,
            }
        ), 201
    finally:
        conn.close()



@app.route("/api/quizzes/generate", methods=["POST"])
@login_required_api
def api_generate_quiz():
    data = request.get_json(silent=True) or {}

    subject = str(data.get("subject") or "").strip()
    topic = str(data.get("topic") or "").strip()
    difficulty = str(data.get("difficulty") or "Medium").strip()

    pdf_id = data.get("pdf_id")
    source_context = ""

    try:
        num_questions = int(data.get("num_questions", 5))
    except (TypeError, ValueError):
        num_questions = 5

    num_questions = max(3, min(10, num_questions))

    conn = get_db_connection()

    try:
        # Generate quiz from uploaded PDF
        if pdf_id is not None:
            try:
                pdf_id = int(pdf_id)
            except (TypeError, ValueError):
                return jsonify({"error": "Invalid PDF ID."}), 400

            pdf_row = conn.execute(
                """
                SELECT id, filename
                FROM pdf_documents
                WHERE id = ? AND user_id = ?
                """,
                (pdf_id, session["user_id"]),
            ).fetchone()

            if not pdf_row:
                return jsonify({"error": "PDF document not found."}), 404

            page_rows = conn.execute(
                """
                SELECT page_number, text_content
                FROM pdf_pages
                WHERE pdf_id = ?
                ORDER BY page_number ASC
                """,
                (pdf_id,),
            ).fetchall()

            pages = [
                {
                    "page_number": row["page_number"],
                    "text_content": row["text_content"],
                }
                for row in page_rows
            ]

            source_context = build_pdf_context_text(
                pages,
                max_chars=16000
            )

            if not source_context.strip():
                return jsonify({"error": "No readable content found in the PDF."}), 400

            if not subject:
                subject = "PDF Study"

            if not topic:
                topic = os.path.splitext(pdf_row["filename"])[0]

        if len(subject) < 2 or len(topic) < 2:
            return jsonify(
                {"error": "Please provide both a subject and a topic."}
            ), 400

        generated = generate_quiz(
            subject=subject,
            topic=topic,
            difficulty=difficulty,
            num_questions=num_questions,
            source_context=source_context,
        )

        questions = generated["questions"]
        now_ts = utc_now_iso()

        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO quizzes (
                user_id, subject, topic, difficulty,
                questions_json, total_questions, is_demo, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                subject,
                topic,
                difficulty,
                json.dumps(questions),
                len(questions),
                1 if generated["is_demo"] else 0,
                now_ts,
            ),
        )

        conn.commit()
        quiz_id = cursor.lastrowid

        # Hide correct answers from the client
        client_questions = [
            {
                "index": i,
                "question": q["question"],
                "options": q["options"],
                "question_type": q.get("question_type", "mcq"),
            }
            for i, q in enumerate(questions)
        ]

        return jsonify(
            {
                "quiz_id": quiz_id,
                "subject": subject,
                "topic": topic,
                "difficulty": difficulty,
                "total_questions": len(questions),
                "questions": client_questions,
                "is_demo": generated["is_demo"],
                "notice": generated["notice"],
                "created_at": now_ts,
            }
        ), 201

    finally:
        conn.close()


@app.route("/api/quizzes/<int:quiz_id>/submit", methods=["POST"])
@login_required_api
def api_submit_quiz(quiz_id: int):
    data = request.get_json(silent=True) or {}
    answers = data.get("answers")
    if not isinstance(answers, list):
        return jsonify({"error": "Answers must be provided as a list."}), 400

    try:
        time_taken = max(0, int(data.get("time_taken_seconds", 0)))
    except (TypeError, ValueError):
        time_taken = 0

    conn = get_db_connection()
    try:
        quiz_row = conn.execute(
            "SELECT * FROM quizzes WHERE id = ? AND user_id = ?",
            (quiz_id, session["user_id"]),
        ).fetchone()
        if not quiz_row:
            return jsonify({"error": "Quiz not found."}), 404

        questions = json.loads(quiz_row["questions_json"])
        evaluation = evaluate_quiz(questions, answers)

        now_ts = utc_now_iso()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO quiz_results (
                quiz_id, user_id, subject, topic, score, total_questions,
                percentage, answers_json, time_taken_seconds, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quiz_id,
                session["user_id"],
                quiz_row["subject"],
                quiz_row["topic"],
                evaluation["score"],
                evaluation["total_questions"],
                evaluation["percentage"],
                json.dumps(answers),
                time_taken,
                now_ts,
            ),
        )
        conn.commit()

        return jsonify(
            {
                "result_id": cursor.lastrowid,
                "quiz_id": quiz_id,
                "subject": quiz_row["subject"],
                "topic": quiz_row["topic"],
                "difficulty": quiz_row["difficulty"],
                "score": evaluation["score"],
                "total_questions": evaluation["total_questions"],
                "percentage": evaluation["percentage"],
                "time_taken_seconds": time_taken,
                "breakdown": evaluation["breakdown"],
                "created_at": now_ts,
            }
        )
    finally:
        conn.close()


@app.route("/api/quizzes/history", methods=["GET"])
@login_required_api
def api_quiz_history():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT r.id AS result_id, r.quiz_id, r.subject, r.topic, q.difficulty,
                   r.score, r.total_questions, r.percentage, r.time_taken_seconds, r.created_at
            FROM quiz_results r
            JOIN quizzes q ON q.id = r.quiz_id
            WHERE r.user_id = ?
            ORDER BY r.id DESC
            """,
            (session["user_id"],),
        ).fetchall()

        history = [
            {
                "result_id": r["result_id"],
                "quiz_id": r["quiz_id"],
                "subject": r["subject"],
                "topic": r["topic"],
                "difficulty": r["difficulty"],
                "score": r["score"],
                "total_questions": r["total_questions"],
                "percentage": float(r["percentage"]),
                "time_taken_seconds": r["time_taken_seconds"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
        return jsonify({"history": history})
    finally:
        conn.close()


@app.route("/api/quizzes/<int:quiz_id>", methods=["GET"])
@login_required_api
def api_get_quiz(quiz_id: int):
    conn = get_db_connection()
    try:
        quiz_row = conn.execute(
            "SELECT * FROM quizzes WHERE id = ? AND user_id = ?",
            (quiz_id, session["user_id"]),
        ).fetchone()
        if not quiz_row:
            return jsonify({"error": "Quiz not found."}), 404

        questions = json.loads(quiz_row["questions_json"])
        client_questions = [
            {"index": i, "question": q["question"], "options": q["options"]}
            for i, q in enumerate(questions)
        ]
        return jsonify(
            {
                "quiz_id": quiz_row["id"],
                "subject": quiz_row["subject"],
                "topic": quiz_row["topic"],
                "difficulty": quiz_row["difficulty"],
                "total_questions": quiz_row["total_questions"],
                "questions": client_questions,
                "is_demo": bool(quiz_row["is_demo"]),
                "created_at": quiz_row["created_at"],
            }
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AI Study Planner API
# ---------------------------------------------------------------------------

@app.route("/api/planner/plans", methods=["GET"])
@login_required_api
def api_get_plans():
    conn = get_db_connection()
    try:
        plan_rows = conn.execute(
            "SELECT * FROM study_plans WHERE user_id = ? ORDER BY id DESC",
            (session["user_id"],),
        ).fetchall()

        task_rows = conn.execute(
            "SELECT * FROM study_tasks WHERE user_id = ? ORDER BY day_number ASC, id ASC",
            (session["user_id"],),
        ).fetchall()

        tasks_by_plan: Dict[int, List[Dict[str, Any]]] = {}
        for t in task_rows:
            tasks_by_plan.setdefault(t["plan_id"], []).append(
                {
                    "id": t["id"],
                    "plan_id": t["plan_id"],
                    "day_number": t["day_number"],
                    "day_label": t["day_label"],
                    "subject": t["subject"],
                    "topic": t["topic"],
                    "task_title": t["task_title"],
                    "duration_minutes": t["duration_minutes"],
                    "priority": t["priority"],
                    "completed": bool(t["completed"]),
                    "completed_at": t["completed_at"],
                }
            )

        plans = []
        for p in plan_rows:
            plan_tasks = tasks_by_plan.get(p["id"], [])
            done = sum(1 for item in plan_tasks if item["completed"])
            plans.append(
                {
                    "id": p["id"],
                    "title": p["title"],
                    "subjects": json.loads(p["subjects_json"]),
                    "hours_per_day": float(p["hours_per_day"]),
                    "plan_days": p["plan_days"],
                    "summary": p["summary"],
                    "is_demo": bool(p["is_demo"]),
                    "created_at": p["created_at"],
                    "tasks": plan_tasks,
                    "completed_count": done,
                    "total_count": len(plan_tasks),
                }
            )
        return jsonify({"plans": plans, "ai_status": get_ai_config()})
    finally:
        conn.close()


@app.route("/api/planner/generate", methods=["POST"])
@login_required_api
def api_generate_plan():
    data = request.get_json(silent=True) or {}
    subjects = data.get("subjects")
    if not isinstance(subjects, list) or not any((s.get("subject") or "").strip() for s in subjects if isinstance(s, dict)):
        return jsonify({"error": "Please enter at least one subject to plan."}), 400

    try:
        hours_per_day = float(data.get("hours_per_day", 2.5))
    except (TypeError, ValueError):
        return jsonify({"error": "Available hours per day must be a number."}), 400

    try:
        plan_days = int(data.get("plan_days", 7))
    except (TypeError, ValueError):
        plan_days = 7

    preferred_time = str(data.get("preferred_time") or "Evening").strip()
    goal_note = str(data.get("goal_note") or "").strip()

    generated = generate_study_plan(
        subjects=subjects,
        hours_per_day=hours_per_day,
        plan_days=plan_days,
        preferred_time=preferred_time,
        goal_note=goal_note,
    )
    plan_payload = generated["plan"]

    conn = get_db_connection()
    try:
        now_ts = utc_now_iso()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO study_plans (user_id, title, subjects_json, hours_per_day, plan_days, summary, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                plan_payload["title"],
                json.dumps(subjects),
                hours_per_day,
                plan_days,
                plan_payload["summary"],
                1 if generated["is_demo"] else 0,
                now_ts,
            ),
        )
        plan_id = cursor.lastrowid

        inserted_tasks = []

        plan_start_date = datetime.now().date()

        reminder_times = {
            "morning": "09:00",
            "afternoon": "14:00",
            "evening": "18:00",
            "night": "20:00",
        }

        reminder_time = reminder_times.get(
            preferred_time.lower(), "18:00"
        )

        for task in plan_payload["tasks"]:
            due_date = (
                plan_start_date
                + timedelta(days=int(task["day_number"]) - 1)
            ).isoformat()

            cursor.execute(
                """
                INSERT INTO study_tasks (
                    plan_id, user_id, day_number, day_label, subject, topic,
                    task_title, duration_minutes, priority,
                    due_date, reminder_time, reminder_enabled,
                    completed, completed_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, NULL, ?)
                """,
                (
                    plan_id,
                    session["user_id"],
                    task["day_number"],
                    task["day_label"],
                    task["subject"],
                    task["topic"],
                    task["task_title"],
                    task["duration_minutes"],
                    task["priority"],
                    due_date,
                    reminder_time,
                    now_ts,
                ),
            )

            inserted_tasks.append(
                {
                    "id": cursor.lastrowid,
                    "plan_id": plan_id,
                    **task,
                    "due_date": due_date,
                    "reminder_time": reminder_time,
                    "reminder_enabled": True,
                    "completed": False,
                    "completed_at": None,
                }
            )
        conn.commit()
        return jsonify(
            {
                "plan": {
                    "id": plan_id,
                    "title": plan_payload["title"],
                    "subjects": subjects,
                    "hours_per_day": hours_per_day,
                    "plan_days": plan_days,
                    "summary": plan_payload["summary"],
                    "is_demo": generated["is_demo"],
                    "created_at": now_ts,
                    "tasks": inserted_tasks,
                    "completed_count": 0,
                    "total_count": len(inserted_tasks),
                },
                "is_demo": generated["is_demo"],
                "notice": generated["notice"],
            }
        ), 201
    finally:
        conn.close()


@app.route("/api/planner/tasks", methods=["POST"])
@login_required_api
def api_add_task():
    data = request.get_json(silent=True) or {}
    plan_id = data.get("plan_id")
    subject = str(data.get("subject") or "").strip()
    topic = str(data.get("topic") or "General Practice").strip()
    task_title = str(data.get("task_title") or "").strip()
    priority = str(data.get("priority") or "Medium").strip().title()
    if priority not in ("High", "Medium", "Low"):
        priority = "Medium"

    try:
        day_number = max(1, min(14, int(data.get("day_number", 1))))
        duration_minutes = max(10, min(240, int(data.get("duration_minutes", 45))))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid day or duration value."}), 400

    if not plan_id or not subject or not task_title:
        return jsonify({"error": "Plan ID, subject, and task title are required."}), 400

    conn = get_db_connection()
    try:
        plan_row = conn.execute(
            "SELECT id FROM study_plans WHERE id = ? AND user_id = ?",
            (plan_id, session["user_id"]),
        ).fetchone()
        if not plan_row:
            return jsonify({"error": "Study plan not found."}), 404

        day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        day_label = f"Day {day_number} - {day_names[(day_number - 1) % 7]}"
        now_ts = utc_now_iso()

        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO study_tasks (
                plan_id, user_id, day_number, day_label, subject, topic,
                task_title, duration_minutes, priority, completed, completed_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?)
            """,
            (
                plan_id,
                session["user_id"],
                day_number,
                day_label,
                subject,
                topic,
                task_title,
                duration_minutes,
                priority,
                now_ts,
            ),
        )
        conn.commit()
        return jsonify(
            {
                "task": {
                    "id": cursor.lastrowid,
                    "plan_id": plan_id,
                    "day_number": day_number,
                    "day_label": day_label,
                    "subject": subject,
                    "topic": topic,
                    "task_title": task_title,
                    "duration_minutes": duration_minutes,
                    "priority": priority,
                    "completed": False,
                    "completed_at": None,
                }
            }
        ), 201
    finally:
        conn.close()


@app.route("/api/planner/tasks/<int:task_id>", methods=["PATCH"])
@login_required_api
def api_update_task(task_id: int):
    data = request.get_json(silent=True) or {}
    conn = get_db_connection()
    try:
        task_row = conn.execute(
            "SELECT * FROM study_tasks WHERE id = ? AND user_id = ?",
            (task_id, session["user_id"]),
        ).fetchone()
        if not task_row:
            return jsonify({"error": "Task not found."}), 404

        if "completed" in data:
            completed = 1 if bool(data["completed"]) else 0
            completed_at = utc_now_iso() if completed else None
        else:
            completed = task_row["completed"]
            completed_at = task_row["completed_at"]

        conn.execute(
            "UPDATE study_tasks SET completed = ?, completed_at = ? WHERE id = ?",
            (completed, completed_at, task_id),
        )
        conn.commit()
        return jsonify(
            {
                "id": task_id,
                "completed": bool(completed),
                "completed_at": completed_at,
            }
        )
    finally:
        conn.close()


@app.route("/api/planner/tasks/<int:task_id>", methods=["DELETE"])
@login_required_api
def api_delete_task(task_id: int):
    conn = get_db_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM study_tasks WHERE id = ? AND user_id = ?",
            (task_id, session["user_id"]),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"error": "Task not found."}), 404
        return jsonify({"message": "Task deleted."})
    finally:
        conn.close()


@app.route("/api/planner/plans/<int:plan_id>", methods=["DELETE"])
@login_required_api
def api_delete_plan(plan_id: int):
    conn = get_db_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM study_plans WHERE id = ? AND user_id = ?",
            (plan_id, session["user_id"]),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"error": "Study plan not found."}), 404
        return jsonify({"message": "Study plan deleted."})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AI Performance Tracker API
# ---------------------------------------------------------------------------

def _compile_progress_data(conn, user_id: int) -> Dict[str, Any]:
    metrics = _compute_progress_metrics(conn, user_id)
    results = metrics["results"]
    tasks = metrics["tasks"]

    score_trend = [
        {
            "label": f"{r['subject'][:14]} ({r['created_at'][:10]})",
            "subject": r["subject"],
            "topic": r["topic"],
            "percentage": float(r["percentage"]),
            "score": r["score"],
            "total_questions": r["total_questions"],
            "created_at": r["created_at"],
        }
        for r in results
    ]

    # Aggregate by subject
    subj_map: Dict[str, List[float]] = {}
    for r in results:
        subj_map.setdefault(r["subject"], []).append(float(r["percentage"]))

    subject_performance = [
        {
            "subject": subj,
            "average_score": round(sum(vals) / len(vals), 1),
            "attempts": len(vals),
        }
        for subj, vals in subj_map.items()
    ]
    subject_performance.sort(key=lambda x: x["average_score"], reverse=True)

    # Identify weak topics (< 75%) and strong topics (>= 75%)
    topic_map: Dict[str, Dict[str, Any]] = {}
    for r in results:
        key = f"{r['subject']}::{r['topic']}"
        entry = topic_map.setdefault(
            key, {"subject": r["subject"], "topic": r["topic"], "scores": []}
        )
        entry["scores"].append(float(r["percentage"]))

    weak_topics: List[Dict[str, Any]] = []
    strong_topics: List[Dict[str, Any]] = []
    for entry in topic_map.values():
        avg = round(sum(entry["scores"]) / len(entry["scores"]), 1)
        item = {
            "subject": entry["subject"],
            "topic": entry["topic"],
            "percentage": avg,
            "attempts": len(entry["scores"]),
        }
        if avg < 75.0:
            weak_topics.append(item)
        else:
            strong_topics.append(item)

    weak_topics.sort(key=lambda x: x["percentage"])
    strong_topics.sort(key=lambda x: x["percentage"], reverse=True)

    # Study hours by subject (completed tasks)
    hours_by_subject_map: Dict[str, float] = {}
    for t in tasks:
        if int(t["completed"]) == 1:
            hrs = int(t["duration_minutes"]) / 60.0
            hours_by_subject_map[t["subject"]] = round(
                hours_by_subject_map.get(t["subject"], 0.0) + hrs, 2
            )

    study_hours_by_subject = [
        {"subject": s, "hours": h} for s, h in hours_by_subject_map.items()
    ]

    recommendations = _build_analytical_recommendations(
        subject_performance,
        weak_topics,
        metrics["tasks_completed"],
        metrics["tasks_total"],
        metrics["average_score"],
    )

    return {
        "summary": {
            "total_quizzes": metrics["total_quizzes"],
            "average_score": metrics["average_score"],
            "study_hours": metrics["study_hours"],
            "learning_progress": metrics["learning_progress"],
            "tasks_completed": metrics["tasks_completed"],
            "tasks_total": metrics["tasks_total"],
            "task_completion_pct": metrics["task_completion_pct"],
            "doubts_asked": metrics["doubts_asked"],
        },
        "score_trend": score_trend,
        "subject_performance": subject_performance,
        "study_hours_by_subject": study_hours_by_subject,
        "weak_topics": weak_topics,
        "strong_topics": strong_topics,
        "completed_topics": metrics["completed_topics"],
        "recommendations": recommendations,
        "ai_status": get_ai_config(),
    }


@app.route("/api/progress", methods=["GET"])
@login_required_api
def api_progress():
    conn = get_db_connection()
    try:
        return jsonify(_compile_progress_data(conn, session["user_id"]))
    finally:
        conn.close()


@app.route("/api/progress/insights", methods=["POST"])
@login_required_api
def api_progress_insights():
    """Generate personalized AI coaching insights from real user performance data."""
    conn = get_db_connection()
    try:
        progress = _compile_progress_data(conn, session["user_id"])
    finally:
        conn.close()

    system_prompt = (
        "You are EduMate AI, an academic performance coach. "
        "Analyze the student's quiz scores, weak topics, and study task completion. "
        "Return ONLY valid JSON: "
        '{"recommendations": [{"title": "...", "detail": "...", "action_type": "quiz|planner|doubt", "subject": "...", "topic": "..."}]}'
    )
    user_prompt = (
        f"Student Summary: {json.dumps(progress['summary'])}\n"
        f"Subject Performance: {json.dumps(progress['subject_performance'])}\n"
        f"Weak Topics: {json.dumps(progress['weak_topics'])}\n"
        f"Strong Topics: {json.dumps(progress['strong_topics'])}\n\n"
        "Provide 3 concrete, encouraging, personalized improvement recommendations."
    )

    llm_data, is_demo, notice = call_llm_json(system_prompt, user_prompt, temperature=0.35)
    if llm_data and not is_demo and isinstance(llm_data.get("recommendations"), list):
        recs = [
            {
                "title": str(r.get("title") or "Study Recommendation"),
                "detail": str(r.get("detail") or ""),
                "action_type": str(r.get("action_type") or "quiz"),
                "subject": str(r.get("subject") or ""),
                "topic": str(r.get("topic") or ""),
            }
            for r in llm_data["recommendations"][:4]
            if isinstance(r, dict)
        ]
        if recs:
            return jsonify({"recommendations": recs, "is_demo": False, "notice": None})

    return jsonify(
        {
            "recommendations": progress["recommendations"],
            "is_demo": True,
            "notice": notice,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    app.run(host="127.0.0.1", port=port, debug=debug)
