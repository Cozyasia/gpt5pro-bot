export type Project = { id: string; name: string };
export type Task = { id: string; kind: string; state: string; result?: unknown; error?: string | null; prompt?: string | null; model_id?: string | null; work_workflow?: string | null; assistant_mode?: string | null; parent_task_id?: string | null; created_at?: string | null };
export type CreditLedgerEntry = {
  id: string;
  kind: string;
  amount: number;
  task_id: string | null;
  created_at: string | null;
};
export type CreditReservation = {
  id: string;
  task_id: string;
  credits: number;
  state: string;
  release_reason: string | null;
};
export type BillingPricing = {
  marketplace_topups_enabled: boolean;
  bot_username: string;
  topup_packages: Array<{ credits: number; amount_rub: number; start_parameter: string }>;
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly requestId: string | null) {
    super(message);
    this.name = 'ApiError';
  }
}
export type ModelDefinition = {
  id: string;
  name: string;
  vendor: string;
  category: string;
  kind: string;
  description: string;
  input_types: string[];
  capabilities?: string[];
  tags: string[];
  credits: number | null;
  status: 'ready' | 'not_configured' | 'telegram' | 'planned' | string;
  web_enabled: boolean;
  telegram_enabled: boolean;
  provider_model?: string | null;
  warning?: string | null;
  channels?: string[];
  delivery?: 'web' | 'telegram' | 'web_and_telegram' | 'planned' | string;
  source?: 'native' | 'comet' | string;
  room_status?: 'ready' | 'planned' | 'catalog' | string;
  pricing?: Record<string, unknown> | null;
  comet_features?: string[];
  comet_endpoints?: string[];
  comet_endpoint_paths?: string[];
  image_edit_enabled?: boolean;
  video_image_to_video_enabled?: boolean;
};
export type TelegramScenario = {
  id: string;
  name: string;
  category: string;
  description: string;
  steps: string[];
  model_ids: string[];
  tags: string[];
  icon: string;
  warning?: string | null;
  launch_url: string;
  channel: 'telegram' | string;
};
export type SelfieTaskResult = { image_url: string };
export type Login = { access_token: string; expires_at: number; user: { id: number; telegram_user_id: number } };
export type TelegramLoginChallenge = {
  client_id: string;
  nonce: string;
  flow?: 'popup' | 'authorization_code';
  state?: string;
  redirect_uri?: string;
};
export type MedicalProfile = {
  full_name: string;
  birth_date: string;
  blood_type: string;
  allergies: string;
  chronic_conditions: string;
  medications: string;
  notes: string;
};
export type MedicalConversation = {
  id: string;
  title: string;
  created_at: string | null;
  last_message?: string | null;
};
export type MedicalRecord = {
  id: string;
  title: string;
  record_type: string;
  summary: string;
  source_asset_id?: string | null;
  created_at: string | null;
};
export type MedicalMessage = {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at?: string | null;
};
export type MedicalOverview = {
  project_id: string;
  profile: { data: MedicalProfile; updated_at: string | null };
  conversations: MedicalConversation[];
  records: MedicalRecord[];
  disclaimer: string;
};

