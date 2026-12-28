interface Env {
  SUPABASE_URL: string;
  SUPABASE_PUBLISHABLE_KEY: string;
  SUPABASE_SERVICE_ROLE_KEY: string;
  ALLOWED_ORIGIN: string;
}

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
  });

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
    if (url.pathname === "/health") return json({ service: "nanochat-edge", version: "0.3.17" }, 200, cors);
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
        media_upload: true, calls: false, gps_discovery: false,
        media_retention_days: 7, story_retention_hours: 24,
      }, 200, cors);
    } catch {
      return json({ error: "upstream_unavailable" }, 503, cors);
    }
  },
  async scheduled(_controller: ScheduledController, env: Env): Promise<void> {
    const serviceHeaders = {
      apikey: env.SUPABASE_SERVICE_ROLE_KEY,
      Authorization: `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}`,
      "Content-Type": "application/json",
    };
    const expired = await fetch(`${env.SUPABASE_URL}/rest/v1/rpc/expired_media`, {
      method: "POST",
      headers: serviceHeaders,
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
      headers: serviceHeaders,
      body: "{}",
      signal: AbortSignal.timeout(10_000),
    });
    if (!result.ok) throw new Error(`Cleanup failed: ${result.status}`);
  },
} satisfies ExportedHandler<Env>;
