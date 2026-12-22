/**
 * Browser Web Push subscription client for Arugil V2.3 Background Commute Alerts.
 *
 * Gracefully degrades to read-only / unavailable on static mirrors (GitHub Pages),
 * unsupported browsers, or when server VAPID keys are not configured yet.
 */

export function urlBase64ToUint8Array(base64String) {
  const norm = String(base64String || "")
    .replace(/-/g, "+")
    .replace(/_/g, "/");
  const pad = norm.length % 4 === 0 ? "" : "=".repeat(4 - (norm.length % 4));
  const raw = atob(norm + pad);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) {
    out[i] = raw.charCodeAt(i);
  }
  return out;
}

export async function getPushSupportStatus(fetchImpl = null) {
  const browserSupported =
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window;

  const fn = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!fn) {
    return {
      supported: browserSupported,
      enabled: false,
      subscribed: false,
      vapidPublicKey: null,
      offline: true,
    };
  }

  let serverData = null;
  try {
    const resp = await fn("/api/push", { headers: { Accept: "application/json" } });
    if (resp.ok) serverData = await resp.json();
  } catch (_) {}

  if (!serverData || serverData.schema_version !== "arugil-push/v1") {
    return {
      supported: browserSupported,
      enabled: false,
      subscribed: false,
      vapidPublicKey: null,
      offline: true,
    };
  }

  let subscribed = false;
  if (browserSupported) {
    try {
      const reg = await navigator.serviceWorker.ready;
      const existing = await reg.pushManager.getSubscription();
      subscribed = Boolean(existing);
    } catch (_) {}
  }

  return {
    supported: browserSupported,
    enabled: Boolean(serverData.enabled && serverData.vapidPublicKey),
    subscribed,
    vapidPublicKey: serverData.vapidPublicKey || null,
    permission: browserSupported ? Notification.permission : "default",
    offline: false,
  };
}

export async function subscribeToCommuteAlerts({
  vapidPublicKey,
  routes = [],
  corridors = [],
  peakWindow = "both",
  lang = "en",
}) {
  if (
    typeof window === "undefined" ||
    !("serviceWorker" in navigator) ||
    !("PushManager" in window) ||
    !("Notification" in window)
  ) {
    return { ok: false, error: "Push notifications not supported in this browser." };
  }

  const perm = await Notification.requestPermission();
  if (perm !== "granted") {
    return { ok: false, error: "Notification permission declined." };
  }

  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
    });
  }

  const resp = await fetch("/api/push", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({
      action: "subscribe",
      subscription: sub.toJSON(),
      routes,
      corridors,
      peakWindow,
      lang,
    }),
  });
  const data = await resp.json().catch(() => null);
  if (!resp.ok) {
    return { ok: false, error: data?.error || `HTTP ${resp.status}` };
  }
  return { ok: true, subId: data?.subId || "" };
}

export async function unsubscribeFromCommuteAlerts() {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) {
    return { ok: true };
  }
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      const endpoint = sub.endpoint;
      await sub.unsubscribe();
      await fetch("/api/push", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "unsubscribe", endpoint }),
      }).catch(() => null);
    }
    return { ok: true };
  } catch (err) {
    return { ok: false, error: String(err?.message || err) };
  }
}