export type ApiClient = {
  getBalance: () => Promise<{ credits: number; unlimited?: boolean | null; telegram_entitlements?: boolean; owner?: boolean | null; pilot?: boolean | null; telegram_user_id?: string; telegram_username?: string | null }>;
  getCreditLedger: () => Promise<CreditLedgerEntry[]>;
  getCreditReservations: () => Promise<CreditReservation[]>;
  getBillingPricing: () => Promise<BillingPricing>;
  getProjects: () => Promise<Project[]>;
  createProject: (name: string) => Promise<Project>;
  loginWithTelegram: (initData: string) => Promise<Login>;
  createTelegramLoginChallenge: () => Promise<TelegramLoginChallenge>;
  loginWithTelegramIdToken: (idToken: string, nonce: string) => Promise<Login>;
  loginWithTelegramCode: (payload: { code: string; state: string; nonce: string; code_verifier: string }) => Promise<Login>;
  getTasks: () => Promise<Task[]>;
  getModels: (filters?: { category?: string; q?: string }) => Promise<{ categories: Array<{ id: string; label: string }>; items: ModelDefinition[]; meta?: { comet?: Record<string, unknown> } }>;
  getScenarios: (filters?: { category?: string; q?: string }) => Promise<{ categories: Array<{ id: string; label: string }>; items: TelegramScenario[] }>;
  getTask: (taskId: string) => Promise<Task>;
  downloadSelfieImage: (taskId: string) => Promise<string>;
  createSelfieDownload: (taskId:string) => Promise<{url:string;file_name:string;expires_in:number}>;
  downloadPhoto: (taskId:string) => Promise<string>;
  createPhotoDownload: (taskId:string) => Promise<{url:string;file_name:string;expires_in:number}>;
  downloadVideo: (taskId: string) => Promise<string>;
  getVideoToolsStatus: () => Promise<{continuation: boolean; checks: Record<string, boolean>}>;
  getMusicClipStatus: () => Promise<{ready:boolean;owner_pilot:boolean;checks:Record<string,boolean>;seconds:number}>;
  getCharacterStatus: () => Promise<{anchor:boolean;video:boolean;owner_pilot:boolean;checks:Record<string,boolean>;relay_connected:boolean}>;
  downloadCharacterAnchor: (taskId:string) => Promise<string>;
  getAvatarStatus: () => Promise<{ready:boolean;owner_pilot:boolean}>;
  getTranslationStatus: () => Promise<{dub:boolean;lipsync:boolean;direct_lipsync:boolean;owner_pilot:boolean;owner_scope_ready:boolean;checks:Record<string,boolean>;lipsync_pricing_configured:boolean}>;
  createVideoDownload: (taskId: string) => Promise<{url:string;file_name:string;expires_in:number}>;
  downloadMarketplaceImage: (taskId: string, imageIndex: number) => Promise<string>;
  downloadMarketplaceVideo: (taskId: string) => Promise<string>;
  createMarketplaceVideoDownload: (taskId: string) => Promise<{ url: string; file_name: string; expires_in: number }>;
  downloadMusicTrack: (taskId: string, trackIndex: number) => Promise<string>;
  createWorkDeckDownload: (taskId: string, format: 'pdf' | 'pptx') => Promise<{ url: string; file_name: string; expires_in: number }>;
  getWorkExportStatus: () => Promise<{ pdf: boolean; pptx: boolean }>;
  getWorkToolsStatus: () => Promise<{ analysis: boolean; speech: boolean; formats: Record<string, boolean> }>;
  downloadWorkSpeech: (taskId: string) => Promise<string>;
  createWorkSpeechDownload: (taskId: string) => Promise<{url: string; file_name: string; expires_in: number}>;
  createMusicTrackDownload: (taskId: string, trackIndex: number) => Promise<{ url: string; file_name: string; expires_in: number }>;
  estimate: (kind: string, payload: Record<string, unknown>) => Promise<{ provider: string; credits: number; estimate_token: string }>;
  confirm: (request: Record<string, unknown>) => Promise<{ id: string; state: string; kind: string }>;
  getMedicalOverview: () => Promise<MedicalOverview>;
  updateMedicalProfile: (profile: MedicalProfile) => Promise<{ data: MedicalProfile; updated_at: string | null }>;
  createMedicalConversation: (title?: string) => Promise<MedicalConversation>;
  getMedicalMessages: (conversationId: string) => Promise<MedicalMessage[]>;
  sendMedicalMessage: (conversationId: string, content: string, saveToArchive: boolean) => Promise<{
    assistant_message: MedicalMessage;
    record?: MedicalRecord | null;
  }>;
  createAsset: (projectId: string, file: File) => Promise<{ id: string; filename: string; upload_url: string }>;
  uploadAsset: (assetId: string, file: File) => Promise<{ id: string; status: string; size_bytes: number }>;
  analyzeMedicalAsset: (request: Record<string, unknown>) => Promise<{
    assistant_message: MedicalMessage;
    record?: MedicalRecord | null;
  }>;
};

const API_BASE = import.meta.env.VITE_API_URL ?? '';
const TOKEN_KEY = 'neyronix_access_token';

const request = async <T>(path: string, init?: RequestInit): Promise<T> => {
  const token = window.localStorage.getItem(TOKEN_KEY);
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(path, {
    ...init,
    headers,
  });
  if (!response.ok) {
    let detail = '';
    try {
      const body = await response.json() as { detail?: unknown };
      if (typeof body.detail === 'string') detail = body.detail;
      else if (body.detail != null) detail = String(body.detail);
    } catch { /* non-JSON error */ }
    throw new ApiError(
      detail || `API request failed: ${response.status}`,
      response.status,
      response.headers.get('X-Request-ID'),
    );
  }
  return response.json() as Promise<T>;
};

