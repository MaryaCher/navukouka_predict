const API_BASE = "http://127.0.0.1:8001/api";
const PAGE_SIZE = 50;

let currentAdmin = null;
let currentOffset = 0;
let totalUsers = 0;
let currentUsers = [];

const elements = {};

document.addEventListener("DOMContentLoaded", init);

// ======================================================
// INIT
// ======================================================

async function init() {
    cacheElements();
    bindEvents();

    if (!sessionStorage.getItem("access_token")) {
        redirectToLogin();
        return;
    }

    try {
        await checkAdminAccess();
        await loadUsers();
    } catch (error) {
        console.error(error);
        showMessage(
            error.message || "Не удалось загрузить страницу.",
            "error"
        );
    }
}

function cacheElements() {
    const ids = [
        "logoutButton",
        "refreshButton",
        "searchInput",
        "roleFilter",
        "statusFilter",
        "resetFiltersButton",
        "usersTableBody",
        "totalUsers",
        "activeUsers",
        "blockedUsers",
        "adminUsers",
        "tableInfo",
        "pageInfo",
        "prevPageButton",
        "nextPageButton",
        "usersMessage"
    ];

    ids.forEach(id => {
        elements[id] = document.getElementById(id);
    });
}

function bindEvents() {
    elements.logoutButton.addEventListener("click", logout);
    elements.refreshButton.addEventListener("click", () => loadUsers());

    elements.searchInput.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            currentOffset = 0;
            loadUsers();
        }
    });

    elements.roleFilter.addEventListener("change", () => {
        currentOffset = 0;
        loadUsers();
    });

    elements.statusFilter.addEventListener("change", () => {
        currentOffset = 0;
        loadUsers();
    });

    elements.resetFiltersButton.addEventListener("click", resetFilters);

    elements.prevPageButton.addEventListener("click", () => {
        if (currentOffset >= PAGE_SIZE) {
            currentOffset -= PAGE_SIZE;
            loadUsers();
        }
    });

    elements.nextPageButton.addEventListener("click", () => {
        if (currentOffset + PAGE_SIZE < totalUsers) {
            currentOffset += PAGE_SIZE;
            loadUsers();
        }
    });

    elements.usersTableBody.addEventListener("click", handleTableClick);
    elements.usersTableBody.addEventListener("change", handleTableChange);
}

// ======================================================
// AUTHORIZATION
// ======================================================

async function checkAdminAccess() {
    const response = await apiRequest("/auth/me");

    if (response.role !== "admin") {
        redirectToLogin();
        throw new Error("Доступ разрешён только администраторам.");
    }

    currentAdmin = response;
}

function redirectToLogin() {
    window.location.replace("login.html");
}

function logout() {
    sessionStorage.removeItem("access_token");
    sessionStorage.removeItem("user_role");
    window.location.replace("login.html");
}

// ======================================================
// API
// ======================================================

async function apiRequest(endpoint, options = {}) {
    const currentToken = sessionStorage.getItem("access_token");

    const headers = {
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers
    };

    if (currentToken) {
        headers.Authorization = `Bearer ${currentToken}`;
    }

    let response;

    try {
        response = await fetch(`${API_BASE}${endpoint}`, {
            ...options,
            headers
        });
    } catch {
        throw new Error(
            "Не удалось связаться с сервером. Проверь, запущен ли backend и настройки CORS."
        );
    }

    if (response.status === 401 || response.status === 403) {
        sessionStorage.removeItem("access_token");
        sessionStorage.removeItem("user_role");
        redirectToLogin();
        throw new Error("Требуется авторизация");
    }

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(
            data.detail || `Ошибка сервера: ${response.status}`
        );
    }

    return data;
}

// ======================================================
// LOAD USERS
// ======================================================

