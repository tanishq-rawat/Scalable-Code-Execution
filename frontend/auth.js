const API_BASE = "http://localhost:8000/api/v1";

// ---- Token Management ----

function saveAuth(authData) {
    localStorage.setItem("access_token", authData.tokens.access_token);
    localStorage.setItem("refresh_token", authData.tokens.refresh_token);
    localStorage.setItem("user", JSON.stringify(authData.user));
}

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

function isLoggedIn() {
    return !!getAccessToken();
}

async function authFetch(url, options = {}) {
    const token = getAccessToken();
    if (token) {
        options.headers = options.headers || {};
        options.headers["Authorization"] = `Bearer ${token}`;
    }

    let res = await fetch(url, options);

    // If 401, try refreshing
    if (res.status === 401 && getRefreshToken()) {
        const refreshed = await tryRefresh();
        if (refreshed) {
            options.headers["Authorization"] = `Bearer ${getAccessToken()}`;
            res = await fetch(url, options);
        } else {
            clearAuth();
            window.location.href = "/login.html";
            return res;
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
    if (!userArea) return;
    const user = getUser();
    if (user) {
        let links = `<a href="/profile.html" class="nav-link">${_escapeHtml(user.display_name)}</a>`;
        if (user.is_admin) links += `<a href="/admin.html" class="nav-link admin-link">Admin</a>`;
        links += `<button class="btn btn-sm btn-logout" onclick="clearAuth();location.reload();">Logout</button>`;
        userArea.innerHTML = links;
    } else {
        userArea.innerHTML = `<a href="/login.html" class="btn btn-sm btn-primary">Login</a>`;
    }
}

function _escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

// ---- Auth Page Logic ----

// Tab switching
document.querySelectorAll(".auth-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
        document.querySelectorAll(".auth-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");

        const target = tab.dataset.tab;
        document.getElementById("loginForm").style.display = target === "login" ? "block" : "none";
        document.getElementById("signupForm").style.display = target === "signup" ? "block" : "none";
    });
});

// Login
document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorEl = document.getElementById("loginError");
    errorEl.style.display = "none";

    const email = document.getElementById("loginEmail").value;
    const password = document.getElementById("loginPassword").value;

    try {
        const res = await fetch(`${API_BASE}/auth/login`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password }),
        });

        if (!res.ok) {
            const err = await res.json();
            errorEl.textContent = err.detail || "Login failed";
            errorEl.style.display = "block";
            return;
        }

        const data = await res.json();
        saveAuth(data);
        window.location.href = "/";
    } catch (err) {
        errorEl.textContent = "Network error";
        errorEl.style.display = "block";
    }
});

// Signup
document.getElementById("signupForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorEl = document.getElementById("signupError");
    errorEl.style.display = "none";

    const display_name = document.getElementById("signupName").value;
    const email = document.getElementById("signupEmail").value;
    const password = document.getElementById("signupPassword").value;

    try {
        const res = await fetch(`${API_BASE}/auth/signup`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password, display_name }),
        });

        if (!res.ok) {
            const err = await res.json();
            errorEl.textContent = err.detail || "Signup failed";
            errorEl.style.display = "block";
            return;
        }

        const data = await res.json();
        saveAuth(data);
        window.location.href = "/";
    } catch (err) {
        errorEl.textContent = "Network error";
        errorEl.style.display = "block";
    }
});

// Google OAuth callback
window.handleGoogleCallback = async function (response) {
    try {
        const res = await fetch(`${API_BASE}/auth/google`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ credential: response.credential }),
        });

        if (!res.ok) {
            const err = await res.json();
            alert(err.detail || "Google login failed");
            return;
        }

        const data = await res.json();
        saveAuth(data);
        window.location.href = "/";
    } catch (err) {
        alert("Google login failed: " + err.message);
    }
};

// Redirect if already logged in
if (isLoggedIn()) {
    window.location.href = "/";
}
