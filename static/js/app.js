(function () {
    const toastStack = document.getElementById("toastStack");

    const App = {
        async api(url, options = {}) {
            const config = {
                method: options.method || "GET",
                headers: {
                    "Content-Type": "application/json",
                    ...(options.headers || {})
                }
            };
            if (options.body !== undefined) {
                config.body = options.body;
            }

            const response = await fetch(url, config);
            const contentType = response.headers.get("content-type") || "";
            let payload = {};

            if (contentType.includes("application/json")) {
                payload = await response.json();
            } else {
                payload = { message: await response.text() };
            }

            if (!response.ok || payload.success === false) {
                throw new Error(payload.message || `Erro HTTP ${response.status}`);
            }
            return payload;
        },

        toast(message, kind = "info") {
            if (!toastStack) return;
            const node = document.createElement("div");
            node.className = `toast-item toast-${kind}`;
            node.textContent = message;
            toastStack.appendChild(node);
            setTimeout(() => {
                node.remove();
            }, 3800);
        },

        escape(value) {
            if (value === null || value === undefined) return "";
            return String(value)
                .replaceAll("&", "&amp;")
                .replaceAll("<", "&lt;")
                .replaceAll(">", "&gt;")
                .replaceAll('"', "&quot;")
                .replaceAll("'", "&#39;");
        },

        formatBytes(bytes) {
            const num = Number(bytes || 0);
            if (num <= 0) return "0 B";
            const units = ["B", "KB", "MB", "GB", "TB"];
            const idx = Math.min(Math.floor(Math.log(num) / Math.log(1024)), units.length - 1);
            const val = num / Math.pow(1024, idx);
            return `${val.toFixed(2)} ${units[idx]}`;
        },

        formatSpeed(bytesPerSecond) {
            const num = Number(bytesPerSecond || 0);
            if (num <= 0) return "0 B/s";
            return `${App.formatBytes(num)}/s`;
        },

        formatDate(isoDate) {
            if (!isoDate) return "-";
            const parsed = new Date(isoDate);
            if (Number.isNaN(parsed.getTime())) return "-";
            return parsed.toLocaleString("pt-BR");
        },

        statusClass(status) {
            const safe = String(status || "").toLowerCase();
            return `status-${safe}`;
        },

        async refreshStatus() {
            try {
                const data = await App.api("/api/status");
                const status = data.status || {};
                const badge = document.getElementById("globalServerBadge");
                const name = document.getElementById("globalServerName");

                if (!badge || !name) return status;

                if (status.connected) {
                    badge.classList.remove("offline");
                    badge.classList.add("online");
                    badge.textContent = "Online";
                    name.textContent = status.server_name || "Conectado";
                } else {
                    badge.classList.remove("online");
                    badge.classList.add("offline");
                    badge.textContent = "Offline";
                    name.textContent = "Sem conexão";
                }
                return status;
            } catch (_error) {
                return null;
            }
        }
    };

    window.App = App;

    document.addEventListener("DOMContentLoaded", () => {
        App.refreshStatus();
        setInterval(() => {
            App.refreshStatus();
        }, 10000);
    });
})();
