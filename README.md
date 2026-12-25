# EduMate AI – Smart Learning Assistant

**Tagline:** *Learn Smarter. Grow Faster.*

EduMate AI is a full-stack, AI-powered educational SaaS web application built for college students to clarify difficult academic concepts, generate and evaluate adaptive MCQ quizzes, organize personalized study schedules, and track learning progress through interactive analytics.

---

## Key Features

1. **AI Doubt Solver**
   - Interactive chat interface with subject & explanation-depth selectors (`Step-by-Step`, `Beginner Intuition`, `Exam Prep`).
   - Generates structured plain-language summaries, numbered step-by-step solutions, key takeaways, and follow-up prompts.
   - Persistent SQLite chat history with one-click history clearing.

2. **AI Quiz Generator**
   - Custom 4-option multiple-choice quiz generation by Subject, Topic, Difficulty (`Easy`, `Medium`, `Hard`), and Question Count (`3–10`).
   - Built-in quiz timer, progress bar, server-side answer evaluation, detailed per-question explanations, and saved quiz history with retake support.

3. **AI Study Planner**
   - Multi-subject + topic input with configurable daily study hours, duration (`3–14 days`), preferred time window, and exam goals.
   - Switch between **Daily Plan** (filterable by day) and **Weekly Overview** views.
   - Interactive task completion checkboxes, custom task creation, and multiple saved study plans.

4. **AI Performance Tracker**
   - Interactive **Chart.js** visualizations: Quiz Score Progression, Subject Mastery Comparison, and Study Task Completion.
   - Automatic weak-topic detection (`< 75%`) with one-click launch into targeted practice quizzes.
   - Personalized AI study coaching recommendations grounded in real SQLite performance data.

5. **Complete Student Workspace**
   - Landing Page (`/`), Login (`/login`), Registration (`/register`), Student Dashboard (`/dashboard`), Profile & Settings (`/profile`), Light/Dark mode toggle, and a pre-seeded **Demo Student Account** (`alex@edumate.edu` / `demo1234`) for instant evaluation.

---

## Tech Stack

- **Frontend:** HTML5, CSS3 (Custom SaaS Design System), Vanilla JavaScript, Chart.js
- **Backend:** Python 3, Flask, Werkzeug Security
- **Database:** SQLite3 (`users`, `quizzes`, `quiz_results`, `study_plans`, `study_tasks`, `doubt_history`)
- **AI Integration:** Server-side REST integration for **Google Gemini** (`GEMINI_API_KEY`) and **OpenAI** (`OPENAI_API_KEY`) with automatic **Safe Demo Mode** fallback when no API key is configured.

---

## Project Structure

```text
EduMate-AI/
├── backend/
│   ├── ai_assistant.py      # Centralized LLM client (Gemini / OpenAI) + Safe Demo Mode
│   ├── app.py               # Flask app, page routes, auth & REST APIs
│   ├── doubt_solver.py      # AI Doubt Solver prompt & response normalizer
│   ├── quiz_generator.py    # AI Quiz Generator & server-side evaluator
│   └── study_planner.py     # AI Study Planner schedule generator
├── database/
│   └── database.py          # SQLite schema initialization & demo user seeding
├── frontend/
│   ├── index.html           # Landing page
│   ├── login.html           # Sign in page (with 1-click demo login)
│   ├── register.html        # Student registration page
│   ├── dashboard.html       # Main student dashboard
│   ├── doubt-solver.html    # Interactive AI tutor chat
│   ├── quiz-generator.html  # Quiz setup, runner, results & history
│   ├── study-planner.html   # Daily & weekly study schedule manager
│   ├── progress.html        # Performance charts & weak-topic insights
│   └── profile.html         # Profile editor, password & AI config status
├── css/
│   └── style.css            # Responsive SaaS design system & dark mode
├── js/
│   ├── script.js            # Shared API client, navigation shell, theme & toasts
│   ├── quiz.js              # Quiz runner & evaluation logic
│   ├── planner.js           # Study planner daily/weekly UI logic
│   └── progress.js          # Chart.js analytics & AI insights logic
├── .env.example             # Environment variable template
├── requirements.txt         # Python dependencies
└── README.md
```

---

## Setup & Execution Instructions

### 1. Create and Activate a Virtual Environment

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables (Optional for Live AI)

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Edit `.env` and set either a **Google Gemini** or **OpenAI** API key:

```env
SECRET_KEY=your-random-secret-key
AI_PROVIDER=auto
GEMINI_API_KEY=your-gemini-api-key-here
GEMINI_MODEL=gemini-3.5-flash-lite
# Or use OpenAI:
# OPENAI_API_KEY=your-openai-api-key-here
# OPENAI_MODEL=gpt-4o-mini
```

> **Safe Demo Mode:** If neither `GEMINI_API_KEY` nor `OPENAI_API_KEY` is provided, EduMate AI automatically runs in **Safe Demo Mode** with a clear banner in the UI and intelligent topic-aware responses so every workflow works out of the box without errors. API keys are read strictly on the Flask backend and are never exposed to frontend code.

### 4. Run the Application

```bash
python backend/app.py
```

Open your browser and visit:

```text
http://127.0.0.1:5000
```

### 5. Quick Demo Login

On `/login` (or from the landing page **Launch Live Student Demo** button), click **Sign In as Demo Student** or enter:
- **Email:** `alex@edumate.edu`
- **Password:** `demo1234`

---

## Database Schema

SQLite database (`database/edumate.db`) is initialized automatically on startup with:
- `users`: Student accounts, hashed passwords, college, major, semester, and daily study goals.
- `quizzes`: AI-generated quizzes stored with structured JSON questions.
- `quiz_results`: Submitted scores, percentages, answers, and elapsed time.
- `study_plans`: Saved study roadmaps with target daily hours and duration.
- `study_tasks`: Individual daily study tasks linked to plans with completion tracking.
- `doubt_history`: Persistent student Q&A history with structured AI explanations.

## AI Tools Disclosure

AI-assisted development tools, including ChatGPT, were used during development for coding assistance, debugging, documentation, and improving implementation quality. The team reviewed, tested, and integrated the generated suggestions into the project.

