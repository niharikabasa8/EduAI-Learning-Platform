"""
Database configuration, schema initialization, and seed utilities for EduMate AI.
Uses SQLite3 with row factory enabled and foreign key constraints enforced.
"""

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "database", "edumate.db")


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_db_connection() -> sqlite3.Connection:
    """Create and return a configured SQLite database connection."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Safely add a column to an existing SQLite table if it does not exist."""
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")


def _migrate_legacy_doubts(conn: sqlite3.Connection) -> None:
    """Migrate flat doubt_history rows into chat_conversations/chat_messages once per user."""
    users_with_doubts = conn.execute(
        "SELECT DISTINCT user_id FROM doubt_history"
    ).fetchall()
    for row in users_with_doubts:
        uid = row["user_id"]
        has_conv = conn.execute(
            "SELECT 1 FROM chat_conversations WHERE user_id = ? LIMIT 1",
            (uid,),
        ).fetchone()
        if has_conv:
            continue

        legacy_rows = conn.execute(
            """
            SELECT id, subject, difficulty_level, question, answer_json, is_demo, created_at
            FROM doubt_history
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (uid,),
        ).fetchall()
        for d in legacy_rows:
            title = (d["question"] or "Academic Doubt").strip()
            if len(title) > 64:
                title = title[:61] + "..."
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO chat_conversations (user_id, mode, title, subject, level, created_at, updated_at)
                VALUES (?, 'doubt', ?, ?, ?, ?, ?)
                """,
                (
                    uid,
                    title,
                    d["subject"] or "General",
                    d["difficulty_level"] or "Step-by-Step",
                    d["created_at"],
                    d["created_at"],
                ),
            )
            conv_id = cur.lastrowid
            cur.execute(
                """
                INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
                VALUES (?, ?, 'user', ?, '{}', ?, ?)
                """,
                (conv_id, uid, d["question"], d["is_demo"], d["created_at"]),
            )
            try:
                ans_obj = json.loads(d["answer_json"] or "{}")
            except json.JSONDecodeError:
                ans_obj = {"summary": str(d["answer_json"] or "")}
            cur.execute(
                """
                INSERT INTO chat_messages (conversation_id, user_id, role, content_text, structured_json, is_demo, created_at)
                VALUES (?, ?, 'assistant', ?, ?, ?, ?)
                """,
                (
                    conv_id,
                    uid,
                    ans_obj.get("summary") or "Explanation generated.",
                    json.dumps(ans_obj),
                    d["is_demo"],
                    d["created_at"],
                ),
            )