export const apiClient: ApiClient = {
  getBalance: () => request<{ credits: number; unlimited?: boolean | null; telegram_entitlements?: boolean; owner?: boolean | null; pilot?: boolean | null; telegram_user_id?: string; telegram_username?: string | null }>(`${API_BASE}/api/v1/billing/balance`),
  getCreditLedger: () => request<CreditLedgerEntry[]>(`${API_BASE}/api/v1/billing/ledger`),
  getCreditReservations: () => request<CreditReservation[]>(`${API_BASE}/api/v1/billing/reservations`),
  getBillingPricing: () => request<BillingPricing>(`${API_BASE}/api/v1/billing/pricing`),
  getProjects: () => request<Project[]>(`${API_BASE}/api/v1/projects`),
  createProject: (name) => request<Project>(`${API_BASE}/api/v1/projects`, { method: 'POST', body: JSON.stringify({ name }) }),
  getTasks: () => request<Task[]>(`${API_BASE}/api/v1/tasks`),
  getModels: (filters = {}) => {
    const params = new URLSearchParams();
    if (filters.category && filters.category !== 'all') params.set('category', filters.category);
    if (filters.q) params.set('q', filters.q);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    return request(`${API_BASE}/api/v1/catalog/models${suffix}`);
  },
  getScenarios: (filters = {}) => {
    const params = new URLSearchParams();
    if (filters.category && filters.category !== 'all') params.set('category', filters.category);
    if (filters.q) params.set('q', filters.q);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    return request(`${API_BASE}/api/v1/catalog/scenarios${suffix}`);
  },
  getTask: (taskId) => request<Task>(`${API_BASE}/api/v1/tasks/${taskId}`),
  createPhotoDownload: taskId => request(`${API_BASE}/api/v1/tasks/${taskId}/image/download-link`, {method:'POST'}),
  downloadPhoto: async taskId => {
    const headers=new Headers();
    const token=window.localStorage.getItem(TOKEN_KEY);
    if(token) headers.set('Authorization', 'Bearer '+token);
    const response=await fetch(`${API_BASE}/api/v1/tasks/${taskId}/image`,{headers});
    if(!response.ok) throw new Error('Не удалось загрузить изображение: '+response.status);
    return URL.createObjectURL(await response.blob());
  },
  createSelfieDownload: taskId => request(`${API_BASE}/api/v1/selfie/tasks/${taskId}/download-link`,{method:'POST'}),
  downloadSelfieImage: async (taskId) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/selfie/tasks/${taskId}/image`, { headers });
    if (!response.ok) throw new Error(`Не удалось загрузить результат: ${response.status}`);
    return URL.createObjectURL(await response.blob());
  },
  getVideoToolsStatus: () => request(`${API_BASE}/api/v1/work/video-status`),
  getMusicClipStatus: () => request(`${API_BASE}/api/v1/work/music-clip-status`),
  getCharacterStatus: () => request(`${API_BASE}/api/v1/work/character-status`),
  downloadCharacterAnchor: async (taskId) => {
    const token=window.localStorage.getItem(TOKEN_KEY);
    const headers=new Headers();
    if(token)headers.set('Authorization',`Bearer ${token}`);
    const response=await fetch(`${API_BASE}/api/v1/work/tasks/${encodeURIComponent(taskId)}/character-anchor`,{headers});
    if(!response.ok)throw new Error('Контрольный кадр недоступен');
    return URL.createObjectURL(await response.blob());
  },
  getAvatarStatus: () => request(`${API_BASE}/api/v1/work/avatar-status`),
  getTranslationStatus: () => request(`${API_BASE}/api/v1/work/translation-status`),
  createVideoDownload: (taskId) => request(`${API_BASE}/api/v1/work/tasks/${encodeURIComponent(taskId)}/video/download-link`, {method:'POST'}),
  downloadVideo: async (taskId) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/tasks/${taskId}/video`, { headers });
    if (!response.ok) throw new Error(`Не удалось загрузить видео: ${response.status}`);
    return URL.createObjectURL(await response.blob());
  },
  downloadMarketplaceImage: async (taskId, imageIndex) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/marketplace/tasks/${taskId}/images/${imageIndex}`, { headers });
    if (!response.ok) throw new Error(`Не удалось загрузить изображение Marketplace: ${response.status}`);
    return URL.createObjectURL(await response.blob());
  },
  downloadMarketplaceVideo: async (taskId) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/marketplace/tasks/${taskId}/video`, { headers });
    if (!response.ok) throw new Error(`Не удалось загрузить видео Marketplace: ${response.status}`);
    return URL.createObjectURL(await response.blob());
  },
  createMarketplaceVideoDownload: (taskId) => request(`${API_BASE}/api/v1/marketplace/tasks/${taskId}/video/download-link`, { method: 'POST' }),
  downloadMusicTrack: async (taskId, trackIndex) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/music/tasks/${taskId}/tracks/${trackIndex}`, { headers });
    if (!response.ok) throw new Error(`Не удалось загрузить MP3: ${response.status}`);
    return URL.createObjectURL(await response.blob());
  },
  createWorkDeckDownload: (taskId, format) => request(`${API_BASE}/api/v1/work/tasks/${encodeURIComponent(taskId)}/export/${format}/download-link`, { method: 'POST' }),
  getWorkExportStatus: () => request(`${API_BASE}/api/v1/work/export-status`),
  getWorkToolsStatus: () => request(`${API_BASE}/api/v1/work/tools-status`),
  downloadWorkSpeech: async (taskId) => {
    const token = window.localStorage.getItem(TOKEN_KEY);
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(`${API_BASE}/api/v1/work/tasks/${encodeURIComponent(taskId)}/speech`, { headers });
    if (!response.ok) throw new Error('Аудиофайл недоступен');
    return URL.createObjectURL(await response.blob());
  },
  createWorkSpeechDownload: (taskId) => request(`${API_BASE}/api/v1/work/tasks/${encodeURIComponent(taskId)}/speech/download-link`, {method: 'POST'}),
  createMusicTrackDownload: (taskId, trackIndex) => request(`${API_BASE}/api/v1/music/tasks/${taskId}/tracks/${trackIndex}/download-link`, { method: 'POST' }),
  loginWithTelegram: async (initData) => {
    const response = await request<Login>(`${API_BASE}/api/v1/auth/telegram`, { method: 'POST', body: JSON.stringify({ init_data: initData }) });
    window.localStorage.setItem(TOKEN_KEY, response.access_token);
    return response;
  },
  createTelegramLoginChallenge: () => request<TelegramLoginChallenge>(`${API_BASE}/api/v1/auth/telegram/oidc/challenge`, { method: 'POST' }),
  loginWithTelegramIdToken: async (idToken, nonce) => {
    const response = await request<Login>(`${API_BASE}/api/v1/auth/telegram/oidc`, {
      method: 'POST',
      body: JSON.stringify({ id_token: idToken, nonce }),
    });
    window.localStorage.setItem(TOKEN_KEY, response.access_token);
    return response;
  },
  loginWithTelegramCode: async (payload) => {
    const response = await request<Login>(`${API_BASE}/api/v1/auth/telegram/oidc/exchange`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    window.localStorage.setItem(TOKEN_KEY, response.access_token);
    return response;
  },
  estimate: (kind, payload) => request(`${API_BASE}/api/v1/generations/estimate`, { method: 'POST', body: JSON.stringify({ kind, payload }) }),
  confirm: (payload) => request(`${API_BASE}/api/v1/generations/confirm`, { method: 'POST', body: JSON.stringify(payload) }),
  getMedicalOverview: () => request<MedicalOverview>(`${API_BASE}/api/v1/medical/overview`),
  updateMedicalProfile: (profile) => request(`${API_BASE}/api/v1/medical/profile`, { method: 'PUT', body: JSON.stringify(profile) }),
  createMedicalConversation: (title = 'Новая медицинская беседа') => request(`${API_BASE}/api/v1/medical/conversations`, { method: 'POST', body: JSON.stringify({ title }) }),
  getMedicalMessages: (conversationId) => request(`${API_BASE}/api/v1/medical/conversations/${conversationId}/messages`),
  sendMedicalMessage: (conversationId, content, saveToArchive) => request(`${API_BASE}/api/v1/medical/conversations/${conversationId}/messages`, {
    method: 'POST',
    body: JSON.stringify({ content, save_to_archive: saveToArchive, idempotency_key: `medical-web-${crypto.randomUUID()}` }),
  }),
  createAsset: async (projectId, file) => request(`${API_BASE}/api/v1/projects/${projectId}/assets`, {
    method: 'POST',
    body: JSON.stringify({ filename: file.name, mime_type: file.type || 'application/octet-stream', size_bytes: file.size }),
  }),
  uploadAsset: (assetId, file) => {
    const form = new FormData();
    form.append('file', file);
    return request(`${API_BASE}/api/v1/assets/${assetId}/upload`, { method: 'POST', body: form });
  },
  analyzeMedicalAsset: (payload) => request(`${API_BASE}/api/v1/medical/analyze`, { method: 'POST', body: JSON.stringify(payload) }),
};

export const apiMediaUrl = (value: string): string => {
  if (/^(https?:|data:|blob:)/i.test(value)) return value;
  return `${API_BASE}${value}`;
};

export const clearSession = () => window.localStorage.removeItem(TOKEN_KEY);
export const hasSession = () => Boolean(window.localStorage.getItem(TOKEN_KEY));

export const getTelegramHandoff = () => {
  const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '';
  const params = new URLSearchParams(raw);
  const initData = params.get('tg_init_data');
  if (initData) window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
  return initData;
};
