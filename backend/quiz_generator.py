"""
AI Quiz Generator and Evaluator module for EduMate AI.
Generates 4-option MCQs, Short-Answer questions, or Mixed quizzes via configured LLM
or Safe Demo Mode, normalizes payloads, and evaluates student submissions on the server.
"""

import re
from typing import Any, Dict, List
from backend.ai_assistant import call_llm_json


SYSTEM_PROMPT = """You are EduMate AI, an academic assessment designer for college students.
Generate rigorous, unambiguous assessment questions tailored to the requested question type:
- For "mcq": provide 4 distinct options and integer correct_index (0-3).
- For "short_answer": provide model_answer (concise 1-3 sentence ideal answer) and key_points (2-4 essential concepts).
Return ONLY a valid JSON object matching this schema:
{
  "questions": [
    {
      "question_type": "mcq",
      "question": "Clear question stem",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_index": 0,
      "explanation": "Concise explanation of why the correct option is right and others are wrong"
    },
    {
      "question_type": "short_answer",
      "question": "Clear open-ended short-answer question",
      "model_answer": "Concise ideal answer covering the core reasoning",
      "key_points": ["Key point 1", "Key point 2"],
      "explanation": "Why these key points matter for full credit"
    }
  ]
}"""


SHORT_ANSWER_GRADE_PROMPT = """You are EduMate AI, an encouraging academic grader.
Evaluate the student's short answers against each question's model answer and key points.
Return ONLY valid JSON matching:
{
  "grades": [
    {
      "index": 0,
      "is_correct": true,
      "score_ratio": 1.0,
      "feedback": "1-2 sentences praising what was accurate or explaining what was missed"
    }
  ]
}
score_ratio must be 0.0, 0.5, or 1.0 (where >= 0.7 counts as is_correct=true)."""


