const DEFAULT_WS_PATH = "/ws";

function normalizeWebSocketUrl(rawUrl: string): string {
    const trimmed = rawUrl.trim();
    if (!trimmed) {
        return trimmed;
    }

    if (trimmed.startsWith("ws://") || trimmed.startsWith("wss://")) {
        return trimmed;
    }

    if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
        const parsed = new URL(trimmed);
        parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
        return parsed.toString();
    }

    if (trimmed.startsWith("/")) {
        const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
        return `${protocol}//${window.location.host}${trimmed}`;
    }

    const parsed = new URL(trimmed, window.location.origin);
    parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    return parsed.toString();
}

export function getWebSocketUrl(): string {
    const configuredUrl = import.meta.env.VITE_WS_URL;
    if (configuredUrl) {
        return normalizeWebSocketUrl(configuredUrl);
    }

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}${DEFAULT_WS_PATH}`;
}
