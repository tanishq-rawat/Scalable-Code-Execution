const API_BASE = "http://localhost:8000/api/v1";
const POLL_INTERVAL_MS = 1500;

// ---- Auth helpers (shared with auth.js via localStorage) ----

function getAccessToken() {
    return localStorage.getItem("access_token");
}

function getRefreshToken() {
    return localStorage.getItem("refresh_token");
}

function getUser() {
    const raw = localStorage.getItem("user");
    return raw ? JSON.parse(raw) : null;
}

function clearAuth() {
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    localStorage.removeItem("user");
}

async function authFetch(url, options = {}) {
    const token = getAccessToken();
    if (token) {
        options.headers = options.headers || {};
        options.headers["Authorization"] = `Bearer ${token}`;
    }

    let res = await fetch(url, options);

    if (res.status === 401 && getRefreshToken()) {
        const refreshed = await tryRefresh();
        if (refreshed) {
            options.headers["Authorization"] = `Bearer ${getAccessToken()}`;
            res = await fetch(url, options);
        } else {
            clearAuth();
            renderUserArea();
        }
    }

    return res;
}

async function tryRefresh() {
    try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ refresh_token: getRefreshToken() }),
        });
        if (!res.ok) return false;
        const tokens = await res.json();
        localStorage.setItem("access_token", tokens.access_token);
        localStorage.setItem("refresh_token", tokens.refresh_token);
        return true;
    } catch {
        return false;
    }
}

function renderUserArea() {
    const userArea = document.getElementById("userArea");
    const user = getUser();
    if (user) {
        let links = `<a href="/profile.html" class="nav-link">${escapeHtml(user.display_name)}</a>`;
        if (user.is_admin) links += `<a href="/admin.html" class="nav-link admin-link">Admin</a>`;
        links += `<button class="btn btn-sm btn-logout" onclick="logout()">Logout</button>`;
        userArea.innerHTML = links;
    } else {
        userArea.innerHTML = `<a href="/login.html" class="btn btn-sm btn-primary">Login</a>`;
    }
}

function logout() {
    clearAuth();
    renderUserArea();
}

const BOILERPLATE = {
    python: 'print("Hello, World!")',
    java: 'public class solution {\n    public static void main(String[] args) {\n        System.out.println("Hello, World!");\n    }\n}',
    cpp: '#include <iostream>\nusing namespace std;\n\nint main() {\n    cout << "Hello, World!" << endl;\n    return 0;\n}',
    javascript: 'console.log("Hello, World!");',
};

const TERMINAL_STATUSES = new Set([
    "COMPLETED",
    "ACCEPTED",
    "WRONG_ANSWER",
    "FAILED",
    "TIMEOUT",
    "COMPILATION_ERROR",
    "RUNTIME_ERROR",
]);

// DOM elements
const languageSelect = document.getElementById("language");
const codeEditor = document.getElementById("codeEditor");
const submitBtn = document.getElementById("submitBtn");
const btnText = submitBtn.querySelector(".btn-text");
const btnLoading = submitBtn.querySelector(".btn-loading");
const statusBadge = document.getElementById("statusBadge");
const resultPanel = document.getElementById("resultPanel");
const metricsPanel = document.getElementById("metricsPanel");
const exitCodeEl = document.getElementById("exitCode");
const execTimeEl = document.getElementById("execTime");
const memUsageEl = document.getElementById("memUsage");
const submissionsBody = document.getElementById("submissionsBody");

let currentPollTimer = null;

// Language change -> update boilerplate
languageSelect.addEventListener("change", () => {
    codeEditor.value = BOILERPLATE[languageSelect.value] || "";
});

// Tab support in editor
codeEditor.addEventListener("keydown", (e) => {
    if (e.key === "Tab") {
        e.preventDefault();
        const start = codeEditor.selectionStart;
        const end = codeEditor.selectionEnd;
        codeEditor.value =
            codeEditor.value.substring(0, start) +
            "    " +
            codeEditor.value.substring(end);
        codeEditor.selectionStart = codeEditor.selectionEnd = start + 4;
    }
});

