"use strict";

const API_BASE = "http://127.0.0.1:8001/api";
const PAGE_SIZE = 50;

let currentOffset = 0;
let totalPredictions = 0;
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
        await loadPredictions();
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
        "resetFiltersButton",
        "predictionsTableBody",
        "totalPredictions",
        "visiblePredictions",
        "batchPredictions",
        "processedRecords",
        "tableInfo",
        "pageInfo",
        "prevPageButton",
        "nextPageButton",
        "predictionsMessage",
        "emptyState"
    ];

    ids.forEach(id => {
        elements[id] = document.getElementById(id);
    });
}

function bindEvents() {
    elements.logoutButton.addEventListener("click", logout);
    elements.refreshButton.addEventListener("click", () => loadPredictions());

    elements.searchInput.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            currentOffset = 0;
            loadPredictions();
        }
    });

    elements.resetFiltersButton.addEventListener("click", resetFilters);

    elements.prevPageButton.addEventListener("click", () => {
        if (currentOffset >= PAGE_SIZE) {
            currentOffset -= PAGE_SIZE;
            loadPredictions();
        }
    });

    elements.nextPageButton.addEventListener("click", () => {
        if (currentOffset + PAGE_SIZE < totalPredictions) {
            currentOffset += PAGE_SIZE;
            loadPredictions();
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

async function loadPredictions() {
    setLoading(true);
    clearMessage();

    try {
        const params = new URLSearchParams();

        const search = elements.searchInput.value.trim();
        if (search) params.set("search", search);

        params.set("limit", PAGE_SIZE);
        params.set("offset", currentOffset);

        const data = await apiRequest(
            `/admin/predictions?${params.toString()}`
        );

        currentItems = Array.isArray(data.items) ? data.items : [];
        totalPredictions = Number(data.total) || 0;

        renderPredictions();
        updateStatistics();
        updatePagination();

    } catch (error) {
        console.error("Ошибка загрузки прогнозов:", error);

        elements.predictionsTableBody.innerHTML = `
            <tr>
                <td colspan="6" class="table-message error-text">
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

function renderPredictions() {
    if (totalPredictions === 0) {
        elements.predictionsTableBody.innerHTML = "";
        elements.emptyState.hidden = false;
        return;
    }

    elements.emptyState.hidden = true;

    if (currentItems.length === 0) {
        elements.predictionsTableBody.innerHTML = `
            <tr>
                <td colspan="6" class="table-message">
                    По заданным условиям ничего не найдено.
                </td>
            </tr>
        `;
        return;
    }

    elements.predictionsTableBody.innerHTML = currentItems
        .map(renderRow)
        .join("");
}

function renderRow(item) {
    const isBatch = Boolean(item.is_batch);

    const typeLabel = isBatch ? "Пакетная" : "Одиночная";
    const typeClass = isBatch ? "type-batch" : "type-single";

    const processed = renderProcessed(item);

    const modelLabel = item.model_version
        ? escapeHTML(item.model_version)
        : "—";

    return `
        <tr>
            <td class="user-id">
                ${isBatch ? `#P${item.id}` : `#${item.id}`}
            </td>

            <td>
                <div class="user-name-cell">
                    <span class="user-avatar">
                        ${escapeHTML((item.username || "?").charAt(0).toUpperCase())}
                    </span>
                    <span class="user-name">
                        ${escapeHTML(item.username || "—")}
                    </span>
                </div>
            </td>

            <td>
                <span>${formatDate(item.created_at)}</span>
            </td>

            <td>
                <span class="prediction-model">${modelLabel}</span>
            </td>

            <td>
                <span class="prediction-type ${typeClass}">
                    ${typeLabel}
                </span>
            </td>

            <td>
                ${processed}
            </td>
        </tr>
    `;
}

function renderProcessed(item) {
    if (!item.is_batch) {
        return `
            <span class="prediction-count">
                1 <span class="count-sub">запись</span>
            </span>
        `;
    }

    const total = Number(item.batch_total || 0);
    const successful = Number(item.batch_successful || 0);
    const failed = Number(item.batch_failed || 0);

    const parts = [`${formatNumber(total)} ${pluralizeRecords(total)}`];

    if (failed > 0) {
        parts.push(
            `<span class="count-sub">успешно ${formatNumber(successful)}, ошибок ${formatNumber(failed)}</span>`
        );
    } else if (successful > 0) {
        parts.push(
            `<span class="count-sub">все успешно</span>`
        );
    }

    return `
        <span class="prediction-count">
            ${parts.join(" · ")}
        </span>
    `;
}

// ======================================================
// STATISTICS
// ======================================================

function updateStatistics() {
    elements.totalPredictions.textContent = formatNumber(totalPredictions);
    elements.visiblePredictions.textContent = formatNumber(currentItems.length);

    const batchItems = currentItems.filter(item => item.is_batch);
    elements.batchPredictions.textContent = formatNumber(batchItems.length);

    const processed = currentItems.reduce((acc, item) => {
        if (item.is_batch) {
            return acc + Number(item.batch_total || 0);
        }
        return acc + 1;
    }, 0);

    elements.processedRecords.textContent = formatNumber(processed);
}

// ======================================================
// PAGINATION
// ======================================================

function updatePagination() {
    const currentPage = Math.floor(currentOffset / PAGE_SIZE) + 1;
    const totalPages = Math.max(1, Math.ceil(totalPredictions / PAGE_SIZE));

    elements.pageInfo.textContent = `Страница ${currentPage} из ${totalPages}`;

    elements.prevPageButton.disabled = currentOffset === 0;
    elements.nextPageButton.disabled =
        currentOffset + PAGE_SIZE >= totalPredictions;

    if (totalPredictions === 0) {
        elements.tableInfo.textContent = "Прогнозов не найдено";
        return;
    }

    const first = currentOffset + 1;
    const last = Math.min(currentOffset + currentItems.length, totalPredictions);

    elements.tableInfo.textContent = `Показано ${first}–${last} из ${totalPredictions}`;
}

// ======================================================
// FILTERS
// ======================================================

function resetFilters() {
    elements.searchInput.value = "";
    currentOffset = 0;
    loadPredictions();
}

// ======================================================
// HELPERS
// ======================================================

function setLoading(isLoading) {
    elements.refreshButton.disabled = isLoading;
    elements.refreshButton.classList.toggle("is-loading", isLoading);
}

function showMessage(message, type = "success") {
    elements.predictionsMessage.textContent = message;
    elements.predictionsMessage.className = `users-message visible ${type}`;
}

function clearMessage() {
    elements.predictionsMessage.textContent = "";
    elements.predictionsMessage.className = "users-message";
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

function pluralizeRecords(count) {
    const n = Math.abs(Number(count)) % 100;
    const n1 = n % 10;

    if (n > 10 && n < 20) return "записей";
    if (n1 > 1 && n1 < 5) return "записи";
    if (n1 === 1) return "запись";
    return "записей";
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