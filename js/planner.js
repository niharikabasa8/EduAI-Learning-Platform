/**
 * EduMate AI – AI Study Planner Module
 * Supports multi-subject schedule generation, Daily/Weekly views,
 * task completion tracking, custom task addition, and plan switching.
 */

document.addEventListener("DOMContentLoaded", async () => {
  await EduMate.initAppShell("study-planner", "AI Study Planner");

  const subjectsContainer = document.getElementById("subject-rows-container");
  const addSubjectBtn = document.getElementById("add-subject-row-btn");
  const generateForm = document.getElementById("planner-generate-form");
  const generateBtn = document.getElementById("generate-plan-btn");

  const planSelect = document.getElementById("saved-plans-select");
  const deletePlanBtn = document.getElementById("delete-plan-btn");
  const statusFilterSelect = document.getElementById("status-filter-select");
  const viewDailyBtn = document.getElementById("view-daily-btn");
  const viewWeeklyBtn = document.getElementById("view-weekly-btn");
  const planContentEl = document.getElementById("plan-schedule-content");
  const addTaskForm = document.getElementById("add-custom-task-form");
  const remindersBar = document.getElementById("planner-reminders-bar");

  let plans = [];
  let activePlanId = null;
  let activeView = "daily"; // 'daily' | 'weekly'
  let selectedDayFilter = "all";
  let statusFilter = "all";

  function createSubjectRow(subjectVal = "", topicVal = "") {
    const row = document.createElement("div");
    row.className = "subject-input-row";
    row.style.cssText = "display:grid; grid-template-columns:1fr 1fr auto; gap:8px; margin-bottom:10px;";
    row.innerHTML = `
      <input type="text" class="form-control subj-name" placeholder="Subject (e.g. Algorithms)" value="${EduMate.escapeHtml(subjectVal)}" required />
      <input type="text" class="form-control subj-topic" placeholder="Topics (e.g. Graphs, DP)" value="${EduMate.escapeHtml(topicVal)}" />
      <button type="button" class="btn btn-ghost btn-sm remove-subj-btn" title="Remove subject" style="padding:0 10px;">✕</button>
    `;
    row.querySelector(".remove-subj-btn").addEventListener("click", () => {
      if (subjectsContainer.children.length > 1) {
        row.remove();
      } else {
        EduMate.showToast("At least one subject is required.", "info");
      }
    });
    subjectsContainer.appendChild(row);
  }

  // Initial 2 rows for quick start
  createSubjectRow("Data Structures", "Dynamic Programming & Trees");
  createSubjectRow("Operating Systems", "Virtual Memory & Deadlocks");

  addSubjectBtn.addEventListener("click", () => createSubjectRow());

  function getActivePlan() {
    return plans.find((p) => p.id === activePlanId) || plans[0] || null;
  }

  function renderPlanSelector() {
    if (!plans.length) {
      planSelect.innerHTML = `<option value="">No saved study plans yet</option>`;
      deletePlanBtn.disabled = true;
      return;
    }
    deletePlanBtn.disabled = false;
    planSelect.innerHTML = plans
      .map(
        (p) =>
          `<option value="${p.id}" ${p.id === activePlanId ? "selected" : ""}>${EduMate.escapeHtml(p.title)} (${p.completed_count}/${p.total_count})</option>`
      )
      .join("");
  }

  function updatePlanHeader(plan) {
    const titleEl = document.getElementById("active-plan-title");
    const summaryEl = document.getElementById("active-plan-summary");
    const progressEl = document.getElementById("active-plan-progress-bar");
    const progressTextEl = document.getElementById("active-plan-progress-text");

    if (!plan) {
      titleEl.textContent = "No Study Plan Selected";
      summaryEl.textContent = "Use the generator on the left to build a personalized AI study schedule.";
      progressEl.style.width = "0%";
      progressTextEl.textContent = "0% completed";
      return;
    }

    const total = plan.tasks.length;
    const done = plan.tasks.filter((t) => t.completed).length;
    plan.completed_count = done;
    plan.total_count = total;
    const pct = total ? Math.round((done / total) * 100) : 0;

    titleEl.textContent = plan.title;
    summaryEl.textContent = plan.summary;
    progressEl.style.width = `${pct}%`;
    progressTextEl.textContent = `${done}/${total} tasks (${pct}%) • ${plan.hours_per_day} hrs/day`;
  }

  function buildTaskCardHtml(task) {
    const prioClass =
      task.priority === "High"
        ? "badge-danger"
        : task.priority === "Low"
        ? "badge-info"
        : "badge-warning";

    const remBadge = task.due_date || task.reminder_time
      ? `<span class="badge ${task.reminder_enabled ? "badge-info" : "badge-warning"}" style="font-size:0.74rem;">
           ${EduMate.icons.bell} ${EduMate.escapeHtml(task.due_date || "Scheduled")}${task.reminder_time ? " • " + EduMate.escapeHtml(task.reminder_time) : ""}
         </span>`
      : "";

    return `
      <div class="task-item ${task.completed ? "completed" : ""}" data-task-id="${task.id}">
        <div style="display:flex; align-items:flex-start; gap:12px; flex:1;">
          <input type="checkbox" class="task-checkbox" ${task.completed ? "checked" : ""} data-toggle-task="${task.id}" />
          <div>
            <div class="task-title-text" style="font-weight:600; font-size:0.95rem;">
              ${EduMate.escapeHtml(task.task_title)}
            </div>
            <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-top:6px;">
              <span class="badge badge-primary">${EduMate.escapeHtml(task.subject)}</span>
              <span style="font-size:0.8rem; color:var(--text-muted);">${EduMate.escapeHtml(task.topic)}</span>
              <span class="badge ${prioClass}">${EduMate.escapeHtml(task.priority)}</span>
              <span style="font-size:0.8rem; color:var(--text-muted); display:inline-flex; align-items:center; gap:4px;">
                ${EduMate.icons.clock} ${task.duration_minutes}m
              </span>
              ${remBadge}
            </div>
          </div>
        </div>
        <div style="display:flex; align-items:center; gap:4px;">
          <button class="btn btn-ghost btn-sm" data-toggle-reminder="${task.id}" title="${task.reminder_enabled ? "Mute reminder" : "Enable reminder"}" style="color:${task.reminder_enabled ? "var(--primary)" : "var(--text-muted)"};">
            ${EduMate.icons.bell}
          </button>
          <button class="btn btn-ghost btn-sm" data-delete-task="${task.id}" title="Delete task" style="color:var(--text-muted);">
            ${EduMate.icons.trash}
          </button>
        </div>
      </div>
    `;
  }

  function updateRemindersBar(plan) {
    if (!remindersBar) return;
    if (!plan) {
      remindersBar.style.display = "none";
      return;
    }
    const pendingWithReminders = plan.tasks.filter((t) => !t.completed && t.reminder_enabled);
    if (!pendingWithReminders.length) {
      remindersBar.style.display = "none";
      return;
    }
    const next = pendingWithReminders[0];
    remindersBar.style.display = "flex";
    remindersBar.innerHTML = `
      <div>
        <strong>Active Reminder (${pendingWithReminders.length} upcoming):</strong>
        ${EduMate.escapeHtml(next.task_title)} — ${EduMate.escapeHtml(next.due_date || next.day_label)}
        ${next.reminder_time ? "at " + EduMate.escapeHtml(next.reminder_time) : ""}
      </div>
      <span class="badge badge-primary">${EduMate.escapeHtml(next.subject)}</span>
    `;
  }

  function renderSchedule() {
    const plan = getActivePlan();
    updatePlanHeader(plan);
    renderPlanSelector();
    updateRemindersBar(plan);

    if (!plan) {
      planContentEl.innerHTML = `
        <div style="text-align:center; padding:48px 20px; color:var(--text-muted);">
          Generate your first AI study plan to view daily and weekly tasks here.
        </div>`;
      return;
    }

    const filteredTasks = plan.tasks.filter((t) => {
      if (statusFilter === "pending") return !t.completed;
      if (statusFilter === "completed") return t.completed;
      return true;
    });

    // Group tasks by day_number
    const daysMap = new Map();
    filteredTasks.forEach((t) => {
      if (!daysMap.has(t.day_number)) {
        daysMap.set(t.day_number, { label: t.day_label, tasks: [] });
      }
      daysMap.get(t.day_number).tasks.push(t);
    });

    const sortedDays = Array.from(daysMap.entries()).sort((a, b) => a[0] - b[0]);

    if (activeView === "weekly") {
      planContentEl.innerHTML = `
        <div class="weekly-grid">
          ${sortedDays
            .map(([dayNum, info]) => {
              const done = info.tasks.filter((t) => t.completed).length;
              const mins = info.tasks.reduce((acc, t) => acc + t.duration_minutes, 0);
              return `
              <div class="day-column">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                  <strong>${EduMate.escapeHtml(info.label)}</strong>
                  <span class="badge badge-primary">${done}/${info.tasks.length} • ${Math.round((mins / 60) * 10) / 10}h</span>
                </div>
                ${info.tasks.map(buildTaskCardHtml).join("")}
              </div>`;
            })
            .join("")}
        </div>
      `;
    } else {
      const filterTabs = `
        <div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:16px;">
          <button class="btn btn-sm ${selectedDayFilter === "all" ? "btn-primary" : "btn-secondary"}" data-day-filter="all">All Days</button>
          ${sortedDays
            .map(
              ([dayNum, info]) => `
            <button class="btn btn-sm ${Number(selectedDayFilter) === dayNum ? "btn-primary" : "btn-secondary"}" data-day-filter="${dayNum}">
              ${EduMate.escapeHtml(info.label)}
            </button>`
            )
            .join("")}
        </div>
      `;

      const filteredDays =
        selectedDayFilter === "all"
          ? sortedDays
          : sortedDays.filter(([d]) => d === Number(selectedDayFilter));

      const sections = filteredDays
        .map(
          ([dayNum, info]) => `
          <div style="margin-bottom:20px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
              <h4 style="font-size:0.98rem;">${EduMate.escapeHtml(info.label)}</h4>
              <span style="font-size:0.82rem; color:var(--text-muted);">
                ${info.tasks.filter((t) => t.completed).length} of ${info.tasks.length} completed
              </span>
            </div>
            ${info.tasks.map(buildTaskCardHtml).join("")}
          </div>
        `
        )
        .join("");

      planContentEl.innerHTML = filterTabs + (sections || `<p style="color:var(--text-muted);">No tasks for this day yet.</p>`);

      planContentEl.querySelectorAll("[data-day-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedDayFilter = btn.dataset.dayFilter;
          renderSchedule();
        });
      });
    }

    // Bind checkboxes & delete task buttons
    planContentEl.querySelectorAll("[data-toggle-task]").forEach((cb) => {
      cb.addEventListener("change", async () => {
        const taskId = Number(cb.dataset.toggleTask);
        const completed = cb.checked;
        try {
          await EduMate.apiFetch(`/api/planner/tasks/${taskId}`, {
            method: "PATCH",
            body: JSON.stringify({ completed }),
          });
          const taskObj = plan.tasks.find((t) => t.id === taskId);
          if (taskObj) taskObj.completed = completed;
          renderSchedule();
          EduMate.showToast(completed ? "Task marked completed!" : "Task marked pending.", "success");
        } catch (err) {
          cb.checked = !completed;
          EduMate.showToast(err.message, "error");
        }
      });
    });

    planContentEl.querySelectorAll("[data-toggle-reminder]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const taskId = Number(btn.dataset.toggleReminder);
        const taskObj = plan.tasks.find((t) => t.id === taskId);
        if (!taskObj) return;
        const nextVal = !taskObj.reminder_enabled;
        try {
          await EduMate.apiFetch(`/api/planner/tasks/${taskId}`, {
            method: "PATCH",
            body: JSON.stringify({ reminder_enabled: nextVal }),
          });
          taskObj.reminder_enabled = nextVal;
          renderSchedule();
          EduMate.showToast(nextVal ? "Reminder enabled for task." : "Reminder muted.", "info");
        } catch (err) {
          EduMate.showToast(err.message, "error");
        }
      });
    });

    planContentEl.querySelectorAll("[data-delete-task]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const taskId = Number(btn.dataset.deleteTask);
        try {
          await EduMate.apiFetch(`/api/planner/tasks/${taskId}`, { method: "DELETE" });
          plan.tasks = plan.tasks.filter((t) => t.id !== taskId);
          renderSchedule();
          EduMate.showToast("Task removed.", "info");
        } catch (err) {
          EduMate.showToast(err.message, "error");
        }
      });
    });
  }

  async function loadPlans() {
    try {
      const data = await EduMate.apiFetch("/api/planner/plans");
      plans = data.plans || [];
      if (plans.length && !plans.some((p) => p.id === activePlanId)) {
        activePlanId = plans[0].id;
      }
      renderSchedule();
    } catch (err) {
      EduMate.showToast("Failed to load study plans.", "error");
    }
  }

  generateForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const subjects = Array.from(subjectsContainer.querySelectorAll(".subject-input-row"))
      .map((row) => ({
        subject: row.querySelector(".subj-name").value.trim(),
        topic: row.querySelector(".subj-topic").value.trim() || "Core Topics",
      }))
      .filter((s) => s.subject.length > 0);

    if (!subjects.length) {
      EduMate.showToast("Please add at least one subject.", "error");
      return;
    }

    const hours_per_day = Number(document.getElementById("planner-hours").value);
    const plan_days = Number(document.getElementById("planner-days").value);
    const preferred_time = document.getElementById("planner-window").value;
    const goal_note = document.getElementById("planner-goal").value.trim();

    const orig = generateBtn.innerHTML;
    generateBtn.disabled = true;
    generateBtn.innerHTML = `<span class="spinner"></span> Building Schedule...`;

    try {
      const res = await EduMate.apiFetch("/api/planner/generate", {
        method: "POST",
        body: JSON.stringify({ subjects, hours_per_day, plan_days, preferred_time, goal_note }),
      });
      plans.unshift(res.plan);
      activePlanId = res.plan.id;
      selectedDayFilter = "all";
      renderSchedule();
      EduMate.showToast(res.notice || "Personalized study schedule created!", res.notice ? "info" : "success");
    } catch (err) {
      EduMate.showToast(err.message, "error");
    } finally {
      generateBtn.disabled = false;
      generateBtn.innerHTML = orig;
    }
  });

  planSelect.addEventListener("change", () => {
    activePlanId = Number(planSelect.value);
    selectedDayFilter = "all";
    renderSchedule();
  });

  deletePlanBtn.addEventListener("click", async () => {
    const plan = getActivePlan();
    if (!plan) return;
    try {
      await EduMate.apiFetch(`/api/planner/plans/${plan.id}`, { method: "DELETE" });
      plans = plans.filter((p) => p.id !== plan.id);
      activePlanId = plans.length ? plans[0].id : null;
      renderSchedule();
      EduMate.showToast("Study plan deleted.", "info");
    } catch (err) {
      EduMate.showToast(err.message, "error");
    }
  });

  if (statusFilterSelect) {
    statusFilterSelect.addEventListener("change", () => {
      statusFilter = statusFilterSelect.value;
      renderSchedule();
    });
  }

  viewDailyBtn.addEventListener("click", () => {
    activeView = "daily";
    viewDailyBtn.className = "btn btn-sm btn-primary";
    viewWeeklyBtn.className = "btn btn-sm btn-secondary";
    renderSchedule();
  });

  viewWeeklyBtn.addEventListener("click", () => {
    activeView = "weekly";
    viewWeeklyBtn.className = "btn btn-sm btn-primary";
    viewDailyBtn.className = "btn btn-sm btn-secondary";
    renderSchedule();
  });

  addTaskForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const plan = getActivePlan();
    if (!plan) {
      EduMate.showToast("Create or select a study plan first.", "error");
      return;
    }
    const payload = {
      plan_id: plan.id,
      day_number: Number(document.getElementById("custom-task-day").value),
      subject: document.getElementById("custom-task-subject").value.trim(),
      topic: document.getElementById("custom-task-topic").value.trim() || "Self Study",
      task_title: document.getElementById("custom-task-title").value.trim(),
      duration_minutes: Number(document.getElementById("custom-task-duration").value),
      priority: document.getElementById("custom-task-priority").value,
      due_date: document.getElementById("custom-task-due")?.value || "",
      reminder_time: document.getElementById("custom-task-reminder")?.value || "",
      reminder_enabled: true,
    };

    try {
      const res = await EduMate.apiFetch("/api/planner/tasks", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      plan.tasks.push(res.task);
      addTaskForm.reset();
      renderSchedule();
      EduMate.showToast("Custom study task added!", "success");
    } catch (err) {
      EduMate.showToast(err.message, "error");
    }
  });

  await loadPlans();
});
