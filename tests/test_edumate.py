"""
Comprehensive integration & API test suite for EduMate AI.
Tests authentication, authorization isolation, all 10 core features,
and PDF upload/extraction/Q&A/quiz workflows using an isolated test database.
"""

import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import database.database as db_mod
import backend.routes_advanced as adv_mod
from backend.app import app


def _make_sample_pdf_bytes(page_texts) -> bytes:
    """Construct a minimal valid multi-page PDF with extractable text."""
    objects = []
    # 1: Catalog, 2: Pages, 3: Font
    num_pages = len(page_texts)
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(num_pages))
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {num_pages} >>\nendobj\n".encode())
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for i, text in enumerate(page_texts):
        page_obj_num = 4 + i * 2
        content_obj_num = page_obj_num + 1
        safe_txt = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_data = f"BT /F1 12 Tf 72 720 Td ({safe_txt}) Tj ET".encode("latin-1")
        page_obj = (
            f"{page_obj_num} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>\n"
            f"endobj\n"
        ).encode()
        content_obj = (
            f"{content_obj_num} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode()
            + stream_data
            + b"\nendstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(content_obj)

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode())
    buf.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return buf.getvalue()


class EduMateIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp(prefix="edumate_test_")
        cls.orig_db_path = db_mod.DB_PATH
        cls.orig_upload_root = adv_mod.UPLOAD_ROOT

        db_mod.DB_PATH = os.path.join(cls.temp_dir, "test_edumate.db")
        adv_mod.UPLOAD_ROOT = os.path.join(cls.temp_dir, "uploads", "pdfs")
        db_mod.init_db()

        app.config["TESTING"] = True

    @classmethod
    def tearDownClass(cls):
        db_mod.DB_PATH = cls.orig_db_path
        adv_mod.UPLOAD_ROOT = cls.orig_upload_root
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.client = app.test_client()
        # Force fast deterministic Safe Demo Mode inside unit test suite
        # (Live Gemini API is verified separately so unit tests never depend on external network latency)
        self.env_patcher = patch.dict(
            os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}, clear=False
        )
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()

    def _login_demo(self, client=None):
        c = client or self.client
        res = c.post("/api/auth/demo")
        self.assertEqual(res.status_code, 200)
        return res.get_json()

    def test_01_auth_and_page_routes(self):
        # Unauthenticated dashboard redirects to /login
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.location)

        # Unauthenticated API returns 401
        r_api = self.client.get("/api/dashboard")
        self.assertEqual(r_api.status_code, 401)

        # Register new student
        reg = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Priya Nair",
                "email": "priya@edumate.test",
                "password": "password123",
                "college": "NIT",
                "major": "CS",
            },
        )
        self.assertEqual(reg.status_code, 201)

        # All authenticated pages load 200
        for path in [
            "/dashboard",
            "/doubt-solver",
            "/personal-tutor",
            "/code-debugger",
            "/quiz-generator",
            "/notes-generator",
            "/pdf-assistant",
            "/study-planner",
            "/progress",
            "/chat-history",
            "/profile",
        ]:
            with self.client.get(path) as resp:
                self.assertEqual(resp.status_code, 200, f"Failed loading {path}")

        # Logout & login again
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        login = self.client.post(
            "/api/auth/login",
            json={"email": "priya@edumate.test", "password": "password123"},
        )
        self.assertEqual(login.status_code, 200)

    def test_02_profile_preferences_and_goals(self):
        self._login_demo()
        res = self.client.put(
            "/api/profile",
            json={
                "full_name": "Alex Rivera",
                "college": "NIT",
                "major": "Computer Science",
                "semester": "6th Semester",
                "daily_study_goal": 4.0,
                "learning_level": "Advanced",
                "learning_goals": "Master Distributed Systems",
                "preferred_subjects": ["Operating Systems", "Python Programming"],
                "reminders_enabled": True,
                "bio": "Focused on systems and AI.",
            },
        )
        self.assertEqual(res.status_code, 200)
        u = res.get_json()["user"]
        self.assertEqual(u["learning_level"], "Advanced")
        self.assertEqual(u["preferred_subjects"], ["Operating Systems", "Python Programming"])
        self.assertEqual(u["learning_goals"], "Master Distributed Systems")

    def test_03_doubt_solver_and_chat_history(self):
        self._login_demo()
        ask = self.client.post(
            "/api/doubts/ask",
            json={
                "subject": "Data Structures & Algorithms",
                "difficulty_level": "Beginner Intuition",
                "question": "Explain Big-O notation with a simple example.",
            },
        )
        self.assertEqual(ask.status_code, 201)
        data = ask.get_json()
        conv_id = data["conversation_id"]
        self.assertTrue(conv_id)
        self.assertIn("steps", data["answer"])

        # Follow-up in same thread
        followup = self.client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"message": "Can you give one more example for O(log n)?"},
        )
        self.assertEqual(followup.status_code, 201)

        # Search conversation history
        search = self.client.get("/api/conversations?mode=doubt&q=Big-O")
        self.assertEqual(search.status_code, 200)
        convs = search.get_json()["conversations"]
        self.assertTrue(any(c["id"] == conv_id for c in convs))

        # Reopen thread
        detail = self.client.get(f"/api/conversations/{conv_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.get_json()["messages"]), 4)

        # Delete thread
        self.assertEqual(self.client.delete(f"/api/conversations/{conv_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/conversations/{conv_id}").status_code, 404)

    def test_04_code_debugger(self):
        self._login_demo()
        res = self.client.post(
            "/api/debugger/analyze",
            json={
                "language": "Python",
                "code": "def add(a, b):\n    return a - b\nprint(add(2, 3))",
                "error_message": "Returns -1 instead of 5",
            },
        )
        self.assertEqual(res.status_code, 201)
        body = res.get_json()
        self.assertIn("corrected_code", body["analysis"])
        self.assertTrue(len(body["analysis"]["line_by_line"]) >= 2)

        hist = self.client.get("/api/debugger/history")
        self.assertEqual(hist.status_code, 200)
        self.assertTrue(any(h["id"] == body["id"] for h in hist.get_json()["history"]))

        self.assertEqual(self.client.delete(f"/api/debugger/history/{body['id']}").status_code, 200)

    def test_05_personal_tutor(self):
        self._login_demo()
        ctx = self.client.get("/api/tutor/context")
        self.assertEqual(ctx.status_code, 200)
        self.assertIn("average_score", ctx.get_json()["profile"])

        chat = self.client.post(
            "/api/tutor/chat",
            json={
                "subject": "Operating Systems",
                "learning_level": "Beginner",
                "message": "Teach me virtual memory paging simply.",
            },
        )
        self.assertEqual(chat.status_code, 201)
        reply = chat.get_json()["assistant_message"]["structured"]
        self.assertIn("practical_examples", reply)
        self.assertIn("learning_suggestions", reply)

    def test_06_quiz_mcq_short_answer_and_mixed(self):
        self._login_demo()
        # Mixed quiz
        gen = self.client.post(
            "/api/quizzes/generate",
            json={
                "subject": "Operating Systems",
                "topic": "Deadlocks",
                "difficulty": "Medium",
                "quiz_type": "Mixed",
                "num_questions": 4,
            },
        )
        self.assertEqual(gen.status_code, 201)
        quiz = gen.get_json()
        self.assertEqual(len(quiz["questions"]), 4)
        # Ensure answers are stripped from client payload
        for q in quiz["questions"]:
            self.assertNotIn("correct_index", q)
            self.assertNotIn("model_answer", q)

        submitted = [
            0 if q["question_type"] == "mcq" else "Deadlock occurs when mutual exclusion, hold and wait, no preemption, and circular wait hold."
            for q in quiz["questions"]
        ]
        sub = self.client.post(
            f"/api/quizzes/{quiz['quiz_id']}/submit",
            json={"answers": submitted, "time_taken_seconds": 95},
        )
        self.assertEqual(sub.status_code, 200)
        sub_json = sub.get_json()
        self.assertEqual(sub_json["total_questions"], 4)
        self.assertIn("breakdown", sub_json)

    def test_07_pdf_assistant_notes_and_quiz_from_pdf(self):
        self._login_demo()
        pdf_bytes = _make_sample_pdf_bytes(
            [
                "Chapter 1: Binary Search Trees maintain sorted keys with left smaller and right larger.",
                "Chapter 2: AVL Trees balance subtree heights to guarantee O(log n) lookup time.",
            ]
        )
        up = self.client.post(
            "/api/pdfs/upload",
            data={"file": (io.BytesIO(pdf_bytes), "algorithms_notes.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 201)
        pdf_id = up.get_json()["pdf"]["id"]
        self.assertEqual(up.get_json()["pdf"]["page_count"], 2)

        # Ask PDF question
        qa = self.client.post(
            f"/api/pdfs/{pdf_id}/ask",
            json={"question": "How do AVL trees guarantee O(log n) lookup?"},
        )
        self.assertEqual(qa.status_code, 201)
        self.assertTrue(len(qa.get_json()["answer"]["page_references"]) >= 1)

        # Generate Smart Notes from PDF
        notes_res = self.client.post(
            "/api/notes/generate",
            json={"subject": "Algorithms", "pdf_id": pdf_id},
        )
        self.assertEqual(notes_res.status_code, 201)
        note_id = notes_res.get_json()["note"]["id"]

        # Download notes as Markdown
        dl = self.client.get(f"/api/notes/{note_id}/download?format=md")
        self.assertEqual(dl.status_code, 200)
        self.assertIn(b"## Summary", dl.data)

        # Generate Quiz from PDF
        pdf_quiz = self.client.post(
            "/api/quizzes/generate",
            json={"pdf_id": pdf_id, "difficulty": "Easy", "num_questions": 3},
        )
        self.assertEqual(pdf_quiz.status_code, 201)

        # Delete PDF & Note
        self.assertEqual(self.client.delete(f"/api/notes/{note_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/pdfs/{pdf_id}").status_code, 200)

    def test_08_study_planner_reminders_and_analytics(self):
        self._login_demo()
        plan_res = self.client.post(
            "/api/planner/generate",
            json={
                "subjects": [{"subject": "DBMS", "topic": "BCNF"}],
                "hours_per_day": 2.0,
                "plan_days": 3,
                "preferred_time": "Morning",
            },
        )
        self.assertEqual(plan_res.status_code, 201)
        plan = plan_res.get_json()["plan"]
        self.assertTrue(len(plan["tasks"]) >= 3)
        first_task = plan["tasks"][0]
        self.assertTrue(first_task["due_date"])
        self.assertEqual(first_task["reminder_time"], "09:00")

        # Toggle task completion & reminder
        patch_res = self.client.patch(
            f"/api/planner/tasks/{first_task['id']}",
            json={"completed": True, "reminder_enabled": False},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertTrue(patch_res.get_json()["completed"])

        # Dashboard & Progress Analytics
        dash = self.client.get("/api/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("reminders", dash.get_json())

        prog = self.client.get("/api/progress")
        self.assertEqual(prog.status_code, 200)
        self.assertIn("completed_topics", prog.get_json())

    def test_09_user_isolation(self):
        # User A creates a note
        c1 = app.test_client()
        self._login_demo(c1)
        note_res = c1.post(
            "/api/notes/generate",
            json={
                "subject": "Physics",
                "content": "Newton's second law states that force equals mass times acceleration across inertial reference frames.",
            },
        )
        self.assertEqual(note_res.status_code, 201)
        note_id = note_res.get_json()["note"]["id"]

        # User B registers and tries to delete/download User A's note
        c2 = app.test_client()
        c2.post(
            "/api/auth/register",
            json={"full_name": "Other Student", "email": "other@edumate.test", "password": "password123"},
        )
        self.assertEqual(c2.get(f"/api/notes/{note_id}/download").status_code, 404)
        self.assertEqual(c2.delete(f"/api/notes/{note_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
