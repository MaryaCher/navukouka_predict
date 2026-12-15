"use strict";

const API_BASE = "http://127.0.0.1:8001/api";
const PAGE_SIZE = 50;

let currentOffset = 0;
let totalModels = 0;
let currentItems = [];

const elements = {};

document.addEventListener("DOMContentLoaded", init);

// ======================================================
// INIT
// ======================================================

async function init() {
    cacheElements();
    bindEvents();

    if (!sessionStorage.getItem("access_token")) {
        window.location.replace("login.html");
        return;
    }

    try {
        await checkAdminAccess();
        await loadModels();
    } catch (error) {
        console.error(error);
        showMessage(error.message || "Не удалось загрузить страницу.", "error");
    }
}

function cacheElements() {
    const ids = [
        "logoutButton",
        "refreshButton",
        "searchInput",
        "statusFilter",
        "resetFiltersButton",
        "modelsTableBody",
        "totalModels",
        "readyModels",
        "visibleModels",
        "uniqueOwners",
        "tableInfo",
        "pageInfo",
        "prevPageButton",
        "nextPageButton",
        "modelsMessage",
        "emptyState"
    ];

    ids.forEach(id => {
        elements[id] = document.getElementById(id);
    });
}

function bindEvents() {
    elements.logoutButton.addEventListener("click", logout);
    elements.refreshButton.addEventListener("click", () => loadModels());

    elements.searchInput.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            currentOffset = 0;
            loadModels();
        }
    });

    elements.statusFilter.addEventListener("change", () => {
        currentOffset = 0;
        loadModels();
    });

    elements.resetFiltersButton.addEventListener("click", resetFilters);

    elements.prevPageButton.addEventListener("click", () => {
        if (currentOffset >= PAGE_SIZE) {
            currentOffset -= PAGE_SIZE;
            loadModels();
        }
    });

    elements.nextPageButton.addEventListener("click", () => {
        if (currentOffset + PAGE_SIZE < totalModels) {
            currentOffset += PAGE_SIZE;
            loadModels();
        }
    });
}

// ======================================================
// AUTHORIZATION
// ======================================================

async function checkAdminAccess() {
    const response = await apiRequest("/auth/me");

    if (response.role !== "admin") {
        window.location.replace("login.html");
        throw new Error("Доступ разрешён только администраторам.");
    }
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
        window.location.replace("login.html");
        throw new Error("Требуется авторизация");
    }

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(data.detail || `Ошибка сервера: ${response.status}`);
    }

    return data;
}

// ======================================================
// LOAD
// ======================================================

