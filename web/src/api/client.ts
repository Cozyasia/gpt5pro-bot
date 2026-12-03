export type Project = { id: string; name: string };
export type Task = { id: string; kind: string; state: string; result?: unknown; error?: string | null };
export type Login = { access_token: string; expires_at: number; user: { id: number; telegram_user_id: number } };

export type ApiClient = {
  getBalance: () => Promise<{ credits: number }>;
  getProjects: () => Promise<Project[]>;
  loginWithTelegram: (initData: string) => Promise<Login>;
  getTasks: () => Promise<Task[]>;
  estimate: (kind: string, payload: Record<string, unknown>) => Promise<{ provider: string; credits: number; estimate_token: string }>;
  confirm: (request: Record<string, unknown>) => Promise<{ id: string; state: string; kind: string }>;
};

const API_BASE = import.meta.env.VITE_API_URL ?? '';
const TOKEN_KEY = 'neyronix_access_token';

const request = async <T>(path: string, init?: RequestInit): Promise<T> => {
  const token = window.localStorage.getItem(TOKEN_KEY);
  const response = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init?.headers ?? {}) },
  });
  if (!response.ok) throw new Error(`API request failed: ${response.status}`);
  return response.json() as Promise<T>;
};

export const apiClient: ApiClient = {
  getBalance: () => request<{ credits: number }>(`${API_BASE}/api/v1/billing/balance`),
  getProjects: () => request<Project[]>(`${API_BASE}/api/v1/projects`),
  getTasks: () => request<Task[]>(`${API_BASE}/api/v1/tasks`),
  loginWithTelegram: async (initData) => {
    const response = await request<Login>(`${API_BASE}/api/v1/auth/telegram`, { method: 'POST', body: JSON.stringify({ init_data: initData }) });
    window.localStorage.setItem(TOKEN_KEY, response.access_token);
    return response;
  },
  estimate: (kind, payload) => request(`${API_BASE}/api/v1/generations/estimate`, { method: 'POST', body: JSON.stringify({ kind, payload }) }),
  confirm: (payload) => request(`${API_BASE}/api/v1/generations/confirm`, { method: 'POST', body: JSON.stringify(payload) }),
};

export const clearSession = () => window.localStorage.removeItem(TOKEN_KEY);
