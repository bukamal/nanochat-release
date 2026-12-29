interface Env {
  SUPABASE_URL: string;
  SUPABASE_PUBLISHABLE_KEY: string;
  SUPABASE_SERVICE_ROLE_KEY: string;
  ALLOWED_ORIGIN: string;
  FIREBASE_PROJECT_ID?: string;
  FIREBASE_CLIENT_EMAIL?: string;
  FIREBASE_PRIVATE_KEY?: string;
}

interface PushEvent {
  id: string;
  user_id: string;
  kind: string;
  actor_id: string | null;
  peer_id: string | null;
  priority: string;
  attempts: number;
}

interface DeviceToken {
  token: string;
}

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
  });

function serviceHeaders(env: Env): Record<string, string> {
  return {
    apikey: env.SUPABASE_SERVICE_ROLE_KEY,
    Authorization: `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}`,
    "Content-Type": "application/json",
  };
}

function base64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function jsonBase64Url(value: unknown): string {
  return base64Url(new TextEncoder().encode(JSON.stringify(value)));
}

let cachedGoogleToken: { token: string; expiresAt: number } | null = null;

async function getGoogleAccessToken(env: Env): Promise<string> {
  if (cachedGoogleToken && cachedGoogleToken.expiresAt > Date.now()) return cachedGoogleToken.token;
  if (!env.FIREBASE_PROJECT_ID || !env.FIREBASE_CLIENT_EMAIL || !env.FIREBASE_PRIVATE_KEY) {
    throw new Error("Firebase service account secrets are missing");
  }
  const now = Math.floor(Date.now() / 1000);
  const header = jsonBase64Url({ alg: "RS256", typ: "JWT" });
  const claims = jsonBase64Url({
    iss: env.FIREBASE_CLIENT_EMAIL,
    scope: "https://www.googleapis.com/auth/firebase.messaging",
    aud: "https://oauth2.googleapis.com/token",
    iat: now,
    exp: now + 3600,
  });
  const pem = env.FIREBASE_PRIVATE_KEY
    .replace(/\\n/g, "\n")
    .replace(/-----BEGIN PRIVATE KEY-----/g, "")
    .replace(/-----END PRIVATE KEY-----/g, "")
    .replace(/\s+/g, "");
  const binary = Uint8Array.from(atob(pem), (char) => char.charCodeAt(0));
  const key = await crypto.subtle.importKey(
    "pkcs8",
    binary,
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = new Uint8Array(
    await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(`${header}.${claims}`)),
  );
  const assertion = `${header}.${claims}.${base64Url(signature)}`;
  const response = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion,
    }).toString(),
    signal: AbortSignal.timeout(10_000),
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`Google token failed: ${response.status} ${text.slice(0, 180)}`);
  const data = JSON.parse(text) as { access_token?: string; expires_in?: number };
  if (!data.access_token) throw new Error("Google token missing access_token");
  cachedGoogleToken = {
    token: data.access_token,
    expiresAt: Date.now() + Math.max(60, (data.expires_in ?? 3600) - 60) * 1000,
  };
  return data.access_token;
}

async function sendFcm(
  env: Env,
  accessToken: string,
  deviceToken: string,
  event: PushEvent,
): Promise<{ ok: boolean; unregistered: boolean; error: string }> {
  const body = event.kind === "contact"
    ? "لديك طلب تواصل جديد"
    : event.kind === "story"
      ? "صديق نشر حالة جديدة"
      : event.kind === "story_reply"
        ? "رد على حالتك"
        : event.kind === "bottle_pick"
          ? "شخص التقط عبوة لك"
          : event.kind === "bottle_reply"
            ? "رد جديد على عبوة"
            : event.kind === "trip_match"
              ? "وجدنا لك رفيق رحلة"
              : "لديك رسالة جديدة";
  const peer = String(event.peer_id ?? event.actor_id ?? "");
  const payload = {
    message: {
      token: deviceToken,
      notification: { title: "NanoChat", body },
      data: {
        kind: String(event.kind),
        peer_id: peer,
        event_id: String(event.id),
      },
      android: {
        priority: "high",
        notification: {
          tag: `nanochat_${peer || event.kind}`,
        },
      },
    },
  };
  const response = await fetch(
    `https://fcm.googleapis.com/v1/projects/${encodeURIComponent(env.FIREBASE_PROJECT_ID ?? "")}/messages:send`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10_000),
    },
  );
  const text = await response.text();
  if (response.ok) return { ok: true, unregistered: false, error: "" };
  let unregistered = response.status === 404;
  try {
    const data = JSON.parse(text) as { error?: { details?: { errorCode?: string }[] } };
    if (data.error?.details?.some((detail) => detail.errorCode === "UNREGISTERED")) {
      unregistered = true;
    }
  } catch {
    // keep status-based decision
  }
  return { ok: false, unregistered, error: `${response.status} ${text.slice(0, 200)}` };
}

