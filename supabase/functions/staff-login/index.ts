import { createClient } from "npm:@supabase/supabase-js@2";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SUPABASE_ANON_KEY = Deno.env.get("SUPABASE_ANON_KEY") ?? "";
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

const ALLOWED_ORIGINS = new Set([
  "https://goldengenerationsaccovercelv12.vercel.app",
  "https://goldengenerationsaccovercelv12-f819hrnd9-daviealube919-3401.vercel.app",
  "https://goldengenerationsaccovercelv12-git-main-daviealube919-3401.vercel.app",
  "https://golden-generation-sacco-frontend.onrender.com",
  "https://golden-generation-sacco-secure-frontend.onrender.com",
  "http://localhost:5500",
  "http://127.0.0.1:5500",
]);

function isAllowedOrigin(origin: string | null): boolean {
  if (!origin) return false;
  if (ALLOWED_ORIGINS.has(origin)) return true;
  try {
    const url = new URL(origin);
    return url.protocol === "https:" &&
      /^goldengenerationsaccovercelv12-[a-z0-9-]+-daviealube919-3401\.vercel\.app$/.test(url.hostname);
  } catch {
    return false;
  }
}

function corsHeaders(origin: string | null): Record<string, string> {
  const headers: Record<string, string> = {
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info, x-retry-count, traceparent, tracestate, baggage",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
  if (isAllowedOrigin(origin)) headers["Access-Control-Allow-Origin"] = origin!;
  return headers;
}

function json(data: unknown, status: number, origin: string | null): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      ...corsHeaders(origin),
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    },
  });
}

async function hmacHex(secret: string, value: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(value));
  return Array.from(new Uint8Array(signature))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

Deno.serve(async (req: Request): Promise<Response> => {
  const origin = req.headers.get("origin");
  const headers = corsHeaders(origin);

  if (req.method === "OPTIONS") {
    return new Response(null, {
      status: isAllowedOrigin(origin) ? 204 : 403,
      headers,
    });
  }

  if (origin && !isAllowedOrigin(origin)) {
    return json({ error: "Request not allowed." }, 403, origin);
  }

  if (req.method !== "POST") {
    return json({ error: "Method not allowed." }, 405, origin);
  }

  if (!SUPABASE_URL || !SUPABASE_ANON_KEY || !SUPABASE_SERVICE_ROLE_KEY) {
    return json({ error: "Sign-in is temporarily unavailable." }, 500, origin);
  }

  let body: { staff_no?: string; password?: string };
  try {
    body = await req.json();
  } catch {
    return json({ error: "Enter your staff number and password." }, 400, origin);
  }

  const staffNo = String(body.staff_no ?? "").trim().toUpperCase();
  const password = String(body.password ?? "");
  if (!/^GGS-[A-Z]{1,3}\d{3,}$/.test(staffNo) || password.length < 1 || password.length > 256) {
    return json({ error: "Enter a valid staff number and password." }, 400, origin);
  }

  const ip = req.headers.get("cf-connecting-ip") ??
    req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ??
    "unknown";
  const rateKey = await hmacHex(
    SUPABASE_SERVICE_ROLE_KEY,
    "staff-login|v1|" + staffNo + "|" + ip,
  );

  const admin = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const authClient = createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  const { data: allowed, error: rateError } = await admin.rpc(
    "consume_staff_login_attempt",
    { p_key_hash: rateKey },
  );
  if (rateError || allowed !== true) {
    return json({ error: "Too many sign-in attempts. Try again in 15 minutes." }, 429, origin);
  }

  const { data: staff, error: staffError } = await admin
    .from("staff")
    .select("user_id")
    .eq("staff_no", staffNo)
    .eq("employment_status", "active")
    .maybeSingle();

  if (staffError || !staff?.user_id) {
    return json({ error: "Staff number or password is incorrect, or the account is inactive." }, 401, origin);
  }

  const { data: authUser, error: userError } = await admin.auth.admin.getUserById(staff.user_id);
  const email = authUser?.user?.email;
  if (userError || !email) {
    return json({ error: "Staff number or password is incorrect, or the account is inactive." }, 401, origin);
  }

  const { data: signedIn, error: signInError } = await authClient.auth.signInWithPassword({
    email,
    password,
  });

  if (signInError || !signedIn.session || !signedIn.user) {
    return json({ error: "Staff number or password is incorrect, or the account is inactive." }, 401, origin);
  }

  await admin.rpc("clear_staff_login_attempt", { p_key_hash: rateKey });

  return json({
    access_token: signedIn.session.access_token,
    refresh_token: signedIn.session.refresh_token,
    expires_in: signedIn.session.expires_in,
    token_type: signedIn.session.token_type,
    user: signedIn.user,
  }, 200, origin);
});
