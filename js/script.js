/**
 * EduMate AI – Core Frontend Utilities, Navigation Shell, Theme & API Client
 */

const EduMate = (() => {
  // Apply saved theme immediately to avoid flash
  const savedTheme = localStorage.getItem("edumate_theme") || "light";
  document.documentElement.setAttribute("data-theme", savedTheme);

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, type = "info") {
    let container = document.getElementById("toast-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "toast-container";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(8px)";
      toast.style.transition = "all 200ms ease";
      setTimeout(() => toast.remove(), 220);
    }, 3600);
  }

  async function apiFetch(url, options = {}) {
    const isFormData = options.body instanceof FormData;
    const defaultHeaders = isFormData ? {} : { "Content-Type": "application/json" };
    const config = {
      credentials: "same-origin",
      ...options,
      headers: {
        ...defaultHeaders,
        ...(options.headers || {}),
      },
    };

    let res;
    try {
      res = await fetch(url, config);
    } catch (_) {
      throw new Error("Network error: Unable to reach the EduMate AI server. Make sure the Flask backend is running.");
    }

    const contentType = res.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await res.json().catch(() => ({}))
      : {};

    if (!res.ok) {
      if (res.status === 401 && !window.location.pathname.includes("login") && !window.location.pathname.includes("register")) {
        window.location.href = "/login";
      }
      if (data.error) {
        throw new Error(data.error);
      }
      if (res.status === 404) {
        throw new Error(`API endpoint not found (404): ${url}. Please refresh or restart the server.`);
      }
      if (res.status === 502 || res.status === 503) {
        throw new Error(`AI service is temporarily unavailable (${res.status}). Please try again shortly.`);
      }
      if (res.status === 504) {
        throw new Error("The AI request timed out (504). Please try again.");
      }
      if (res.status >= 500) {
        throw new Error(`Server error (${res.status}). Please check the Flask server logs and try again.`);
      }
      throw new Error(`Request failed (${res.status}). Please try again.`);
    }
    return data;
  }

  function formatRichText(raw) {
    if (!raw) return "";
    // Protect fenced code blocks before escaping/line-break conversion so <pre> keeps exact formatting
    const codeBlocks = [];
    let text = String(raw).replace(/```([a-zA-Z0-9_+-]*)\r?\n?([\s\S]*?)```/g, (_, lang, code) => {
      const safeLang = escapeHtml((lang || "").trim());
      const label = safeLang ? `<span class="code-lang-tag">${safeLang}</span>` : "";
      const safeCode = escapeHtml(code.replace(/^\r?\n/, "").trimEnd());
      const html = `<div class="code-block-wrap">${label}<pre class="code-block"><code>${safeCode}</code></pre></div>`;
      const token = `@@EDUMATE_CODE_${codeBlocks.length}@@`;
      codeBlocks.push(html);
      return token;
    });

    text = escapeHtml(text);
    // Inline code `...`
    text = text.replace(/`([^`\n]+)`/g, `<code class="inline-code">$1</code>`);
    // Bold **...**
    text = text.replace(/\*\*([^*\n]+)\*\*/g, `<strong>$1</strong>`);
    // Headings ### ...
    text = text.replace(/^###\s+(.+)$/gm, `<strong style="display:block; margin-top:8px;">$1</strong>`);
    // Line breaks outside code blocks
    text = text.replace(/\r?\n/g, "<br>");

    // Restore protected code blocks without introducing extra <br> tags around them
    codeBlocks.forEach((block, i) => {
      const token = `@@EDUMATE_CODE_${i}@@`;
      text = text.replace(new RegExp(`(?:<br>)?${token}(?:<br>)?`), block);
    });
    return text;
  }

  async function copyToClipboard(text, successMsg = "Copied to clipboard!") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(successMsg, "success");
    } catch (_) {
      showToast("Copy failed. Please select and copy manually.", "error");
    }
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("edumate_theme", next);
    updateThemeButtons();
  }

  function updateThemeButtons() {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.title = isDark ? "Switch to Light Mode" : "Switch to Dark Mode";
      btn.innerHTML = isDark ? icons.sun : icons.moon;
    });
  }

  function formatDateShort(isoStr) {
    if (!isoStr) return "";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return isoStr;
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return "";
    const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
    if (diffSec < 60) return "Just now";
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
    return `${Math.floor(diffSec / 86400)}d ago`;
  }

  function getInitials(name) {
    const parts = (name || "S").trim().split(/\s+/);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return parts[0].slice(0, 2).toUpperCase();
  }

  // Crisp inline SVG icon library
  const icons = {
    spark: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3L12 3z"/></svg>`,
    dashboard: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>`,
    doubt: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
    quiz: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>`,
    planner: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>`,
    progress: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>`,
    profile: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`,
    logout: `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>`,
    menu: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/></svg>`,
    sun: `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>`,
    moon: `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`,
    trash: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`,
    clock: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
    code: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>`,
    tutor: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg>`,
    notes: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>`,
    pdf: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>`,
    history: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
    copy: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    download: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
    bell: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`,
  };

  async function logout() {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch (_) {
      // ignore
    }
    window.location.href = "/login";
  }

  /**
   * Populate sidebar navigation, topbar, AI status pill, and user info
   * across all authenticated pages.
   */
  async function initAppShell(activeNav, pageTitle) {
    const sidebarEl = document.getElementById("app-sidebar");
    const topbarEl = document.getElementById("app-topbar");
    const backdropEl = document.getElementById("sidebar-backdrop");

    if (sidebarEl) {
      const aiSuite = [
        { key: "dashboard", label: "Dashboard", href: "/dashboard", icon: icons.dashboard },
        { key: "doubt-solver", label: "AI Doubt Solver", href: "/doubt-solver", icon: icons.doubt },
        { key: "personal-tutor", label: "AI Personal Tutor", href: "/personal-tutor", icon: icons.tutor },
        { key: "code-debugger", label: "AI Code Debugger", href: "/code-debugger", icon: icons.code },
      ];
      const studyTools = [
        { key: "quiz-generator", label: "Quiz Generator", href: "/quiz-generator", icon: icons.quiz },
        { key: "notes-generator", label: "Smart Notes", href: "/notes-generator", icon: icons.notes },
        { key: "pdf-assistant", label: "PDF Assistant", href: "/pdf-assistant", icon: icons.pdf },
        { key: "study-planner", label: "Study Planner", href: "/study-planner", icon: icons.planner },
      ];
      const insightsAccount = [
        { key: "progress", label: "Performance", href: "/progress", icon: icons.progress },
        { key: "chat-history", label: "AI Chat History", href: "/chat-history", icon: icons.history },
        { key: "profile", label: "Profile & Settings", href: "/profile", icon: icons.profile },
      ];

      const renderGroup = (items) =>
        items
          .map(
            (l) => `
          <a href="${l.href}" class="sidebar-link ${activeNav === l.key ? "active" : ""}">
            ${l.icon}
            <span>${l.label}</span>
          </a>`
          )
          .join("");

      sidebarEl.innerHTML = `
        <div class="sidebar-header">
          <a href="/dashboard" class="brand-logo">
            <span class="brand-icon">${icons.spark}</span>
            <span>EduMate <span class="gradient-text">AI</span></span>
          </a>
        </div>
        <nav class="sidebar-nav">
          <div class="nav-section-label">AI Learning Suite</div>
          ${renderGroup(aiSuite)}
          <div class="nav-section-label" style="margin-top: 10px;">Study Tools</div>
          ${renderGroup(studyTools)}
          <div class="nav-section-label" style="margin-top: 10px;">Insights & Account</div>
          ${renderGroup(insightsAccount)}
        </nav>
        <div class="sidebar-footer">
          <button id="logout-btn" class="sidebar-link" style="width:100%; border:none; background:none; cursor:pointer; color: var(--danger);">
            ${icons.logout}
            <span>Sign Out</span>
          </button>
        </div>
      `;

      const logoutBtn = document.getElementById("logout-btn");
      if (logoutBtn) logoutBtn.addEventListener("click", logout);
    }

    if (topbarEl) {
      topbarEl.innerHTML = `
        <div class="topbar-left">
          <button id="mobile-menu-toggle" class="mobile-menu-btn" aria-label="Open menu">
            ${icons.menu}
          </button>
          <span class="topbar-title">${escapeHtml(pageTitle)}</span>
        </div>
        <div class="topbar-right">
          <div id="ai-status-pill" class="ai-status-pill" title="Checking AI status...">
            <span class="status-dot demo"></span>
            <span class="status-text">Checking AI...</span>
          </div>
          <button class="btn btn-ghost btn-sm" data-theme-toggle aria-label="Toggle theme"></button>
          <a href="/profile" class="user-chip" id="topbar-user-chip">
            <span class="user-avatar" id="topbar-avatar">S</span>
            <span id="topbar-username">Student</span>
          </a>
        </div>
      `;
    }

    // Bind theme & mobile menu
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", toggleTheme);
    });
    updateThemeButtons();

    const menuBtn = document.getElementById("mobile-menu-toggle");
    if (menuBtn && sidebarEl && backdropEl) {
      const closeMenu = () => {
        sidebarEl.classList.remove("open");
        backdropEl.classList.remove("open");
      };
      menuBtn.addEventListener("click", () => {
        sidebarEl.classList.toggle("open");
        backdropEl.classList.toggle("open");
      });
      backdropEl.addEventListener("click", closeMenu);
    }

    // Fetch authenticated user & AI status
    try {
      const me = await apiFetch("/api/auth/me");
      const user = me.user;
      const ai = me.ai_status;

      const avatarEl = document.getElementById("topbar-avatar");
      const nameEl = document.getElementById("topbar-username");
      if (avatarEl) avatarEl.textContent = getInitials(user.full_name);
      if (nameEl) nameEl.textContent = user.full_name.split(" ")[0];

      const pill = document.getElementById("ai-status-pill");
      if (pill && ai) {
        pill.title = ai.message;
        pill.innerHTML = ai.configured
          ? `<span class="status-dot live"></span><span class="status-text">Live AI (${escapeHtml(ai.provider)})</span>`
          : `<span class="status-dot demo"></span><span class="status-text">Safe Demo Mode</span>`;
      }

      const demoBanner = document.getElementById("demo-mode-banner");
      if (demoBanner && ai && ai.demo_mode) {
        demoBanner.style.display = "flex";
        demoBanner.innerHTML = `
          <div>
            <strong>Safe Demo Mode Active:</strong> ${escapeHtml(ai.message)}
          </div>
        `;
      }

      return me;
    } catch (err) {
      return null;
    }
  }

  return {
    apiFetch,
    escapeHtml,
    formatRichText,
    copyToClipboard,
    showToast,
    toggleTheme,
    updateThemeButtons,
    formatDateShort,
    formatRelativeTime,
    getInitials,
    initAppShell,
    logout,
    icons,
  };
})();

document.addEventListener("DOMContentLoaded", () => {
  // Bind theme toggles on public pages (landing, login, register)
  document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
    btn.addEventListener("click", EduMate.toggleTheme);
  });
  EduMate.updateThemeButtons();
});