def init_db() -> None:
    """Initialize all required SQLite tables, run safe migrations, and seed demo data."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                college TEXT DEFAULT '',
                major TEXT DEFAULT '',
                semester TEXT DEFAULT '',
                daily_study_goal REAL DEFAULT 3.0,
                bio TEXT DEFAULT '',
                preferred_subjects_json TEXT DEFAULT '[]',
                learning_goals TEXT DEFAULT '',
                learning_level TEXT DEFAULT 'Intermediate',
                reminders_enabled INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS quizzes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL DEFAULT 'Medium',
                quiz_type TEXT NOT NULL DEFAULT 'MCQ',
                source_pdf_id INTEGER,
                questions_json TEXT NOT NULL,
                total_questions INTEGER NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS quiz_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                topic TEXT NOT NULL,
                score INTEGER NOT NULL,
                total_questions INTEGER NOT NULL,
                percentage REAL NOT NULL,
                answers_json TEXT NOT NULL,
                time_taken_seconds INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (quiz_id) REFERENCES quizzes (id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS study_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                subjects_json TEXT NOT NULL,
                hours_per_day REAL NOT NULL,
                plan_days INTEGER NOT NULL,
                summary TEXT DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS study_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                day_number INTEGER NOT NULL,
                day_label TEXT NOT NULL,
                subject TEXT NOT NULL,
                topic TEXT NOT NULL,
                task_title TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL DEFAULT 45,
                priority TEXT NOT NULL DEFAULT 'Medium',
                due_date TEXT DEFAULT '',
                reminder_time TEXT DEFAULT '',
                reminder_enabled INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (plan_id) REFERENCES study_plans (id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS doubt_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL DEFAULT 'General',
                difficulty_level TEXT NOT NULL DEFAULT 'Step-by-Step',
                question TEXT NOT NULL,
                answer_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                mode TEXT NOT NULL DEFAULT 'doubt',
                title TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT 'General',
                level TEXT NOT NULL DEFAULT 'Step-by-Step',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content_text TEXT NOT NULL,
                structured_json TEXT DEFAULT '{}',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES chat_conversations (id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS code_debug_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                language TEXT NOT NULL,
                title TEXT NOT NULL,
                original_code TEXT NOT NULL,
                error_message TEXT DEFAULT '',
                analysis_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS study_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT 'General',
                source_type TEXT NOT NULL DEFAULT 'text',
                source_pdf_id INTEGER,
                source_excerpt TEXT DEFAULT '',
                notes_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS pdf_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                summary_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS pdf_pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_id INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                text_content TEXT NOT NULL,
                FOREIGN KEY (pdf_id) REFERENCES pdf_documents (id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS pdf_qa_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                question TEXT NOT NULL,
                answer_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (pdf_id) REFERENCES pdf_documents (id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        # Safe column migrations for existing databases
        _ensure_column(conn, "users", "preferred_subjects_json", "TEXT DEFAULT '[]'")
        _ensure_column(conn, "users", "learning_goals", "TEXT DEFAULT ''")
        _ensure_column(conn, "users", "learning_level", "TEXT DEFAULT 'Intermediate'")
        _ensure_column(conn, "users", "reminders_enabled", "INTEGER DEFAULT 1")

        _ensure_column(conn, "quizzes", "quiz_type", "TEXT NOT NULL DEFAULT 'MCQ'")
        _ensure_column(conn, "quizzes", "source_pdf_id", "INTEGER")

        _ensure_column(conn, "study_tasks", "due_date", "TEXT DEFAULT ''")
        _ensure_column(conn, "study_tasks", "reminder_time", "TEXT DEFAULT ''")
        _ensure_column(conn, "study_tasks", "reminder_enabled", "INTEGER NOT NULL DEFAULT 0")

        conn.commit()
        seed_demo_user(conn)
        _migrate_legacy_doubts(conn)
        conn.commit()
    finally:
        conn.close()


def seed_demo_user(conn: sqlite3.Connection) -> None:
    """
    Create a pre-populated demo student account (alex@edumate.edu / demo1234)
    so reviewers and hackathon judges can immediately explore rich analytics.
    """
    existing = conn.execute(
        "SELECT id, preferred_subjects_json, learning_goals FROM users WHERE email = ?",
        ("alex@edumate.edu",),
    ).fetchone()
    if existing:
        if not existing["preferred_subjects_json"] or existing["preferred_subjects_json"] == "[]":
            conn.execute(
                """
                UPDATE users
                SET preferred_subjects_json = ?, learning_goals = ?, learning_level = ?
                WHERE id = ? AND (preferred_subjects_json IS NULL OR preferred_subjects_json = '[]')
                """,
                (
                    json.dumps([
                        "Data Structures & Algorithms",
                        "Operating Systems",
                        "Database Management Systems",
                        "Probability & Statistics",
                    ]),
                    "Master systems & algorithms for 5th-semester midterms and technical interviews.",
                    "Intermediate",
                    existing["id"],
                ),
            )
            conn.commit()
        return

    now = datetime.now(timezone.utc)
    created_ts = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO users (
            full_name, email, password_hash, college, major, semester,
            daily_study_goal, bio, preferred_subjects_json, learning_goals, learning_level, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "Alex Rivera",
            "alex@edumate.edu",
            generate_password_hash("demo1234"),
            "National Institute of Technology",
            "Computer Science & AI",
            "5th Semester",
            3.5,
            "Junior CS student preparing for systems, algorithms, and machine learning midterms.",
            json.dumps([
                "Data Structures & Algorithms",
                "Operating Systems",
                "Database Management Systems",
                "Probability & Statistics",
            ]),
            "Master systems & algorithms for 5th-semester midterms and technical interviews.",
            "Intermediate",
            created_ts,
        ),
    )
    user_id = cursor.lastrowid

    # Seed 4 historical quizzes + results across multiple subjects
    sample_quizzes = [
        {
            "days_ago": 5,
            "subject": "Data Structures & Algorithms",
            "topic": "Binary Search Trees & AVL",
            "difficulty": "Medium",
            "score": 4,
            "time_taken": 210,
            "questions": [
                {
                    "question": "What is the worst-case time complexity of searching in a balanced AVL tree with n nodes?",
                    "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"],
                    "correct_index": 1,
                    "explanation": "An AVL tree maintains strict height balance of O(log n), guaranteeing O(log n) worst-case search.",
                },
                {
                    "question": "Which traversal of a Binary Search Tree yields elements in non-decreasing sorted order?",
                    "options": ["Pre-order", "In-order", "Post-order", "Level-order"],
                    "correct_index": 1,
                    "explanation": "In-order traversal visits Left -> Root -> Right, producing sorted values in a BST.",
                },
                {
                    "question": "What is the maximum allowed balance factor magnitude in an AVL tree?",
                    "options": ["0", "1", "2", "log n"],
                    "correct_index": 1,
                    "explanation": "Every node in an AVL tree must have a balance factor of -1, 0, or +1.",
                },
                {
                    "question": "Which rotation fixes a Left-Right (LR) imbalance in an AVL tree?",
                    "options": [
                        "Single Left Rotation",
                        "Single Right Rotation",
                        "Left Rotation on left child, then Right Rotation on root",
                        "Right Rotation on right child, then Left Rotation on root",
                    ],
                    "correct_index": 2,
                    "explanation": "An LR imbalance requires a double rotation: first left on the left child, then right on the unbalanced ancestor.",
                },
                {
                    "question": "Deleting a node with two children in a BST typically replaces it with:",
                    "options": [
                        "The tree root",
                        "Any leaf node",
                        "Its in-order successor or predecessor",
                        "Its left child directly",
                    ],
                    "correct_index": 2,
                    "explanation": "Replacing with the in-order successor (minimum of right subtree) or predecessor preserves BST ordering.",
                },
            ],
            "user_answers": [1, 1, 1, 0, 2],
        },
        {
            "days_ago": 3,
            "subject": "Operating Systems",
            "topic": "Virtual Memory & Paging",
            "difficulty": "Hard",
            "score": 3,
            "time_taken": 265,
            "questions": [
                {
                    "question": "What hardware component translates virtual page numbers to physical frame numbers quickly?",
                    "options": ["ALU", "TLB (Translation Lookaside Buffer)", "DMA Controller", "Program Counter"],
                    "correct_index": 1,
                    "explanation": "The TLB caches recent page table translations to speed up virtual-to-physical address lookup.",
                },
                {
                    "question": "Thrashing occurs in a virtual memory system primarily when:",
                    "options": [
                        "CPU clock speed is too high",
                        "Processes spend more time paging than executing",
                        "Disk fragmentation reaches 10%",
                        "All pages fit inside the L1 cache",
                    ],
                    "correct_index": 1,
                    "explanation": "When the working set exceeds available physical frames, constant page faults cause thrashing.",
                },
                {
                    "question": "Which page replacement algorithm suffers from Belady's Anomaly?",
                    "options": ["LRU", "Optimal", "FIFO", "Clock"],
                    "correct_index": 2,
                    "explanation": "FIFO can paradoxically incur more page faults when allocated more frames (Belady's Anomaly).",
                },
                {
                    "question": "A page fault interrupt is triggered when:",
                    "options": [
                        "A page's valid/present bit in the page table is 0",
                        "The CPU executes a branch instruction",
                        "A file finishes writing to disk",
                        "Two processes share read-only memory",
                    ],
                    "correct_index": 0,
                    "explanation": "If the page table entry marks the page as not present in RAM, the MMU raises a page fault.",
                },
                {
                    "question": "Which bit in a page table entry indicates that a page has been modified in memory?",
                    "options": ["Reference bit", "Dirty bit", "Protection bit", "Valid bit"],
                    "correct_index": 1,
                    "explanation": "The dirty (modified) bit tells the OS whether the page must be written back to disk upon eviction.",
                },
            ],
            "user_answers": [1, 1, 0, 0, 2],
        },
        {
            "days_ago": 2,
            "subject": "Probability & Statistics",
            "topic": "Bayes Theorem & Conditional Probability",
            "difficulty": "Medium",
            "score": 5,
            "time_taken": 185,
            "questions": [
                {
                    "question": "In Bayes' Theorem, P(A|B) represents:",
                    "options": [
                        "Prior probability of A",
                        "Posterior probability of A given B",
                        "Marginal likelihood of B",
                        "Joint probability of A and B",
                    ],
                    "correct_index": 1,
                    "explanation": "P(A|B) is the updated (posterior) belief in event A after observing evidence B.",
                },
                {
                    "question": "If events A and B are independent, what does P(A|B) equal?",
                    "options": ["0", "P(B)", "P(A)", "P(A) + P(B)"],
                    "correct_index": 2,
                    "explanation": "Independence means knowing B occurred gives no information about A, so P(A|B) = P(A).",
                },
                {
                    "question": "Which denominator term normalizes the posterior in Bayes' Theorem?",
                    "options": ["P(A)", "P(B|A)", "P(B)", "1 - P(A)"],
                    "correct_index": 2,
                    "explanation": "P(B) is the total probability of the evidence, ensuring the posterior sums/integrates to 1.",
                },
                {
                    "question": "If P(A) = 0.2, P(B|A) = 0.8, and P(B) = 0.4, what is P(A|B)?",
                    "options": ["0.1", "0.4", "0.6", "0.8"],
                    "correct_index": 1,
                    "explanation": "P(A|B) = (0.8 * 0.2) / 0.4 = 0.16 / 0.4 = 0.4.",
                },
                {
                    "question": "In medical testing, the base rate fallacy occurs when someone ignores:",
                    "options": [
                        "Test sensitivity",
                        "Prior prevalence of the disease",
                        "Sample size",
                        "Standard deviation",
                    ],
                    "correct_index": 1,
                    "explanation": "Ignoring low prior prevalence leads to overestimating the probability of disease after a positive test.",
                },
            ],
            "user_answers": [1, 2, 2, 1, 1],
        },
        {
            "days_ago": 1,
            "subject": "Database Management Systems",
            "topic": "Normalization & BCNF",
            "difficulty": "Medium",
            "score": 2,
            "time_taken": 195,
            "questions": [
                {
                    "question": "A relation is in Second Normal Form (2NF) if it is in 1NF and has no:",
                    "options": [
                        "Transitive dependencies",
                        "Partial dependencies on a composite key",
                        "Multivalued dependencies",
                        "Foreign keys",
                    ],
                    "correct_index": 1,
                    "explanation": "2NF eliminates partial dependencies where a non-prime attribute depends on part of a candidate key.",
                },
                {
                    "question": "Which normal form eliminates transitive dependencies of non-prime attributes on candidate keys?",
                    "options": ["1NF", "2NF", "3NF", "4NF"],
                    "correct_index": 2,
                    "explanation": "3NF removes transitive functional dependencies A -> B -> C where B is non-prime.",
                },
                {
                    "question": "In BCNF, for every non-trivial functional dependency X -> Y:",
                    "options": [
                        "Y must be a prime attribute",
                        "X must be a superkey",
                        "X must be a single attribute",
                        "Y must contain X",
                    ],
                    "correct_index": 1,
                    "explanation": "Boyce-Codd Normal Form requires the determinant X of every non-trivial FD to be a superkey.",
                },
                {
                    "question": "Lossless-join decomposition ensures that:",
                    "options": [
                        "No null values appear",
                        "Joining decomposed tables recovers the exact original relation without spurious tuples",
                        "Queries run in O(1) time",
                        "All foreign keys are removed",
                    ],
                    "correct_index": 1,
                    "explanation": "Lossless decomposition guarantees no information is lost or fabricated upon natural join.",
                },
            ],
            "user_answers": [1, 0, 1, 0],
        },
    ]

    for q in sample_quizzes:
        ts = (now - timedelta(days=q["days_ago"])).strftime("%Y-%m-%dT%H:%M:%SZ")
        total_q = len(q["questions"])
        cursor.execute(
            """
            INSERT INTO quizzes (user_id, subject, topic, difficulty, questions_json, total_questions, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                user_id,
                q["subject"],
                q["topic"],
                q["difficulty"],
                json.dumps(q["questions"]),
                total_q,
                ts,
            ),
        )
        quiz_id = cursor.lastrowid
        pct = round((q["score"] / total_q) * 100, 1)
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
                user_id,
                q["subject"],
                q["topic"],
                q["score"],
                total_q,
                pct,
                json.dumps(q["user_answers"]),
                q["time_taken"],
                ts,
            ),
        )

    # Seed 1 weekly study plan with tasks
    plan_ts = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    subjects_meta = [
        {"subject": "Database Management Systems", "topic": "Normalization & Transactions"},
        {"subject": "Operating Systems", "topic": "Virtual Memory & Deadlocks"},
        {"subject": "Data Structures & Algorithms", "topic": "Dynamic Programming & Graphs"},
    ]
    cursor.execute(
        """
        INSERT INTO study_plans (user_id, title, subjects_json, hours_per_day, plan_days, summary, is_demo, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (
            user_id,
            "Midterm Prep Sprint — Week 1",
            json.dumps(subjects_meta),
            3.0,
            5,
            "Balanced 5-day study roadmap prioritizing DBMS normalization and OS paging alongside daily DSA problem solving.",
            plan_ts,
        ),
    )
    plan_id = cursor.lastrowid

    sample_tasks = [
        (1, "Day 1 - Mon", "Database Management Systems", "Normalization (1NF to BCNF)", "Review functional dependencies & solve 5 BCNF decomposition problems", 60, "High", 1),
        (1, "Day 1 - Mon", "Data Structures & Algorithms", "Graph Traversals", "Implement BFS & DFS shortest path variations", 50, "Medium", 1),
        (2, "Day 2 - Tue", "Operating Systems", "Virtual Memory & Paging", "Trace FIFO, LRU, and Optimal page replacement on sample reference strings", 60, "High", 1),
        (2, "Day 2 - Tue", "Database Management Systems", "ACID & Serializability", "Draw precedence graphs for 4 transaction schedules", 45, "Medium", 1),
        (3, "Day 3 - Wed", "Data Structures & Algorithms", "Dynamic Programming", "Solve Knapsack, LIS, and Coin Change with memoization + tabulation", 75, "High", 0),
        (3, "Day 3 - Wed", "Operating Systems", "Deadlocks & Banker's Algorithm", "Practice resource allocation graph safety checks", 45, "Medium", 0),
        (4, "Day 4 - Thu", "Database Management Systems", "Indexing & B+ Trees", "Trace B+ Tree insertion and split operations", 60, "High", 0),
        (5, "Day 5 - Fri", "All Subjects", "Mock Quiz & Weak Topic Review", "Take a timed 10-question mixed quiz and review mistakes", 60, "High", 0),
    ]

    for day_num, day_lbl, subj, topic, title, mins, prio, done in sample_tasks:
        comp_at = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ") if done else None
        cursor.execute(
            """
            INSERT INTO study_tasks (
                plan_id, user_id, day_number, day_label, subject, topic,
                task_title, duration_minutes, priority, completed, completed_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (plan_id, user_id, day_num, day_lbl, subj, topic, title, mins, prio, done, comp_at, plan_ts),
        )

    # Seed 1 sample doubt history item
    sample_doubt_answer = {
        "summary": "Belady's Anomaly happens when increasing the number of physical memory frames causes FIFO page replacement to produce MORE page faults instead of fewer.",
        "explanation": "Intuitively, you expect more RAM frames to always reduce page faults. However, FIFO evicts the oldest loaded page regardless of how frequently it is used. Depending on the reference string, a larger frame capacity can shift eviction timing unfavorably so a page needed immediately gets evicted just before its next access.",
        "steps": [
            "Consider the reference string: 1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5.",
            "Simulate FIFO with 3 frames: count total page faults (9 faults).",
            "Simulate FIFO with 4 frames on the exact same string: count total page faults (10 faults).",
            "Notice that stack-based algorithms like LRU and Optimal never exhibit Belady's Anomaly because the set of pages in k frames is always a subset of pages in k+1 frames."
        ],
        "key_takeaways": [
            "FIFO is NOT a stack algorithm, so it lacks the inclusion property.",
            "LRU and Optimal satisfy the inclusion property and are immune to Belady's Anomaly.",
            "Classic exam reference string: 1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5."
        ],
        "follow_up_question": "Would you like me to trace all 12 steps of the 3-frame vs 4-frame table for you?"
    }
    cursor.execute(
        """
        INSERT INTO doubt_history (user_id, subject, difficulty_level, question, answer_json, is_demo, created_at)
        VALUES (?, ?, ?, ?, ?, 1, ?)
        """,
        (
            user_id,
            "Operating Systems",
            "Step-by-Step",
            "Why does Belady's Anomaly happen in FIFO page replacement, and why doesn't it happen in LRU?",
            json.dumps(sample_doubt_answer),
            (now - timedelta(hours=14)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )

    conn.commit()