async function loadUsers() {
    setLoading(true);
    clearMessage();

    try {
        const params = new URLSearchParams();

        const search = elements.searchInput.value.trim();
        const role = elements.roleFilter.value;
        const status = elements.statusFilter.value;

        if (search) params.set("search", search);
        if (role) params.set("role", role);
        if (status !== "") params.set("is_active", status);

        params.set("limit", PAGE_SIZE);
        params.set("offset", currentOffset);

        const data = await apiRequest(`/users?${params.toString()}`);

        currentUsers = data.items || [];
        totalUsers = Number(data.total) || 0;

        renderUsers();
        updatePagination();
        await loadStatistics();

    } catch (error) {
        console.error("Ошибка загрузки пользователей:", error);

        elements.usersTableBody.innerHTML = `
            <tr>
                <td colspan="5" class="table-message error-text">
                    ${escapeHTML(error.message)}
                </td>
            </tr>
        `;

        showMessage(error.message, "error");
    } finally {
        setLoading(false);
    }
}

// ======================================================
// STATISTICS
// ======================================================

async function loadStatistics() {
    try {
        // Внимание: статистика считается по первым 100 пользователям.
        // Для проекта с небольшим числом пользователей этого достаточно.
        // Если пользователей может быть больше 100 — сделайте отдельный
        // эндпоинт GET /users/stats на бэкенде.
        const data = await apiRequest("/users?limit=100&offset=0");
        const users = data.items || [];

        const active = users.filter(user => user.is_active).length;
        const blocked = users.filter(user => !user.is_active).length;
        const admins = users.filter(user => user.role === "admin").length;

        elements.totalUsers.textContent = data.total ?? users.length;
        elements.activeUsers.textContent = active;
        elements.blockedUsers.textContent = blocked;
        elements.adminUsers.textContent = admins;

    } catch (error) {
        console.error("Не удалось загрузить статистику:", error);
    }
}

// ======================================================
// RENDER
// ======================================================

function renderUsers() {
    if (currentUsers.length === 0) {
        elements.usersTableBody.innerHTML = `
            <tr>
                <td colspan="5" class="table-message">
                    Пользователи не найдены.
                </td>
            </tr>
        `;
        return;
    }

    elements.usersTableBody.innerHTML = currentUsers.map(user => {
        const isSelf = currentAdmin && user.id === currentAdmin.id;

        const statusLabel = user.is_active
            ? "Активен"
            : "Заблокирован";

        return `
            <tr>
                <td class="user-id">#${user.id}</td>

                <td>
                    <div class="user-name-cell">
                        <span class="user-avatar">
                            ${escapeHTML(user.username.charAt(0).toUpperCase())}
                        </span>
                        <span class="user-name">
                            ${escapeHTML(user.username)}
                            ${isSelf ? "<small>Вы</small>" : ""}
                        </span>
                    </div>
                </td>

                <td>
                    <select
                        class="role-select ${user.role === "admin" ? "role-admin" : ""}"
                        data-action="role"
                        data-id="${user.id}"
                        aria-label="Роль пользователя ${escapeHTML(user.username)}"
                        ${isSelf ? "disabled" : ""}
                    >
                        <option value="user" ${user.role === "user" ? "selected" : ""}>
                            Пользователь
                        </option>
                        <option value="admin" ${user.role === "admin" ? "selected" : ""}>
                            Администратор
                        </option>
                    </select>
                </td>

                <td>
                    <span class="status-label ${user.is_active ? "status-active" : "status-blocked"}">
                        <span class="status-indicator"></span>
                        ${statusLabel}
                    </span>
                </td>

                <td>
                    <div class="user-actions-cell">
                        <button
                            class="action-button ${user.is_active ? "action-block" : "action-unblock"}"
                            data-action="status"
                            data-id="${user.id}"
                            data-active="${user.is_active}"
                            ${isSelf ? "disabled" : ""}
                        >
                            ${user.is_active ? "Заблокировать" : "Разблокировать"}
                        </button>

                        <button
                            class="action-button action-delete"
                            data-action="delete"
                            data-id="${user.id}"
                            data-username="${escapeHTML(user.username)}"
                            ${isSelf ? "disabled" : ""}
                            title="Удалить пользователя"
                        >
                            Удалить
                        </button>
                    </div>
                </td>
            </tr>
        `;
    }).join("");
}

// ======================================================
// USER ACTIONS
// ======================================================