def _build_demo_questions(
    subject: str, topic: str, difficulty: str, num_questions: int
) -> List[Dict[str, Any]]:
    """
    Build realistic, topic-aware MCQs for Safe Demo Mode so the quiz workflow
    can be tested end-to-end even without an external API key.
    """
    subj = subject.strip() or "Computer Science"
    top = topic.strip() or "Core Concepts"
    combined = f"{subj} {top}".lower()

    curated_bank: List[Dict[str, Any]] = []

    if any(k in combined for k in ["data structure", "algorithm", "dsa", "tree", "graph", "sort", "dp"]):
        curated_bank = [
            {
                "question": f"In {top}, which data structure enables Breadth-First Search (BFS) level-order traversal?",
                "options": ["Stack (LIFO)", "Queue (FIFO)", "Priority Heap", "Disjoint Set"],
                "correct_index": 1,
                "explanation": "BFS explores vertices layer by layer in discovery order, which requires a FIFO Queue.",
            },
            {
                "question": f"What is the tight worst-case time complexity of Merge Sort on an array of n elements?",
                "options": ["O(n)", "O(n log n)", "O(n²)", "O(log n)"],
                "correct_index": 1,
                "explanation": "Merge Sort divides the array into log n levels and merges n elements at each level, yielding O(n log n).",
            },
            {
                "question": "Which property must a problem satisfy to benefit from Dynamic Programming?",
                "options": [
                    "Greedy choice property only",
                    "Optimal substructure and overlapping subproblems",
                    "Strictly linear recurrence",
                    "Random pivot selection",
                ],
                "correct_index": 1,
                "explanation": "Dynamic Programming caches solutions to overlapping subproblems and combines optimal subproblem solutions.",
            },
            {
                "question": "Which hash table collision resolution technique stores colliding elements in linked buckets?",
                "options": ["Linear Probing", "Quadratic Probing", "Separate Chaining", "Double Hashing"],
                "correct_index": 2,
                "explanation": "Separate chaining attaches a bucket (such as a linked list or dynamic array) to each hash slot.",
            },
            {
                "question": "Dijkstra's shortest path algorithm fails to guarantee optimality when a graph contains:",
                "options": ["Directed cycles", "Disconnected components", "Negative edge weights", "Equal edge weights"],
                "correct_index": 2,
                "explanation": "Dijkstra assumes path costs never decrease when extending an edge, which breaks with negative weights.",
            },
        ]
    elif any(k in combined for k in ["operating system", "os", "memory", "cpu", "thread", "deadlock", "process"]):
        curated_bank = [
            {
                "question": "Which four Coffman conditions must hold simultaneously for a deadlock to occur?",
                "options": [
                    "Mutual exclusion, hold & wait, no preemption, circular wait",
                    "Paging, thrashing, starvation, preemption",
                    "Race condition, semaphore, mutex, deadlock",
                    "Spooling, caching, buffering, scheduling",
                ],
                "correct_index": 0,
                "explanation": "Breaking any one of the four Coffman conditions prevents deadlocks from occurring.",
            },
            {
                "question": "What do threads within the same process share by default?",
                "options": [
                    "CPU registers and stack pointer",
                    "Address space (heap, code, global data) and open files",
                    "Thread-local stack frames",
                    "Instruction pointer state",
                ],
                "correct_index": 1,
                "explanation": "Threads share process code, heap, and file descriptors while keeping private stacks and registers.",
            },
            {
                "question": "Which CPU scheduling algorithm minimizes average waiting time for a known batch of jobs?",
                "options": [
                    "First-Come First-Served (FCFS)",
                    "Shortest Job First (SJF)",
                    "Round Robin with tiny quantum",
                    "Priority Inversion",
                ],
                "correct_index": 1,
                "explanation": "SJF is provably optimal for minimizing average waiting time when burst times are known.",
            },
            {
                "question": "A context switch between two different processes typically requires:",
                "options": [
                    "Recompiling the kernel",
                    "Saving PCB state and flushing/switching page table mappings",
                    "Formatting virtual memory",
                    "Disabling all I/O interrupts permanently",
                ],
                "correct_index": 1,
                "explanation": "Switching processes saves the Process Control Block (registers, PC) and updates memory mappings.",
            },
            {
                "question": "In synchronization, what does a binary semaphore initialized to 1 enforce?",
                "options": ["Deadlock detection", "Mutual exclusion", "Virtual paging", "Demand loading"],
                "correct_index": 1,
                "explanation": "A binary semaphore starting at 1 acts as a lock ensuring only one thread enters the critical section.",
            },
        ]
    elif any(k in combined for k in ["machine learning", "ai", "neural", "regression", "classification", "deep learning"]):
        curated_bank = [
            {
                "question": "What is the primary purpose of regularization (L1 or L2) when training a model?",
                "options": [
                    "Increase training data size",
                    "Penalize large weights to reduce overfitting",
                    "Eliminate the need for a loss function",
                    "Convert regression into clustering",
                ],
                "correct_index": 1,
                "explanation": "Regularization constrains model complexity by penalizing weight magnitudes, improving generalization.",
            },
            {
                "question": "In gradient descent, setting the learning rate too high usually causes:",
                "options": [
                    "Guaranteed instant global minimum",
                    "Overshooting and divergence of the loss",
                    "Zero gradient updates",
                    "Automatic feature scaling",
                ],
                "correct_index": 1,
                "explanation": "Large steps overshoot the valley of the loss surface, causing oscillation or divergence.",
            },
            {
                "question": "Which metric is best suited for evaluating a binary classifier on a highly imbalanced dataset?",
                "options": ["Raw Accuracy alone", "Precision-Recall / F1-Score", "Mean Squared Error", "R² Score"],
                "correct_index": 1,
                "explanation": "Accuracy can look artificially high on imbalanced classes; F1-score balances precision and recall.",
            },
            {
                "question": "Why do deep neural networks use non-linear activation functions such as ReLU?",
                "options": [
                    "To make weights positive",
                    "To allow stacking layers to learn non-linear decision boundaries",
                    "To reduce dataset size",
                    "To remove bias terms",
                ],
                "correct_index": 1,
                "explanation": "Without non-linear activations, any stack of linear layers collapses into a single linear transformation.",
            },
            {
                "question": "Cross-validation helps estimate:",
                "options": [
                    "Hardware GPU memory bandwidth",
                    "Out-of-sample generalization performance",
                    "SQL query execution time",
                    "Label noise percentage directly",
                ],
                "correct_index": 1,
                "explanation": "Rotating validation folds measures how well the model generalizes to unseen data.",
            },
        ]

    # Dynamic topic-specific supplemental questions to satisfy any subject/topic & requested count
    dynamic_templates = [
        {
            "question": f"[{difficulty}] When analyzing {top} in {subj}, what is the most reliable first step before solving a complex problem?",
            "options": [
                f"Identify governing definitions, constraints, and boundary conditions of {top}",
                "Guess numerical values without checking assumptions",
                "Ignore edge cases and special inputs",
                "Apply an unrelated formula from memory",
            ],
            "correct_index": 0,
            "explanation": f"Clarifying definitions, constraints, and boundary cases prevents conceptual errors in {top}.",
        },
        {
            "question": f"Which study strategy produces the strongest long-term retention for {top}?",
            "options": [
                "Passive re-reading of highlighted notes once before the exam",
                "Active recall combined with spaced practice problems",
                "Memorizing solutions word-for-word without understanding steps",
                "Skipping foundational examples",
            ],
            "correct_index": 1,
            "explanation": "Cognitive science shows active recall and spaced repetition outperform passive review.",
        },
        {
            "question": f"If a solution method in {top} produces an unexpected result on a small test case, what should you inspect first?",
            "options": [
                "Core assumptions, units/types, and intermediate transformations",
                "Only the final formatting of the answer",
                "Assume the test case itself is invalid without checking",
                "Rewrite the entire textbook chapter",
            ],
            "correct_index": 0,
            "explanation": "Tracing intermediate states on a small test case quickly exposes flawed assumptions or sign/index errors.",
        },
        {
            "question": f"In {subj}, why is connecting {top} to real-world or system-level applications valuable?",
            "options": [
                "It eliminates all mathematical rigor",
                "It builds mental models that transfer to unfamiliar exam problems",
                "It replaces the need to practice",
                "It makes definitions ambiguous",
            ],
            "correct_index": 1,
            "explanation": "Conceptual mental models help you adapt principles to novel exam variations.",
        },
        {
            "question": f"Which indicator shows true mastery of {top} ({subj})?",
            "options": [
                "Recognizing terms on a slide deck",
                "Explaining the mechanism clearly and solving unseen variations accurately",
                "Copying a solved example line by line",
                "Remembering only the chapter title",
            ],
            "correct_index": 1,
            "explanation": "Teaching a concept simply and solving novel problems proves deep comprehension.",
        },
    ]

    pool = curated_bank + dynamic_templates
    result: List[Dict[str, Any]] = []
    for idx in range(num_questions):
        item = dict(pool[idx % len(pool)])
        item["question_type"] = "mcq"
        if idx >= len(pool):
            item["question"] = f"Practice #{idx + 1}: " + item["question"]
        result.append(item)
    return result


