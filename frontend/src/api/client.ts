import type { ComparisonConfig, ComparisonRecord, Dataset, DuplicateGroup, Job, Page, Preflight, Profile } from "../types";

export class ApiError extends Error {
  code: string;
  requestId?: string;

  constructor(message: string, code = "REQUEST_FAILED", requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.requestId = requestId;
  }
}

type AuthState = { authenticated: boolean; mode: "local" | "hosted"; username?: string; role?: string };
let csrfToken: string | null = null;

async function fetchJson<T>(path: string, options: RequestInit = {}, needsCsrf = false): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  headers.set("Accept", "application/json");
  if (needsCsrf) {
    if (!csrfToken) await refreshCsrf();
    headers.set("X-DataTwin-CSRF", csrfToken ?? "");
  }
  let response: Response;
  try {
    response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  } catch {
    throw new ApiError("Could not reach DataTwin. Check that the local server is running.", "NETWORK_ERROR");
  }
  if (response.status === 204) return undefined as T;
  const payload = await response.json().catch(() => null) as unknown;
  if (!response.ok) {
    const root = payload as { error?: { code?: string; message?: string; request_id?: string } } | null;
    throw new ApiError(
      root?.error?.message ?? `DataTwin returned an error (${response.status}).`,
      root?.error?.code,
      root?.error?.request_id,
    );
  }
  return payload as T;
}

export async function refreshCsrf(): Promise<void> {
  const response = await fetchJson<{ token: string }>("/api/v1/security/csrf");
  csrfToken = response.token;
}

export const api = {
  auth: {
    me: () => fetchJson<AuthState>("/api/v1/auth/me"),
    async login(username: string, password: string) {
      const result = await fetchJson<AuthState>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      await refreshCsrf();
      return result;
    },
    async logout() {
      await fetchJson<void>("/api/v1/auth/logout", { method: "POST" }, true);
      csrfToken = null;
    },
  },
  async listDatasets(): Promise<Dataset[]> {
    const result = await fetchJson<{ items: Dataset[] }>("/api/v1/datasets");
    return result.items;
  },
  async upload(file: File): Promise<Dataset> {
    const form = new FormData();
    form.append("file", file);
    const result = await fetchJson<{ dataset: Dataset }>("/api/v1/datasets", { method: "POST", body: form }, true);
    return result.dataset;
  },
  deleteDataset(id: string) {
    return fetchJson<void>(`/api/v1/datasets/${id}`, { method: "DELETE" }, true);
  },
  async preview(datasetId: string) {
    return fetchJson<{ rows: { row_number: number; values: Record<string, unknown> }[]; total_rows: number }>(
      `/api/v1/datasets/${datasetId}/preview?limit=5`,
    );
  },
  preflight(datasetA: string, datasetB: string, config: ComparisonConfig) {
    return fetchJson<Preflight>("/api/v1/comparisons/preflight", {
      method: "POST",
      body: JSON.stringify({ dataset_a_id: datasetA, dataset_b_id: datasetB, config }),
    }, true);
  },
  createComparison(datasetA: string, datasetB: string, config: ComparisonConfig) {
    return fetchJson<{ id: string }>("/api/v1/comparisons", {
      method: "POST",
      body: JSON.stringify({ dataset_a_id: datasetA, dataset_b_id: datasetB, config }),
    }, true);
  },
  job: (id: string) => fetchJson<Job>(`/api/v1/comparisons/${id}`),
  comparisons(limit = 10) {
    return fetchJson<Page<Job>>(`/api/v1/comparisons?limit=${limit}`);
  },
  cancel: (id: string) => fetchJson<{ id: string; status: string }>(`/api/v1/comparisons/${id}/cancel`, { method: "POST" }, true),
  results(jobId: string, category: string, cursor?: string) {
    const query = new URLSearchParams({ category, limit: "50" });
    if (cursor) query.set("cursor", cursor);
    return fetchJson<Page<ComparisonRecord> & { job_id: string; category: string }>(
      `/api/v1/comparisons/${jobId}/results?${query.toString()}`,
    );
  },
  detail: (jobId: string, recordId: string) => fetchJson<{ record: ComparisonRecord; config: ComparisonConfig }>(`/api/v1/comparisons/${jobId}/results/${recordId}`),
  async conflicts(jobId: string) {
    return fetchJson<Page<ComparisonRecord> & { state: string }>(`/api/v1/comparisons/${jobId}/conflicts?state=unresolved&limit=50`);
  },
  duplicates(jobId: string, cursor?: string) {
    const query = new URLSearchParams({ limit: "50" });
    if (cursor) query.set("cursor", cursor);
    return fetchJson<Page<DuplicateGroup> & { job_id: string }>(`/api/v1/comparisons/${jobId}/duplicates?${query.toString()}`);
  },
  decision(jobId: string, body: { record_id: string; decision: string; selected_values?: Record<string, unknown>; comment?: string; idempotency_key: string }) {
    return fetchJson<{ id: string; decision: string; version: number; idempotent_replay: boolean }>(
      `/api/v1/comparisons/${jobId}/decisions`, { method: "POST", body: JSON.stringify(body) }, true,
    );
  },
  decisions(jobId: string) {
    return fetchJson<{ items: ComparisonRecord[] }>(`/api/v1/comparisons/${jobId}/decisions?limit=100`);
  },
  profiles: async () => (await fetchJson<{ items: Profile[] }>("/api/v1/profiles")).items,
  saveProfile(name: string, config: ComparisonConfig) {
    return fetchJson<Profile>("/api/v1/profiles", { method: "POST", body: JSON.stringify({ name, config }) }, true);
  },
  deleteProfile(id: string) {
    return fetchJson<void>(`/api/v1/profiles/${id}`, { method: "DELETE" }, true);
  },
  createExport(jobId: string, format: "csv" | "json" | "html") {
    return fetchJson<{ id: string; status: string; download_url: string | null }>(
      `/api/v1/comparisons/${jobId}/exports`,
      { method: "POST", body: JSON.stringify({ format, categories: ["added", "removed", "modified", "unchanged", "ambiguous", "duplicates", "decisions"] }) },
      true,
    );
  },
  exportStatus: (id: string) => fetchJson<{ id: string; status: string; download_url: string | null; error_code?: string }>(`/api/v1/exports/${id}`),
};