async function handleTableClick(event) {
    const statusButton = event.target.closest('[data-action="status"]');
    const deleteButton = event.target.closest('[data-action="delete"]');

    if (statusButton) {
        await handleStatusToggle(statusButton);
        return;
    }

    if (deleteButton) {
        await handleDeleteUser(deleteButton);
        return;
    }
}

async function handleStatusToggle(button) {
    const userId = Number(button.dataset.id);
    const currentStatus = button.dataset.active === "true";
    const newStatus = !currentStatus;
    const actionText = newStatus ? "разблокировать" : "заблокировать";

    if (!confirm(`Вы действительно хотите ${actionText} этого пользователя?`)) {
        return;
    }

    button.disabled = true;

    try {
        await apiRequest(`/users/${userId}/status`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: newStatus })
        });

        showMessage(
            newStatus
                ? "Пользователь разблокирован."
                : "Пользователь заблокирован.",
            "success"
        );

        await loadUsers();
    } catch (error) {
        showMessage(error.message, "error");
        button.disabled = false;
    }
}

async function handleDeleteUser(button) {
    const userId = Number(button.dataset.id);
    const username = button.dataset.username;

    if (!confirm(`Удалить пользователя «${username}»? Это действие необратимо.`)) {
        return;
    }

    button.disabled = true;

    try {
        await apiRequest(`/users/${userId}`, {
            method: "DELETE"
        });

        showMessage(`Пользователь «${username}» удалён.`, "success");

        // Если удалили последнего на странице — вернёмся на предыдущую
        if (currentUsers.length === 1 && currentOffset > 0) {
            currentOffset -= PAGE_SIZE;
        }

        await loadUsers();
    } catch (error) {
        showMessage(error.message, "error");
        button.disabled = false;
    }
}

async function handleTableChange(event) {
    const select = event.target.closest('[data-action="role"]');

    if (!select) return;

    const userId = Number(select.dataset.id);
    const newRole = select.value;

    const user = currentUsers.find(item => item.id === userId);

    if (!user) return;

    const oldRole = user.role;

    if (!confirm(
        `Изменить роль пользователя ${user.username} на "${newRole === "admin" ? "Администратор" : "Пользователь"}"?`
    )) {
        select.value = oldRole;
        return;
    }

    select.disabled = true;

    try {
        await apiRequest(`/users/${userId}/role`, {
            method: "PATCH",
            body: JSON.stringify({ role: newRole })
        });

        showMessage("Роль пользователя успешно изменена.", "success");

        await loadUsers();
    } catch (error) {
        select.value = oldRole;
        select.disabled = false;
        showMessage(error.message, "error");
    }
}

// ======================================================
// PAGINATION
// ======================================================

function updatePagination() {
    const currentPage = Math.floor(currentOffset / PAGE_SIZE) + 1;
    const totalPages = Math.max(1, Math.ceil(totalUsers / PAGE_SIZE));

    elements.pageInfo.textContent = `Страница ${currentPage} из ${totalPages}`;

    elements.prevPageButton.disabled = currentOffset === 0;
    elements.nextPageButton.disabled =
        currentOffset + PAGE_SIZE >= totalUsers;

    if (totalUsers === 0) {
        elements.tableInfo.textContent = "Пользователей не найдено";
        return;
    }

    const first = currentOffset + 1;
    const last = Math.min(currentOffset + currentUsers.length, totalUsers);

    elements.tableInfo.textContent =
        `Показано ${first}–${last} из ${totalUsers}`;
}

// ======================================================
// FILTERS
// ======================================================

function resetFilters() {
    elements.searchInput.value = "";
    elements.roleFilter.value = "";
    elements.statusFilter.value = "";

    currentOffset = 0;
    loadUsers();
}

// ======================================================
// UI HELPERS
// ======================================================

function setLoading(isLoading) {
    elements.refreshButton.disabled = isLoading;
    elements.refreshButton.classList.toggle("is-loading", isLoading);
}

function showMessage(message, type = "success") {
    elements.usersMessage.textContent = message;
    elements.usersMessage.className = `users-message visible ${type}`;
}

function clearMessage() {
    elements.usersMessage.textContent = "";
    elements.usersMessage.className = "users-message";
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;"
    })[character]);
}