def _build_demo_short_answer_questions(
    subject: str, topic: str, difficulty: str, count: int
) -> List[Dict[str, Any]]:
    """Build Safe Demo Mode short-answer questions."""
    subj = subject.strip() or "Computer Science"
    top = topic.strip() or "Core Concepts"
    templates = [
        {
            "question_type": "short_answer",
            "question": f"[{difficulty}] Explain the core mechanism of {top} in {subj} in 2–3 sentences.",
            "model_answer": f"{top} in {subj} solves problems by applying its defining rule systematically while respecting boundary constraints and complexity trade-offs.",
            "key_points": [top.lower(), "mechanism", "constraint", "trade-off", "rule"],
            "explanation": f"A strong answer states what {top} does, how it works, and when to apply it.",
        },
        {
            "question_type": "short_answer",
            "question": f"Describe one common pitfall or edge case when working with {top} and how to avoid it.",
            "model_answer": f"A frequent mistake in {top} is overlooking boundary conditions or invalid inputs; validating assumptions early prevents incorrect results.",
            "key_points": ["boundary", "edge case", "assumption", "validate", "input"],
            "explanation": "Identifying edge cases demonstrates practical mastery beyond memorization.",
        },
        {
            "question_type": "short_answer",
            "question": f"Give a practical real-world or system-level use case for {top} in {subj}.",
            "model_answer": f"{top} is applied in real-world {subj} systems to improve reliability, efficiency, or correctness under real workloads.",
            "key_points": ["application", "system", "efficiency", "reliability", subj.lower()],
            "explanation": "Connecting theory to real applications builds durable understanding.",
        },
    ]
    out: List[Dict[str, Any]] = []
    for i in range(count):
        item = dict(templates[i % len(templates)])
        if i >= len(templates):
            item["question"] = f"Short Answer #{i + 1}: " + item["question"]
        out.append(item)
    return out