// Submit code
submitBtn.addEventListener("click", async () => {
    const sourceCode = codeEditor.value.trim();
    if (!sourceCode) return;

    setLoading(true);
    clearOutput();

    try {
        const res = await authFetch(`${API_BASE}/submissions`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                language: languageSelect.value,
                source_code: sourceCode,
            }),
        });

        if (!res.ok) {
            const err = await res.json();
            showError(err.detail || "Submission failed");
            setLoading(false);
            return;
        }

        const data = await res.json();
        updateStatus(data.status);
        startPolling(data.id);
        loadSubmissions();
    } catch (e) {
        showError("Network error: " + e.message);
        setLoading(false);
    }
});

function startPolling(submissionId) {
    if (currentPollTimer) clearInterval(currentPollTimer);

    currentPollTimer = setInterval(async () => {
        try {
            const res = await fetch(`${API_BASE}/submissions/${submissionId}`);
            if (!res.ok) return;

            const data = await res.json();
            updateStatus(data.status);

            if (TERMINAL_STATUSES.has(data.status)) {
                clearInterval(currentPollTimer);
                currentPollTimer = null;
                setLoading(false);
                showResult(data);
                loadSubmissions();
            }
        } catch (e) {
            // Silently retry
        }
    }, POLL_INTERVAL_MS);
}

function updateStatus(status) {
    statusBadge.style.display = "inline-block";
    statusBadge.textContent = status;
    statusBadge.className = "badge badge-" + status.toLowerCase();
}

function showResult(data) {
    const result = data.execution_result;
    if (!result) {
        resultPanel.innerHTML = '<span class="stderr">No execution result available</span>';
        return;
    }

    let html = "";
    if (result.stdout) {
        html += `<div class="stdout">${escapeHtml(result.stdout)}</div>`;
    }
    if (result.stderr) {
        html += `<div class="stderr">${escapeHtml(result.stderr)}</div>`;
    }
    if (result.error_message && !result.stderr) {
        html += `<div class="stderr">${escapeHtml(result.error_message)}</div>`;
    }
    if (!html) {
        html = '<span class="placeholder-text">No output</span>';
    }

    resultPanel.innerHTML = html;

    // Show metrics
    metricsPanel.style.display = "flex";
    exitCodeEl.textContent = result.exit_code ?? "-";
    execTimeEl.textContent =
        result.execution_time_ms != null
            ? result.execution_time_ms.toFixed(1) + " ms"
            : "-";
    memUsageEl.textContent =
        result.memory_used_mb != null
            ? result.memory_used_mb.toFixed(2) + " MB"
            : "-";
}

function showError(message) {
    resultPanel.innerHTML = `<div class="stderr">${escapeHtml(message)}</div>`;
}

function clearOutput() {
    resultPanel.innerHTML = '<div class="placeholder-text">Running...</div>';
    metricsPanel.style.display = "none";
}

function setLoading(loading) {
    submitBtn.disabled = loading;
    btnText.style.display = loading ? "none" : "inline";
    btnLoading.style.display = loading ? "inline" : "none";
}

async function loadSubmissions() {
    try {
        const res = await fetch(`${API_BASE}/submissions?page=1&page_size=10`);
        if (!res.ok) return;

        const data = await res.json();

        if (!data.submissions.length) {
            submissionsBody.innerHTML =
                '<tr><td colspan="5" class="empty-row">No submissions yet</td></tr>';
            return;
        }

        submissionsBody.innerHTML = data.submissions
            .map(
                (s) => `
            <tr>
                <td class="id-cell">${s.id.substring(0, 8)}...</td>
                <td>${s.language}</td>
                <td><span class="badge badge-${s.status.toLowerCase()}">${s.status}</span></td>
                <td>${new Date(s.created_at).toLocaleTimeString()}</td>
                <td><a class="view-link" onclick="viewSubmission('${s.id}')">View</a></td>
            </tr>`
            )
            .join("");
    } catch (e) {
        // Silently fail
    }
}

async function viewSubmission(id) {
    try {
        const res = await fetch(`${API_BASE}/submissions/${id}`);
        if (!res.ok) return;

        const data = await res.json();
        updateStatus(data.status);
        if (TERMINAL_STATUSES.has(data.status)) {
            showResult(data);
        }
    } catch (e) {
        // Silently fail
    }
}

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

// Initial load
renderUserArea();
loadSubmissions();