async function markEventsProcessed(env: Env, events: PushEvent[]): Promise<void> {
  const processedAt = new Date().toISOString();
  await Promise.all(events.map((event) =>
    fetch(`${env.SUPABASE_URL}/rest/v1/notification_events?id=eq.${encodeURIComponent(event.id)}`, {
      method: "PATCH",
      headers: serviceHeaders(env),
      body: JSON.stringify({ processed_at: processedAt }),
      signal: AbortSignal.timeout(10_000),
    }),
  ));
}

async function markEventsFailed(env: Env, events: PushEvent[], error: string): Promise<void> {
  await Promise.all(events.map((event) => {
    const attempts = (event.attempts ?? 0) + 1;
    const body: Record<string, unknown> = { attempts, last_error: error.slice(0, 500) };
    if (attempts >= 5) body.processed_at = new Date().toISOString();
    return fetch(`${env.SUPABASE_URL}/rest/v1/notification_events?id=eq.${encodeURIComponent(event.id)}`, {
      method: "PATCH",
      headers: serviceHeaders(env),
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(10_000),
    });
  }));
}

async function deleteDeviceToken(env: Env, token: string): Promise<void> {
  await fetch(
    `${env.SUPABASE_URL}/rest/v1/device_tokens?token=eq.${encodeURIComponent(token)}`,
    { method: "DELETE", headers: serviceHeaders(env), signal: AbortSignal.timeout(10_000) },
  );
}