def _normalize_questions(
    raw_questions: Any, target_count: int, quiz_type: str = "MCQ"
) -> List[Dict[str, Any]]:
    """Validate and normalize LLM-generated MCQ and/or short-answer questions."""
    if not isinstance(raw_questions, list):
        return []

    cleaned: List[Dict[str, Any]] = []
    for q in raw_questions[:target_count]:
        if not isinstance(q, dict):
            continue
        stem = str(q.get("question") or "").strip()
        if not stem:
            continue

        qtype = str(q.get("question_type") or "").strip().lower()
        if not qtype:
            qtype = "short_answer" if (quiz_type == "Short Answer" or not q.get("options")) else "mcq"

        explanation = str(
            q.get("explanation") or "Review the core principle behind this question."
        ).strip()

        if qtype == "short_answer":
            model_ans = str(q.get("model_answer") or "").strip()
            if not model_ans:
                continue
            kp = q.get("key_points") if isinstance(q.get("key_points"), list) else []
            cleaned.append(
                {
                    "question_type": "short_answer",
                    "question": stem,
                    "model_answer": model_ans,
                    "key_points": [str(k).strip() for k in kp if str(k).strip()] or [model_ans],
                    "explanation": explanation,
                }
            )
        else:
            options = q.get("options")
            if not isinstance(options, list) or len(options) < 4:
                continue
            opts = [str(opt).strip() for opt in options[:4]]
            try:
                correct_idx = int(q.get("correct_index", 0))
            except (TypeError, ValueError):
                correct_idx = 0
            if correct_idx < 0 or correct_idx > 3:
                correct_idx = 0
            cleaned.append(
                {
                    "question_type": "mcq",
                    "question": stem,
                    "options": opts,
                    "correct_index": correct_idx,
                    "explanation": explanation,
                }
            )
    return cleaned


