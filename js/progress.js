/**
 * EduMate AI – Performance Tracker & Analytics Module
 * Uses Chart.js for interactive visualizations and backend AI insights.
 */

document.addEventListener("DOMContentLoaded", async () => {
  await EduMate.initAppShell("progress", "AI Performance Tracker");

  let trendChart = null;
  let subjectChart = null;
  let tasksChart = null;
  let hoursChart = null;

  function renderEmptyChartMessage(canvasId, message) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const parent = canvas.parentElement;
    canvas.style.display = "none";
    let msg = parent.querySelector(".empty-chart-msg");
    if (!msg) {
      msg = document.createElement("div");
      msg.className = "empty-chart-msg";
      msg.style.cssText =
        "height:100%; display:flex; align-items:center; justify-content:center; text-align:center; color:var(--text-muted); padding:20px; font-size:0.92rem;";
      parent.appendChild(msg);
    }
    msg.textContent = message;
  }

  function clearEmptyChartMessage(canvasId) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    canvas.style.display = "block";
    const msg = canvas.parentElement.querySelector(".empty-chart-msg");
    if (msg) msg.remove();
  }

  function renderCharts(data) {
    if (typeof Chart === "undefined") {
      renderEmptyChartMessage("score-trend-chart", "Chart library unavailable offline.");
      renderEmptyChartMessage("subject-bar-chart", "Chart library unavailable offline.");
      renderEmptyChartMessage("tasks-doughnut-chart", "Chart library unavailable offline.");
      return;
    }

    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const textColor = isDark ? "#CBD5E1" : "#475569";
    const gridColor = isDark ? "rgba(148, 163, 184, 0.14)" : "rgba(15, 23, 42, 0.08)";

    // 1. Score Trend Line Chart
    if (trendChart) trendChart.destroy();
    if (!data.score_trend.length) {
      renderEmptyChartMessage("score-trend-chart", "Take at least one quiz to visualize your score progression.");
    } else {
      clearEmptyChartMessage("score-trend-chart");
      const ctx1 = document.getElementById("score-trend-chart").getContext("2d");
      const grad = ctx1.createLinearGradient(0, 0, 0, 260);
      grad.addColorStop(0, "rgba(79, 70, 229, 0.35)");
      grad.addColorStop(1, "rgba(79, 70, 229, 0.02)");

      trendChart = new Chart(ctx1, {
        type: "line",
        data: {
          labels: data.score_trend.map((d) => d.label),
          datasets: [
            {
              label: "Quiz Score (%)",
              data: data.score_trend.map((d) => d.percentage),
              borderColor: "#4F46E5",
              backgroundColor: grad,
              borderWidth: 3,
              tension: 0.35,
              fill: true,
              pointRadius: 5,
              pointBackgroundColor: "#7C3AED",
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: { min: 0, max: 100, ticks: { color: textColor }, grid: { color: gridColor } },
            x: { ticks: { color: textColor }, grid: { display: false } },
          },
          plugins: {
            legend: { display: false },
          },
        },
      });
    }

    // 2. Subject Mastery Bar Chart
    if (subjectChart) subjectChart.destroy();
    if (!data.subject_performance.length) {
      renderEmptyChartMessage("subject-bar-chart", "Complete quizzes across subjects to compare mastery.");
    } else {
      clearEmptyChartMessage("subject-bar-chart");
      const ctx2 = document.getElementById("subject-bar-chart").getContext("2d");
      subjectChart = new Chart(ctx2, {
        type: "bar",
        data: {
          labels: data.subject_performance.map((s) => s.subject),
          datasets: [
            {
              label: "Average Score (%)",
              data: data.subject_performance.map((s) => s.average_score),
              backgroundColor: ["#4F46E5", "#7C3AED", "#06B6D4", "#10B981", "#F59E0B"],
              borderRadius: 8,
              maxBarThickness: 48,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: { min: 0, max: 100, ticks: { color: textColor }, grid: { color: gridColor } },
            x: { ticks: { color: textColor }, grid: { display: false } },
          },
          plugins: {
            legend: { display: false },
          },
        },
      });
    }

    // 3. Task Completion Doughnut
    if (tasksChart) tasksChart.destroy();
    const done = data.summary.tasks_completed;
    const pending = Math.max(0, data.summary.tasks_total - done);
    if (data.summary.tasks_total === 0) {
      renderEmptyChartMessage("tasks-doughnut-chart", "Create a Study Plan to track task completion here.");
    } else {
      clearEmptyChartMessage("tasks-doughnut-chart");
      const ctx3 = document.getElementById("tasks-doughnut-chart").getContext("2d");
      tasksChart = new Chart(ctx3, {
        type: "doughnut",
        data: {
          labels: ["Completed Tasks", "Remaining Tasks"],
          datasets: [
            {
              data: [done, pending],
              backgroundColor: ["#10B981", isDark ? "#334155" : "#E2E8F0"],
              borderWidth: 0,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "70%",
          plugins: {
            legend: { position: "bottom", labels: { color: textColor, padding: 16 } },
          },
        },
      });
    }

    // 4. Study Hours by Subject Bar Chart
    if (hoursChart) hoursChart.destroy();
    const hoursList = data.study_hours_by_subject || [];
    if (!hoursList.length) {
      renderEmptyChartMessage("hours-bar-chart", "Complete study tasks to track hours spent per subject.");
    } else {
      clearEmptyChartMessage("hours-bar-chart");
      const ctx4 = document.getElementById("hours-bar-chart").getContext("2d");
      hoursChart = new Chart(ctx4, {
        type: "bar",
        data: {
          labels: hoursList.map((h) => h.subject),
          datasets: [
            {
              label: "Hours Logged",
              data: hoursList.map((h) => h.hours),
              backgroundColor: ["#06B6D4", "#4F46E5", "#10B981", "#F59E0B", "#7C3AED"],
              borderRadius: 8,
              maxBarThickness: 42,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: { beginAtZero: true, ticks: { color: textColor }, grid: { color: gridColor } },
            x: { ticks: { color: textColor }, grid: { display: false } },
          },
          plugins: { legend: { display: false } },
        },
      });
    }
  }

  function renderWeakAndStrongTopics(data) {
    const weakEl = document.getElementById("weak-topics-list");
    const strongEl = document.getElementById("strong-topics-list");

    if (!data.weak_topics.length) {
      weakEl.innerHTML = `
        <div class="alert alert-success" style="margin-bottom:0;">
          <div>All tested topics are currently scoring 75% or above! Challenge yourself with 'Hard' quizzes to keep growing.</div>
        </div>`;
    } else {
      weakEl.innerHTML = data.weak_topics
        .map(
          (item) => `
        <div class="activity-item" style="justify-content:space-between; align-items:center; flex-wrap:wrap;">
          <div>
            <strong>${EduMate.escapeHtml(item.topic)}</strong>
            <div style="font-size:0.83rem; color:var(--text-muted);">
              ${EduMate.escapeHtml(item.subject)} • Avg Score: <strong style="color:var(--danger);">${item.percentage}%</strong>
            </div>
          </div>
          <div style="display:flex; gap:6px;">
            <a href="/personal-tutor?subject=${encodeURIComponent(item.subject)}" class="btn btn-secondary btn-sm">Ask Tutor</a>
            <a href="/quiz-generator?subject=${encodeURIComponent(item.subject)}&topic=${encodeURIComponent(item.topic)}" class="btn btn-primary btn-sm">
              Practice Quiz
            </a>
          </div>
        </div>`
        )
        .join("");
    }

    if (!data.strong_topics.length) {
      strongEl.innerHTML = `<p style="color:var(--text-muted); font-size:0.9rem;">Topics with scores >= 75% will appear here.</p>`;
    } else {
      strongEl.innerHTML = data.strong_topics
        .map(
          (item) => `
        <div class="activity-item" style="justify-content:space-between; align-items:center;">
          <div>
            <strong>${EduMate.escapeHtml(item.topic)}</strong>
            <div style="font-size:0.83rem; color:var(--text-muted);">${EduMate.escapeHtml(item.subject)}</div>
          </div>
          <span class="badge badge-success">${item.percentage}% Mastery</span>
        </div>`
        )
        .join("");
    }
  }

  function renderRecommendations(recs) {
    const container = document.getElementById("ai-recommendations-list");
    if (!recs || !recs.length) {
      container.innerHTML = `<p style="color:var(--text-muted);">No recommendations yet.</p>`;
      return;
    }

    container.innerHTML = recs
      .map((rec) => {
        let actionBtn = "";
        if (rec.action_type === "quiz" && rec.subject) {
          actionBtn = `<a href="/quiz-generator?subject=${encodeURIComponent(rec.subject)}&topic=${encodeURIComponent(rec.topic || rec.subject)}" class="btn btn-secondary btn-sm">Launch Quiz</a>`;
        } else if (rec.action_type === "planner") {
          actionBtn = `<a href="/study-planner" class="btn btn-secondary btn-sm">Open Study Planner</a>`;
        } else if (rec.action_type === "doubt") {
          actionBtn = `<a href="/doubt-solver" class="btn btn-secondary btn-sm">Ask AI Tutor</a>`;
        }

        return `
        <div class="activity-item" style="justify-content:space-between; align-items:center; gap:14px;">
          <div>
            <div style="font-weight:700; margin-bottom:4px;">${EduMate.escapeHtml(rec.title)}</div>
            <div style="font-size:0.88rem; color:var(--text-secondary);">${EduMate.escapeHtml(rec.detail)}</div>
          </div>
          ${actionBtn}
        </div>`;
      })
      .join("");
  }

  async function loadProgress() {
    try {
      const data = await EduMate.apiFetch("/api/progress");
      const s = data.summary;

      document.getElementById("prog-avg-score").textContent = `${s.average_score}%`;
      document.getElementById("prog-quizzes").textContent = s.total_quizzes;
      document.getElementById("prog-tasks").textContent = `${s.tasks_completed}/${s.tasks_total}`;
      document.getElementById("prog-hours").textContent = `${s.study_hours}h`;

      const convEl = document.getElementById("prog-convs");
      const dbgEl = document.getElementById("prog-debugs");
      const notesEl = document.getElementById("prog-notes");
      const pdfsEl = document.getElementById("prog-pdfs");
      if (convEl) convEl.textContent = s.conversations_count || 0;
      if (dbgEl) dbgEl.textContent = s.code_debugs || 0;
      if (notesEl) notesEl.textContent = s.notes_created || 0;
      if (pdfsEl) pdfsEl.textContent = s.pdfs_uploaded || 0;

      const compEl = document.getElementById("completed-topics-list");
      if (compEl) {
        const topics = data.completed_topics || [];
        compEl.innerHTML = topics.length
          ? topics.map((t) => `<span class="badge badge-success">${EduMate.escapeHtml(t)}</span>`).join("")
          : `<p style="color:var(--text-muted); font-size:0.88rem;">Check off tasks in Study Planner to mark topics complete.</p>`;
      }

      renderCharts(data);
      renderWeakAndStrongTopics(data);
      renderRecommendations(data.recommendations);
    } catch (err) {
      EduMate.showToast("Failed to load performance analytics.", "error");
    }
  }

  const refreshBtn = document.getElementById("refresh-insights-btn");
  refreshBtn.addEventListener("click", async () => {
    const orig = refreshBtn.innerHTML;
    refreshBtn.disabled = true;
    refreshBtn.innerHTML = `<span class="spinner spinner-primary"></span> Analyzing...`;
    try {
      const res = await EduMate.apiFetch("/api/progress/insights", { method: "POST" });
      renderRecommendations(res.recommendations);
      EduMate.showToast(res.notice || "AI coaching insights refreshed!", res.notice ? "info" : "success");
    } catch (err) {
      EduMate.showToast(err.message, "error");
    } finally {
      refreshBtn.disabled = false;
      refreshBtn.innerHTML = orig;
    }
  });

  await loadProgress();
});