async function processPushQueue(env: Env): Promise<void> {
  if (!env.FIREBASE_PROJECT_ID || !env.FIREBASE_CLIENT_EMAIL || !env.FIREBASE_PRIVATE_KEY) return;
  const now = encodeURIComponent(new Date().toISOString());
  const response = await fetch(
    `${env.SUPABASE_URL}/rest/v1/notification_events?select=id,user_id,kind,actor_id,peer_id,priority,attempts&processed_at=is.null&expires_at=gt.${now}&order=created_at.asc&limit=50`,
    { headers: serviceHeaders(env), signal: AbortSignal.timeout(10_000) },
  );
  if (!response.ok) throw new Error(`Push queue query failed: ${response.status}`);
  const events = await response.json() as PushEvent[];
  if (!events.length) return;
  const groups = new Map<string, PushEvent[]>();
  for (const event of events) {
    const key = `${event.user_id}:${event.kind}:${event.actor_id ?? ""}`;
    const group = groups.get(key) ?? [];
    group.push(event);
    groups.set(key, group);
  }
  let accessToken: string | null = null;
  for (const group of groups.values()) {
    const latest = group[group.length - 1];
    const tokenResponse = await fetch(
      `${env.SUPABASE_URL}/rest/v1/device_tokens?select=token&user_id=eq.${encodeURIComponent(latest.user_id)}`,
      { headers: serviceHeaders(env), signal: AbortSignal.timeout(10_000) },
    );
    if (!tokenResponse.ok) {
      await markEventsFailed(env, group, `device tokens query failed: ${tokenResponse.status}`);
      continue;
    }
    const tokens = await tokenResponse.json() as DeviceToken[];
    if (!tokens.length) {
      await markEventsProcessed(env, group);
      continue;
    }
    const prefsResponse = await fetch(
      `${env.SUPABASE_URL}/rest/v1/notification_preferences?select=messages_enabled,stories_enabled,story_replies_enabled,quiet_hours_enabled,quiet_start,quiet_end,timezone_offset_minutes&user_id=eq.${encodeURIComponent(latest.user_id)}`,
      { headers: serviceHeaders(env), signal: AbortSignal.timeout(10_000) },
    );
    const prefs = (await prefsResponse.json() as Record<string, unknown>[])[0] ?? {};
    const mutedResponse = await fetch(
      `${env.SUPABASE_URL}/rest/v1/muted_conversations?select=peer_id&user_id=eq.${encodeURIComponent(latest.user_id)}`,
      { headers: serviceHeaders(env), signal: AbortSignal.timeout(10_000) },
    );
    const muted = new Set((await mutedResponse.json() as { peer_id: string }[]).map((m) => m.peer_id));
    const localHour = new Date(Date.now() + (Number(prefs.timezone_offset_minutes ?? 0) * 60_000)).getUTCHours();
    const quietStart = Number(prefs.quiet_start ?? 22);
    const quietEnd = Number(prefs.quiet_end ?? 8);
    const quiet = prefs.quiet_hours_enabled === true && (quietStart < quietEnd
      ? localHour >= quietStart && localHour < quietEnd
      : localHour >= quietStart || localHour < quietEnd);
    const disabled = quiet
      || (latest.kind === "message" && (prefs.messages_enabled === false || muted.has(latest.actor_id ?? "")))
      || (latest.kind === "story" && prefs.stories_enabled === false)
      || (latest.kind === "story_reply" && prefs.story_replies_enabled === false)
      || (["bottle_pick", "bottle_reply", "trip_match"].includes(latest.kind) && prefs.messages_enabled === false);
    if (disabled) {
      await markEventsProcessed(env, group);
      continue;
    }
    if (!accessToken) {
      try {
        accessToken = await getGoogleAccessToken(env);
      } catch (error) {
        await markEventsFailed(env, group, String(error));
        continue;
      }
    }
    let delivered = false;
    let lastError = "";
    for (const item of tokens) {
      const result = await sendFcm(env, accessToken, item.token, latest);
      if (result.ok) {
        delivered = true;
      } else if (result.unregistered) {
        await deleteDeviceToken(env, item.token);
      } else {
        lastError = result.error;
      }
    }
    if (delivered) {
      await markEventsProcessed(env, group);
    } else {
      await markEventsFailed(env, group, lastError || "delivery failed");
    }
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin");
    const cors: Record<string, string> = { Vary: "Origin" };
    if (origin === env.ALLOWED_ORIGIN) {
      cors["Access-Control-Allow-Origin"] = origin;
      cors["Access-Control-Allow-Headers"] = "Authorization, Content-Type";
      cors["Access-Control-Allow-Methods"] = "GET, OPTIONS";
    } else if (origin) {
      return json({ error: "origin_denied" }, 403);
    }
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    if (request.method !== "GET") return json({ error: "method_not_allowed" }, 405, cors);
    if (url.pathname === "/health") return json({ service: "nanochat-edge", version: "0.3.47" }, 200, cors);
    if (url.pathname !== "/v1/capabilities") return json({ error: "not_found" }, 404, cors);
    const token = request.headers.get("Authorization");
    if (!token?.startsWith("Bearer ")) return json({ error: "unauthorized" }, 401, cors);
    try {
      const result = await fetch(`${env.SUPABASE_URL}/auth/v1/user`, {
        headers: { apikey: env.SUPABASE_PUBLISHABLE_KEY, Authorization: token },
        signal: AbortSignal.timeout(10_000),
      });
      if (!result.ok) return json({ error: "unauthorized" }, 401, cors);
      return json({
        local_first: true, transient_text: true, e2ee: true,
        media_upload: true, push_notifications: true, calls: false, gps_discovery: false,
        media_retention_days: 7, story_retention_hours: 24,
      }, 200, cors);
    } catch {
      return json({ error: "upstream_unavailable" }, 503, cors);
    }
  },
  async scheduled(_controller: ScheduledController, env: Env): Promise<void> {
    try {
      await processPushQueue(env);
    } catch (error) {
      console.error(`Push queue failed: ${String(error)}`);
    }
    const expired = await fetch(`${env.SUPABASE_URL}/rest/v1/rpc/expired_media`, {
      method: "POST",
      headers: serviceHeaders(env),
      body: "{}",
      signal: AbortSignal.timeout(10_000),
    });
    if (!expired.ok) throw new Error(`Expired media query failed: ${expired.status}`);
    const rows = await expired.json() as { storage_path: string }[];
    for (const row of rows) {
      const path = row.storage_path.split("/").map(encodeURIComponent).join("/");
      const removal = await fetch(`${env.SUPABASE_URL}/storage/v1/object/nanochat-media/${path}`, {
        method: "DELETE",
        headers: {
          apikey: env.SUPABASE_SERVICE_ROLE_KEY,
          Authorization: `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}`,
        },
        signal: AbortSignal.timeout(10_000),
      });
      if (!removal.ok && removal.status !== 404) {
        throw new Error(`Media cleanup failed: ${removal.status}`);
      }
    }
    const result = await fetch(`${env.SUPABASE_URL}/rest/v1/rpc/cleanup_expired`, {
      method: "POST",
      headers: serviceHeaders(env),
      body: "{}",
      signal: AbortSignal.timeout(10_000),
    });
    if (!result.ok) throw new Error(`Cleanup failed: ${result.status}`);
  },
} satisfies ExportedHandler<Env>;
