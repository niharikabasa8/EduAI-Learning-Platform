/**
 * EduMate AI – Quiz Generator, Interactive Runner & History Module
 * Supports MCQs, AI-graded Short Answer questions, Mixed quizzes, and PDF-grounded quizzes.
 */

document.addEventListener("DOMContentLoaded", async () => {
  await EduMate.initAppShell("quiz-generator", "AI Quiz Generator");

  const form = document.getElementById("quiz-generate-form");
  const subjectInput = document.getElementById("quiz-subject");
  const topicInput = document.getElementById("quiz-topic");
  const difficultySelect = document.getElementById("quiz-difficulty");
  const typeSelect = document.getElementById("quiz-type");
  const countSelect = document.getElementById("quiz-count");
  const pdfSelect = document.getElementById("quiz-pdf-source");
  const generateBtn = document.getElementById("generate-quiz-btn");

  const setupSection = document.getElementById("quiz-setup-section");
  const runnerSection = document.getElementById("quiz-runner-section");
  const resultsSection = document.getElementById("quiz-results-section");
  const historyBody = document.getElementById("quiz-history-body");

  let activeQuiz = null;
  let userAnswers = [];
  let timerInterval = null;
  let elapsedSeconds = 0;

  // Pre-fill from URL query parameters
  const params = new URLSearchParams(window.location.search);
  if (params.get("subject")) subjectInput.value = params.get("subject");
  if (params.get("topic")) topicInput.value = params.get("topic");
  const requestedPdfId = params.get("pdf_id") || "";

  async function loadPdfOptions() {
    if (!pdfSelect) return;
    try {
      const data = await EduMate.apiFetch("/api/pdfs");
      const pdfs = data.pdfs || [];
      pdfs.forEach((p) => {
        const opt = document.createElement("option");
        opt.value = String(p.id);
        opt.textContent = `${p.filename} (${p.page_count} pages)`;
        pdfSelect.appendChild(opt);
      });
      if (requestedPdfId && pdfs.some((p) => String(p.id) === requestedPdfId)) {
        pdfSelect.value = requestedPdfId;
        const chosen = pdfs.find((p) => String(p.id) === requestedPdfId);
        if (chosen && !subjectInput.value) subjectInput.value = "PDF Study Material";
        if (chosen && !topicInput.value) topicInput.value = chosen.filename.replace(/\.pdf$/i, "");
      }
    } catch (_) {
      // ignore if pdf endpoint unavailable
    }
  }

  document.querySelectorAll("[data-quiz-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      subjectInput.value = btn.getAttribute("data-subject") || "";
      topicInput.value = btn.getAttribute("data-topic") || "";
    });
  });

  function startTimer() {
    stopTimer();
    elapsedSeconds = 0;
    const timerEl = document.getElementById("quiz-timer");
    timerInterval = setInterval(() => {
      elapsedSeconds += 1;
      const mins = String(Math.floor(elapsedSeconds / 60)).padStart(2, "0");
      const secs = String(elapsedSeconds % 60).padStart(2, "0");
      if (timerEl) timerEl.textContent = `${mins}:${secs}`;
    }, 1000);
  }

  function stopTimer() {
    if (timerInterval) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
  }

  function isAnswered(val) {
    if (val === null || val === undefined) return false;
    if (typeof val === "string") return val.trim().length > 0;
    return true;
  }

  function updateAnsweredProgress() {
    const answered = userAnswers.filter(isAnswered).length;
    const total = userAnswers.length || 1;
    const pct = Math.round((answered / total) * 100);
    const label = document.getElementById("quiz-progress-text");
    const bar = document.getElementById("quiz-progress-bar");
    if (label) label.textContent = `${answered} of ${total} answered`;
    if (bar) bar.style.width = `${pct}%`;
  }

  function renderQuizRunner(quizData) {
    activeQuiz = quizData;
    userAnswers = new Array(quizData.questions.length).fill(null);

    setupSection.style.display = "none";
    resultsSection.style.display = "none";
    runnerSection.style.display = "block";

    document.getElementById("runner-title").textContent = `${quizData.subject}: ${quizData.topic}`;
    document.getElementById("runner-meta").textContent =
      `${quizData.difficulty} • ${quizData.quiz_type || "MCQ"} • ${quizData.total_questions} Questions${quizData.is_demo ? " • Safe Demo Mode" : ""}`;

    const container = document.getElementById("quiz-questions-container");
    const letters = ["A", "B", "C", "D"];

    container.innerHTML = quizData.questions
      .map((q, qIdx) => {
        const isShort = q.question_type === "short_answer";
        const bodyHtml = isShort
          ? `
            <div style="margin-top:12px;">
              <textarea
                class="form-control short-answer-input"
                data-sa-index="${qIdx}"
                rows="3"
                placeholder="Write a concise, clear explanation (2-4 sentences)..."
              ></textarea>
            </div>`
          : `
            <div class="quiz-options-grid">
              ${(q.options || [])
                .map(
                  (opt, optIdx) => `
                <label class="quiz-option-label" data-q="${qIdx}" data-opt="${optIdx}">
                  <input type="radio" name="q_${qIdx}" value="${optIdx}" style="accent-color: var(--primary);" />
                  <span><strong>${letters[optIdx]}.</strong> ${EduMate.escapeHtml(opt)}</span>
                </label>`
                )
                .join("")}
            </div>`;

        return `
          <div class="quiz-question-card fade-in-up" data-q-index="${qIdx}">
            <div style="display:flex; justify-content:space-between; gap:12px; margin-bottom:8px;">
              <span class="badge badge-primary">Question ${qIdx + 1} of ${quizData.questions.length}</span>
              <span class="badge badge-info">${isShort ? "Short Answer" : "Multiple Choice"}</span>
            </div>
            <h3 style="font-size:1.03rem; font-weight:600; line-height:1.45;">${EduMate.escapeHtml(q.question)}</h3>
            ${bodyHtml}
          </div>`;
      })
      .join("");

    container.querySelectorAll('input[type="radio"]').forEach((radio) => {
      radio.addEventListener("change", (e) => {
        const qIdx = Number(e.target.name.replace("q_", ""));
        const optIdx = Number(e.target.value);
        userAnswers[qIdx] = optIdx;
        container.querySelectorAll(`.quiz-option-label[data-q="${qIdx}"]`).forEach((lbl) => {
          lbl.classList.toggle("selected", Number(lbl.dataset.opt) === optIdx);
        });
        updateAnsweredProgress();
      });
    });

    container.querySelectorAll(".short-answer-input").forEach((ta) => {
      ta.addEventListener("input", (e) => {
        const qIdx = Number(e.target.dataset.saIndex);
        userAnswers[qIdx] = e.target.value;
        updateAnsweredProgress();
      });
    });

    updateAnsweredProgress();
    startTimer();
  }

  function renderQuizResults(result) {
    stopTimer();
    runnerSection.style.display = "none";
    resultsSection.style.display = "block";

    const pct = result.percentage;
    let badgeClass = "badge-success";
    let feedbackTitle = "Outstanding Mastery!";
    if (pct < 60) {
      badgeClass = "badge-danger";
      feedbackTitle = "Needs Focused Practice";
    } else if (pct < 80) {
      badgeClass = "badge-warning";
      feedbackTitle = "Solid Progress — Keep Refining!";
    }

    document.getElementById("result-score-value").textContent = `${result.score} / ${result.total_questions}`;
    document.getElementById("result-percentage-value").textContent = `${pct}%`;
    document.getElementById("result-feedback-badge").className = `badge ${badgeClass}`;
    document.getElementById("result-feedback-badge").textContent = feedbackTitle;
    document.getElementById("result-meta").textContent =
      `${result.subject} • ${result.topic} • Completed in ${result.time_taken_seconds}s`;

    const letters = ["A", "B", "C", "D"];
    const breakdownEl = document.getElementById("quiz-breakdown-container");
    breakdownEl.innerHTML = result.breakdown
      .map((item) => {
        let statusBadge = `<span class="badge badge-danger">Needs Review</span>`;
        if (item.is_correct) statusBadge = `<span class="badge badge-success">Correct</span>`;
        else if (item.score_ratio === 0.5) statusBadge = `<span class="badge badge-warning">Partial Credit (50%)</span>`;

        if (item.question_type === "short_answer") {
          return `
            <div class="quiz-question-card">
              <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:10px;">
                <span style="font-weight:700; color:var(--text-muted);">Question ${item.question_number} • Short Answer</span>
                ${statusBadge}
              </div>
              <p style="font-weight:600; margin-bottom:12px;">${EduMate.escapeHtml(item.question)}</p>
              <div class="diff-card" style="margin-bottom:10px;">
                <strong style="font-size:0.82rem; color:var(--text-muted);">Your Answer:</strong>
                <p style="margin-top:4px; font-size:0.9rem;">${EduMate.escapeHtml(item.student_answer || "(No answer provided)")}</p>
              </div>
              <div class="alert alert-success" style="margin-bottom:10px;">
                <div><strong>Model Answer:</strong> ${EduMate.escapeHtml(item.model_answer || "")}</div>
              </div>
              <div class="alert alert-info" style="margin-bottom:0;">
                <div>
                  <strong>AI Feedback:</strong> ${EduMate.escapeHtml(item.ai_feedback || "")}
                  ${item.explanation ? `<div style="margin-top:4px;"><strong>Concept Note:</strong> ${EduMate.escapeHtml(item.explanation)}</div>` : ""}
                </div>
              </div>
            </div>`;
        }

        return `
        <div class="quiz-question-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:10px;">
            <span style="font-weight:700; color:var(--text-muted);">Question ${item.question_number} • MCQ</span>
            ${statusBadge}
          </div>
          <p style="font-weight:600; margin-bottom:12px;">${EduMate.escapeHtml(item.question)}</p>
          <div class="quiz-options-grid">
            ${(item.options || [])
              .map((opt, idx) => {
                let cls = "quiz-option-label";
                if (idx === item.correct_index) cls += " correct";
                else if (idx === item.selected_index && !item.is_correct) cls += " incorrect";
                return `
                <div class="${cls}" style="cursor:default;">
                  <span><strong>${letters[idx]}.</strong> ${EduMate.escapeHtml(opt)}</span>
                </div>`;
              })
              .join("")}
          </div>
          <div class="alert alert-info" style="margin-top:14px; margin-bottom:0;">
            <div><strong>Explanation:</strong> ${EduMate.escapeHtml(item.explanation)}</div>
          </div>
        </div>`;
      })
      .join("");
  }

  async function loadQuizHistory() {
    try {
      const data = await EduMate.apiFetch("/api/quizzes/history");
      if (!data.history.length) {
        historyBody.innerHTML = `
          <tr>
            <td colspan="6" style="text-align:center; color:var(--text-muted); padding:24px;">
              No quizzes completed yet. Generate your first AI quiz above!
            </td>
          </tr>`;
        return;
      }

      historyBody.innerHTML = data.history
        .map((row) => {
          const badge =
            row.percentage >= 80
              ? "badge-success"
              : row.percentage >= 60
              ? "badge-warning"
              : "badge-danger";
          return `
          <tr>
            <td><strong>${EduMate.escapeHtml(row.subject)}</strong><br><small style="color:var(--text-muted);">${EduMate.escapeHtml(row.topic)}</small></td>
            <td>
              <span class="badge badge-primary">${EduMate.escapeHtml(row.difficulty)}</span>
              <span class="badge badge-info">${EduMate.escapeHtml(row.quiz_type || "MCQ")}</span>
            </td>
            <td>${row.score} / ${row.total_questions}</td>
            <td><span class="badge ${badge}">${row.percentage}%</span></td>
            <td>${EduMate.formatDateShort(row.created_at)}</td>
            <td>
              <button class="btn btn-secondary btn-sm" data-retake-id="${row.quiz_id}">Retake</button>
            </td>
          </tr>`;
        })
        .join("");

      historyBody.querySelectorAll("[data-retake-id]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const qId = btn.getAttribute("data-retake-id");
          try {
            const quiz = await EduMate.apiFetch(`/api/quizzes/${qId}`);
            renderQuizRunner(quiz);
            window.scrollTo({ top: 0, behavior: "smooth" });
          } catch (err) {
            EduMate.showToast(err.message, "error");
          }
        });
      });
    } catch (err) {
      EduMate.showToast("Failed to load quiz history.", "error");
    }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const subject = subjectInput.value.trim();
    const topic = topicInput.value.trim();
    const difficulty = difficultySelect.value;
    const quiz_type = typeSelect ? typeSelect.value : "MCQ";
    const num_questions = Number(countSelect.value);
    const pdf_id = pdfSelect && pdfSelect.value ? Number(pdfSelect.value) : null;

    if (!pdf_id && (subject.length < 2 || topic.length < 2)) {
      EduMate.showToast("Please enter both a subject and a topic (or select a PDF).", "error");
      return;
    }

    const origText = generateBtn.innerHTML;
    generateBtn.disabled = true;
    generateBtn.innerHTML = `<span class="spinner"></span> Generating Quiz...`;

    try {
      const quizData = await EduMate.apiFetch("/api/quizzes/generate", {
        method: "POST",
        body: JSON.stringify({ subject, topic, difficulty, quiz_type, num_questions, pdf_id }),
      });
      if (quizData.notice) {
        EduMate.showToast(quizData.notice, "info");
      } else {
        EduMate.showToast("AI quiz generated successfully!", "success");
      }
      renderQuizRunner(quizData);
    } catch (err) {
      EduMate.showToast(err.message, "error");
    } finally {
      generateBtn.disabled = false;
      generateBtn.innerHTML = origText;
    }
  });

  document.getElementById("submit-quiz-btn").addEventListener("click", async () => {
    if (!activeQuiz) return;
    const unanswered = userAnswers.filter((v) => !isAnswered(v)).length;
    if (unanswered > 0) {
      EduMate.showToast(`Please answer all questions (${unanswered} remaining).`, "error");
      return;
    }

    const btn = document.getElementById("submit-quiz-btn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner"></span> Evaluating...`;

    try {
      const result = await EduMate.apiFetch(`/api/quizzes/${activeQuiz.quiz_id}/submit`, {
        method: "POST",
        body: JSON.stringify({
          answers: userAnswers,
          time_taken_seconds: elapsedSeconds,
        }),
      });
      renderQuizResults(result);
      await loadQuizHistory();
      EduMate.showToast(`Quiz scored: ${result.percentage}%`, "success");
    } catch (err) {
      EduMate.showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
    }
  });

  document.getElementById("cancel-quiz-btn").addEventListener("click", () => {
    stopTimer();
    runnerSection.style.display = "none";
    setupSection.style.display = "block";
  });

  document.getElementById("new-quiz-btn").addEventListener("click", () => {
    resultsSection.style.display = "none";
    setupSection.style.display = "block";
  });

  await loadPdfOptions();
  await loadQuizHistory();
});
