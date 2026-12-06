export interface AuthResponse {
  user_id: string;
  email: string;
  token: string;
}

const DEFAULT_API_BASE = (typeof import.meta !== "undefined" && (import.meta as { env?: Record<string, string> }).env?.VITE_API_BASE_URL) || "";

async function requestJson<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(`${DEFAULT_API_BASE}${path}`, { ...options, headers });
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(data?.error || `HTTP ${resp.status}`);
  }
  return data as T;
}

export const jobOpsApi = {
  isConfigured: () => Boolean(DEFAULT_API_BASE),

  listJobs: (params?: {
    q?: string;
    city?: string;
    role?: string;
    work_mode?: string;
    experience?: string;
    fresh?: boolean;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.city) qs.set("city", params.city);
    if (params?.role) qs.set("role", params.role);
    if (params?.work_mode) qs.set("work_mode", params.work_mode);
    if (params?.experience) qs.set("experience", params.experience);
    if (params?.fresh) qs.set("fresh", "true");
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const qStr = qs.toString();
    return requestJson<{ total: number; jobs: unknown[] }>(`/api/jobs${qStr ? `?${qStr}` : ""}`);
  },

  register: (email: string, password: string) =>
    requestJson<AuthResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  login: (email: string, password: string) =>
    requestJson<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  getPreferences: (token: string) =>
    requestJson<{ preferences: Record<string, unknown> }>("/api/me/preferences", {}, token),

  savePreferences: (token: string, prefs: Record<string, unknown>) =>
    requestJson<{ preferences: Record<string, unknown> }>(
      "/api/me/preferences",
      { method: "PUT", body: JSON.stringify(prefs) },
      token
    ),

  listSavedJobs: (token: string) =>
    requestJson<{ saved_jobs: Array<{ job_id: string; status: string; notes: string }> }>("/api/me/saved-jobs", {}, token),

  saveJob: (token: string, jobId: string, status = "Saved", notes = "") =>
    requestJson<{ job_id: string; status: string }>(
      "/api/me/saved-jobs",
      { method: "POST", body: JSON.stringify({ job_id: jobId, status, notes }) },
      token
    ),

  deleteSavedJob: (token: string, jobId: string) =>
    requestJson<{ deleted: string }>(`/api/me/saved-jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" }, token),

  createAlert: (token: string, query: Record<string, unknown>, frequency = "daily") =>
    requestJson<{ id: string; frequency: string; is_active: boolean }>(
      "/api/me/alerts",
      { method: "POST", body: JSON.stringify({ query, frequency }) },
      token
    ),

  submitFeedback: (jobId: string, reason: string, details = "", token?: string) =>
    requestJson<{ id: string; status: string }>(
      "/api/me/job-feedback",
      { method: "POST", body: JSON.stringify({ job_id: jobId, reason, details }) },
      token
    ),
};