async function loadModels() {
    setLoading(true);
    clearMessage();

    try {
        const params = new URLSearchParams();

        const search = elements.searchInput.value.trim();
        const status = elements.statusFilter.value;

        if (search) params.set("search", search);
        if (status) params.set("status", status);

        params.set("limit", PAGE_SIZE);
        params.set("offset", currentOffset);

        const data = await apiRequest(`/admin/models?${params.toString()}`);

        currentItems = Array.isArray(data.items) ? data.items : [];
        totalModels = Number(data.total) || 0;

        renderModels();
        updateStatistics();
        updatePagination();

    } catch (error) {
        console.error("Ошибка загрузки моделей:", error);

        elements.modelsTableBody.innerHTML = `
            <tr>
                <td colspan="7" class="table-message error-text">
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
// RENDER
// ======================================================

function renderModels() {
    if (totalModels === 0) {
        elements.modelsTableBody.innerHTML = "";
        elements.emptyState.hidden = false;
        return;
    }

    elements.emptyState.hidden = true;

    if (currentItems.length === 0) {
        elements.modelsTableBody.innerHTML = `
            <tr>
                <td colspan="7" class="table-message">
                    По заданным условиям ничего не найдено.
                </td>
            </tr>
        `;
        return;
    }

    elements.modelsTableBody.innerHTML = currentItems
        .map(renderRow)
        .join("");
}

function renderRow(model) {
    const normalizedStatus = String(model.status || "").toLowerCase();
    const statusLabel = translateStatus(normalizedStatus);
    const statusClass = getStatusClass(normalizedStatus);

    const metricsHtml = renderMetrics(model.metrics);

    return `
        <tr>
            <td class="user-id">#${model.id}</td>

            <td>
                <span class="model-version">${escapeHTML(model.version || "—")}</span>
            </td>

            <td>
                <div class="user-name-cell">
                    <span class="user-avatar">
                        ${escapeHTML((model.username || "?").charAt(0).toUpperCase())}
                    </span>
                    <span class="user-name">
                        ${escapeHTML(model.username || "—")}
                    </span>
                </div>
            </td>

            <td>
                <span class="model-target">
                    ${escapeHTML(model.target_column || "—")}
                </span>
            </td>

            <td>
                <span>${formatDate(model.created_at)}</span>
            </td>

            <td>
                <span class="model-status-badge ${statusClass}">
                    ${statusLabel}
                </span>
            </td>

            <td>
                ${metricsHtml}
            </td>
        </tr>
    `;
}

function renderMetrics(metrics) {
    if (!metrics || typeof metrics !== "object") {
        return `<span class="model-metrics-empty">нет данных</span>`;
    }

    const entries = Object.entries(metrics);

    if (entries.length === 0) {
        return `<span class="model-metrics-empty">нет данных</span>`;
    }

    // Показываем до 4 метрик, чтобы не перегружать строку
    const visible = entries.slice(0, 4);

    const chips = visible.map(([name, value]) => `
        <span class="model-metric-chip">
            <span class="metric-name">${escapeHTML(name)}</span>
            <span class="metric-value">${formatMetricValue(value)}</span>
        </span>
    `).join("");

    return `<div class="model-metrics-cell">${chips}</div>`;
}

function getStatusClass(status) {
    if (status === "ready") return "status-ready";
    if (status === "training") return "status-training";
    if (status === "failed") return "status-failed";
    return "status-other";
}

// ======================================================
// STATISTICS
// ======================================================

function updateStatistics() {
    elements.totalModels.textContent = formatNumber(totalModels);
    elements.visibleModels.textContent = formatNumber(currentItems.length);

    const readyCount = currentItems.filter(
        model => String(model.status || "").toLowerCase() === "ready"
    ).length;
    elements.readyModels.textContent = formatNumber(readyCount);

    const uniqueOwners = new Set(
        currentItems.map(model => model.user_id).filter(id => id != null)
    );
    elements.uniqueOwners.textContent = formatNumber(uniqueOwners.size);
}

// ======================================================
// PAGINATION
// ======================================================

function updatePagination() {
    const currentPage = Math.floor(currentOffset / PAGE_SIZE) + 1;
    const totalPages = Math.max(1, Math.ceil(totalModels / PAGE_SIZE));

    elements.pageInfo.textContent = `Страница ${currentPage} из ${totalPages}`;

    elements.prevPageButton.disabled = currentOffset === 0;
    elements.nextPageButton.disabled =
        currentOffset + PAGE_SIZE >= totalModels;

    if (totalModels === 0) {
        elements.tableInfo.textContent = "Моделей не найдено";
        return;
    }

    const first = currentOffset + 1;
    const last = Math.min(currentOffset + currentItems.length, totalModels);

    elements.tableInfo.textContent = `Показано ${first}–${last} из ${totalModels}`;
}

// ======================================================
// FILTERS
// ======================================================

function resetFilters() {
    elements.searchInput.value = "";
    elements.statusFilter.value = "";
    currentOffset = 0;
    loadModels();
}

// ======================================================
// HELPERS
// ======================================================

function setLoading(isLoading) {
    elements.refreshButton.disabled = isLoading;
    elements.refreshButton.classList.toggle("is-loading", isLoading);
}

function showMessage(message, type = "success") {
    elements.modelsMessage.textContent = message;
    elements.modelsMessage.className = `users-message visible ${type}`;
}

function clearMessage() {
    elements.modelsMessage.textContent = "";
    elements.modelsMessage.className = "users-message";
}

function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);

    return date.toLocaleString("ru-RU", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit"
    });
}

function formatNumber(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return new Intl.NumberFormat("ru-RU").format(number);
}

function formatMetricValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    const number = Number(value);
    if (!Number.isFinite(number)) return String(value);

    if (Number.isInteger(number)) return String(number);

    if (Math.abs(number) < 1) {
        return number.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
    }

    return number.toLocaleString("ru-RU", { maximumFractionDigits: 4 });
}

function translateStatus(status) {
    switch (status) {
        case "ready": return "Готова";
        case "training": return "Обучается";
        case "failed": return "Ошибка";
        case "processing": return "Обрабатывается";
        default: return status || "—";
    }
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