def generate_quiz(
    subject: str,
    topic: str,
    difficulty: str = "Medium",
    num_questions: int = 5,
    quiz_type: str = "MCQ",
    source_context: str = "",
) -> Dict[str, Any]:
    """
    Generate a quiz (MCQ, Short Answer, or Mixed) using the configured LLM or Safe Demo Mode.
    Optionally grounded in `source_context` (e.g. extracted PDF chapters).
    Returns: {questions, quiz_type, is_demo, notice}
    """
    num_questions = max(3, min(10, int(num_questions)))
    qtype_clean = quiz_type if quiz_type in ("MCQ", "Short Answer", "Mixed") else "MCQ"

    if qtype_clean == "MCQ":
        type_instruction = "All questions must be 4-option multiple-choice (question_type='mcq')."
    elif qtype_clean == "Short Answer":
        type_instruction = "All questions must be open-ended short-answer questions (question_type='short_answer') with model_answer and key_points."
    else:
        mcq_n = max(1, num_questions // 2 + (num_questions % 2))
        sa_n = max(1, num_questions - mcq_n)
        type_instruction = (
            f"Create a mixed quiz with {mcq_n} 'mcq' questions and {sa_n} 'short_answer' questions."
        )

    context_block = ""
    if source_context.strip():
        context_block = (
            "\n\nSource Material (base questions strictly on this material and mention page numbers when present):\n"
            + source_context[:12000]
        )

    user_prompt = (
        f"Subject: {subject}\n"
        f"Topic: {topic}\n"
        f"Difficulty: {difficulty}\n"
        f"Question Format: {qtype_clean}\n"
        f"Number of Questions: {num_questions}\n\n"
        f"Create exactly {num_questions} college-level questions on '{topic}' in '{subject}'. "
        f"{type_instruction}{context_block}"
    )

    llm_data, is_demo, notice = call_llm_json(SYSTEM_PROMPT, user_prompt, temperature=0.45)
    if llm_data and not is_demo:
        normalized = _normalize_questions(llm_data.get("questions"), num_questions, qtype_clean)
        if len(normalized) >= 3:
            return {
                "questions": normalized,
                "quiz_type": qtype_clean,
                "is_demo": False,
                "notice": None,
            }
        notice = "AI returned malformed quiz format. Showing Safe Demo Mode quiz."

    if qtype_clean == "Short Answer":
        demo_questions = _build_demo_short_answer_questions(subject, topic, difficulty, num_questions)
    elif qtype_clean == "Mixed":
        mcq_n = max(1, num_questions // 2 + (num_questions % 2))
        sa_n = max(1, num_questions - mcq_n)
        demo_questions = _build_demo_questions(subject, topic, difficulty, mcq_n) + _build_demo_short_answer_questions(
            subject, topic, difficulty, sa_n
        )
    else:
        demo_questions = _build_demo_questions(subject, topic, difficulty, num_questions)

    return {
        "questions": demo_questions,
        "quiz_type": qtype_clean,
        "is_demo": True,
        "notice": notice,
    }


def _heuristic_grade_short_answer(question: Dict[str, Any], student_text: str) -> Dict[str, Any]:
    """Deterministic fallback grader for short-answer questions in Safe Demo Mode."""
    text = (student_text or "").strip().lower()
    if len(text) < 4:
        return {
            "is_correct": False,
            "score_ratio": 0.0,
            "feedback": "No meaningful answer was submitted. Review the model answer below.",
        }

    tokens = set(re.findall(r"[a-z0-9]+", text))
    key_points = question.get("key_points") or []
    model_words = set(re.findall(r"[a-z0-9]{4,}", (question.get("model_answer") or "").lower()))

    kp_hits = 0
    for kp in key_points:
        kp_words = set(re.findall(r"[a-z0-9]{3,}", str(kp).lower()))
        if kp_words and (kp_words & tokens):
            kp_hits += 1

    model_overlap = len(tokens & model_words)
    if (key_points and kp_hits >= max(1, len(key_points) // 2)) or model_overlap >= 4 or len(text.split()) >= 12:
        return {
            "is_correct": True,
            "score_ratio": 1.0,
            "feedback": "Good explanation! You captured key concepts from the expected solution.",
        }
    if kp_hits >= 1 or model_overlap >= 2:
        return {
            "is_correct": False,
            "score_ratio": 0.5,
            "feedback": "Partially correct — compare your response with the model answer to include missing details.",
        }
    return {
        "is_correct": False,
        "score_ratio": 0.0,
        "feedback": "Needs more specific detail aligned with the core concept. Check the model answer below.",
    }


def evaluate_quiz(
    questions: List[Dict[str, Any]], submitted_answers: List[Any]
) -> Dict[str, Any]:
    """
    Evaluate submitted answers (MCQ indices and/or short-answer text) against stored questions.
    Returns score, total_questions, percentage, and detailed per-question breakdown.
    """
    total = len(questions)
    raw_points = 0.0
    breakdown: List[Dict[str, Any]] = []

    # Collect short-answer items for batch LLM evaluation if any exist
    sa_items: List[Dict[str, Any]] = []
    for idx, q in enumerate(questions):
        if q.get("question_type") == "short_answer":
            ans_text = str(submitted_answers[idx] if idx < len(submitted_answers) else "").strip()
            sa_items.append(
                {
                    "index": idx,
                    "question": q["question"],
                    "model_answer": q.get("model_answer", ""),
                    "key_points": q.get("key_points", []),
                    "student_answer": ans_text,
                }
            )

    sa_grades_map: Dict[int, Dict[str, Any]] = {}
    if sa_items:
        prompt_items = "\n\n".join(
            f"Item index={it['index']}:\nQuestion: {it['question']}\n"
            f"Model Answer: {it['model_answer']}\nKey Points: {', '.join(it['key_points'])}\n"
            f"Student Answer: {it['student_answer'] or '(blank)'}"
            for it in sa_items
        )
        llm_grades, is_demo, _ = call_llm_json(
            SHORT_ANSWER_GRADE_PROMPT, prompt_items, temperature=0.15
        )
        if llm_grades and not is_demo and isinstance(llm_grades.get("grades"), list):
            for g in llm_grades["grades"]:
                if isinstance(g, dict) and "index" in g:
                    try:
                        g_idx = int(g["index"])
                        ratio = float(g.get("score_ratio", 1.0 if g.get("is_correct") else 0.0))
                        ratio = max(0.0, min(1.0, ratio))
                        sa_grades_map[g_idx] = {
                            "is_correct": bool(g.get("is_correct", ratio >= 0.7)),
                            "score_ratio": ratio,
                            "feedback": str(g.get("feedback") or "Evaluated by AI.").strip(),
                        }
                    except (TypeError, ValueError):
                        continue

    for idx, q in enumerate(questions):
        qtype = q.get("question_type", "mcq")
        raw_ans = submitted_answers[idx] if idx < len(submitted_answers) else None

        if qtype == "short_answer":
            student_text = str(raw_ans or "").strip()
            grade = sa_grades_map.get(idx) or _heuristic_grade_short_answer(q, student_text)
            raw_points += float(grade["score_ratio"])
            breakdown.append(
                {
                    "question_number": idx + 1,
                    "question_type": "short_answer",
                    "question": q["question"],
                    "student_answer": student_text,
                    "model_answer": q.get("model_answer", ""),
                    "key_points": q.get("key_points", []),
                    "is_correct": bool(grade["is_correct"]),
                    "score_ratio": float(grade["score_ratio"]),
                    "ai_feedback": grade["feedback"],
                    "explanation": q.get("explanation", ""),
                }
            )
        else:
            try:
                selected_idx = int(raw_ans) if raw_ans is not None and raw_ans != "" else -1
            except (TypeError, ValueError):
                selected_idx = -1

            correct_idx = int(q.get("correct_index", 0))
            is_correct = selected_idx == correct_idx
            if is_correct:
                raw_points += 1.0

            breakdown.append(
                {
                    "question_number": idx + 1,
                    "question_type": "mcq",
                    "question": q["question"],
                    "options": q["options"],
                    "selected_index": selected_idx,
                    "correct_index": correct_idx,
                    "is_correct": is_correct,
                    "score_ratio": 1.0 if is_correct else 0.0,
                    "explanation": q.get("explanation", ""),
                }
            )

    score_int = int(round(raw_points))
    percentage = round((raw_points / total) * 100, 1) if total > 0 else 0.0
    return {
        "score": score_int,
        "total_questions": total,
        "percentage": percentage,
        "breakdown": breakdown,
    }
