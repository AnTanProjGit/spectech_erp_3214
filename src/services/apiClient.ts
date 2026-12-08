/**
 * SpecialTech AI ERP — REST API Client for FastAPI + PostgreSQL 17 backend (/api/v1/*)
 * Keeps JWT tokens strictly in module memory (never persistent browser storage).
 */

import type {
  AccountingSubjectId,
  AnomalyAlert,
  CRMDeal,
  CRMStage,
  ChatAttachment,
  ChatMessage,
  ClosingDocumentRecord,
  DriverProfile,
  DriverReplacementRecord,
  Equipment,
  FleetBranch,
  InvoiceStatus,
  KnowledgeDoc,
  LegalDocument,
  LegalHistoryEntry,
  MaxCustomerBotConfig,
  OneCIntegrationConfig,
  RentalOrder,
  ShiftReport,
  StatusNotificationItem,
  StatusNotificationSettings,
  SystemAdminConfig,
  SystemRoleId,
  TelemetryEquipmentBinding,
} from '../types';

export type ApiMode = 'fastapi';

export interface AuthUser {
  id: string;
  email: string;
  fullName: string;
  role: SystemRoleId | string;
  branchId?: string | null;
}

export interface AuthSession {
  accessToken: string;
  refreshToken: string;
  expiresIn?: number;
  user: AuthUser;
}

export interface AdminUserRecord {
  id: string;
  branchId?: string | null;
  email: string;
  fullName: string;
  role: SystemRoleId | string;
  phone?: string | null;
  isActive: boolean;
  createdAt?: string | null;
  passwordConfigured: boolean;
}

export interface WorkspaceBootstrapPayload {
  activeBranchId: string;
  branches: FleetBranch[];
  equipmentList: Equipment[];
  deals: CRMDeal[];
  orders: RentalOrder[];
  closingDocs: ClosingDocumentRecord[];
  shiftReports: ShiftReport[];
  drivers: DriverProfile[];
  driverReplacements: Record<string, DriverReplacementRecord>;
  anomalies: AnomalyAlert[];
  chatMessages: ChatMessage[];
  legalDocuments: LegalDocument[];
  legalHistory: LegalHistoryEntry[];
  knowledgeDocs: KnowledgeDoc[];
  maxBotConfigs: Record<string, MaxCustomerBotConfig>;
  oneCConfig: OneCIntegrationConfig;
  adminConfig: SystemAdminConfig & { adminConfirmationAllowed?: boolean };
  notificationSettings: StatusNotificationSettings;
  statusNotifications: StatusNotificationItem[];
}

let inMemorySession: AuthSession | null = null;
let refreshInFlight: Promise<boolean> | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function getApiMode(): ApiMode {
  return 'fastapi';
}

export function getApiBaseUrl(): string {
  const base = ((import.meta as any).env?.VITE_FASTAPI_BASE_URL || '/api/v1').trim();
  return base.replace(/\/+$/, '');
}

export function setAuthSession(session: AuthSession | null): void {
  inMemorySession = session;
}

export function getAuthSession(): AuthSession | null {
  return inMemorySession;
}

export function setOnUnauthorized(cb: (() => void) | null): void {
  unauthorizedHandler = cb;
}

async function tryRefreshSession(): Promise<boolean> {
  if (!inMemorySession?.refreshToken) return false;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      const url = `${getApiBaseUrl()}/auth/refresh`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refreshToken: inMemorySession?.refreshToken }),
      });
      if (!res.ok) {
        setAuthSession(null);
        unauthorizedHandler?.();
        return false;
      }
      const data = await res.json();
      if (data?.accessToken && inMemorySession) {
        setAuthSession({
          ...inMemorySession,
          accessToken: data.accessToken,
          refreshToken: data.refreshToken || inMemorySession.refreshToken,
          expiresIn: data.expiresIn ?? inMemorySession.expiresIn,
          user: data.user || inMemorySession.user,
        });
        return true;
      }
      setAuthSession(null);
      unauthorizedHandler?.();
      return false;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

function normalizeEndpointPath(rawPath: string): string {
  const trimmed = rawPath.trim();
  const apiV1Prefix = '/api/v1';
  if (trimmed.startsWith(apiV1Prefix)) {
    return trimmed.slice(apiV1Prefix.length) || '/';
  }
  return trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
}

export async function apiRequest<T = any>(
  path: string,
  options: {
    method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
    body?: unknown;
    headers?: Record<string, string>;
    rawResponse?: boolean;
    skipAuthRetry?: boolean;
  } = {},
): Promise<T> {
  const normalizedPath = normalizeEndpointPath(path);
  const url = `${getApiBaseUrl()}${normalizedPath}`;

  const makeHeaders = () => {
    const h: Record<string, string> = {
      ...(options.headers || {}),
    };
    if (inMemorySession?.accessToken) {
      h.Authorization = `Bearer ${inMemorySession.accessToken}`;
    }
    return h;
  };

  let fetchBody: BodyInit | undefined;
  const headers = makeHeaders();
  if (options.body instanceof FormData) {
    fetchBody = options.body;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    fetchBody = JSON.stringify(options.body);
  }

  let res = await fetch(url, {
    method: options.method || 'GET',
    headers,
    body: fetchBody,
  });

  const isAuthBypassPath =
    normalizedPath.startsWith('/auth/login') ||
    normalizedPath.startsWith('/auth/refresh') ||
    normalizedPath.startsWith('/auth/logout') ||
    normalizedPath.startsWith('/auth/bootstrap-');

  if (res.status === 401 && !options.skipAuthRetry && !isAuthBypassPath) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      const retryHeaders = makeHeaders();
      if (!(options.body instanceof FormData) && options.body !== undefined) {
        retryHeaders['Content-Type'] = 'application/json';
      }
      res = await fetch(url, {
        method: options.method || 'GET',
        headers: retryHeaders,
        body: fetchBody,
      });
    }
  }

  if (!res.ok) {
    if (res.status === 401 && !isAuthBypassPath) {
      setAuthSession(null);
      unauthorizedHandler?.();
    }
    let message = `HTTP ${res.status}`;
    try {
      const errData = await res.json();
      if (typeof errData?.detail === 'string') {
        message = errData.detail;
      } else if (Array.isArray(errData?.detail)) {
        message = errData.detail.map((e: any) => e?.msg || JSON.stringify(e)).join('; ');
      } else if (errData?.error) {
        message = errData.error;
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message);
  }

  if (options.rawResponse) {
    return (await res.blob()) as unknown as T;
  }
  return (await res.json()) as T;
}

export const fastApiClient = {
  // Health & Auth
  health: () =>
    apiRequest<{ status: string; service: string; version: string; database: string }>('/health', {
      skipAuthRetry: true,
    }),

  bootstrapStatus: () =>
    apiRequest<{ bootstrapEnabled: boolean }>('/auth/bootstrap-status', {
      skipAuthRetry: true,
    }),

  bootstrapPassword: (payload: { email: string; newPassword: string; setupToken: string }) =>
    apiRequest<{ success: boolean; email: string }>('/auth/bootstrap-password', {
      method: 'POST',
      body: payload,
      skipAuthRetry: true,
    }),

  login: async (username: string, password: string): Promise<AuthSession> => {
    const data = await apiRequest<{
      accessToken: string;
      refreshToken: string;
      expiresIn?: number;
      user: AuthUser;
    }>('/auth/login', {
      method: 'POST',
      body: { username, password },
      skipAuthRetry: true,
    });
    const session: AuthSession = {
      accessToken: data.accessToken,
      refreshToken: data.refreshToken,
      expiresIn: data.expiresIn,
      user: data.user,
    };
    setAuthSession(session);
    return session;
  },

  me: () => apiRequest<{ user: AuthUser; policy: unknown }>('/auth/me'),

  logout: async (): Promise<void> => {
    const prev = inMemorySession;
    setAuthSession(null);
    if (!prev?.refreshToken && !prev?.accessToken) return;
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (prev.accessToken) {
        headers.Authorization = `Bearer ${prev.accessToken}`;
      }
      await fetch(`${getApiBaseUrl()}/auth/logout`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ refreshToken: prev.refreshToken || undefined }),
      });
    } catch {
      // Session already cleared in memory; ignore network error during logout
    }
  },

  // Workspace Hydration
  bootstrapWorkspace: (branchId?: string) =>
    apiRequest<WorkspaceBootstrapPayload>(
      `/workspace/bootstrap${branchId ? `?branch_id=${encodeURIComponent(branchId)}` : ''}`,
    ),

  setActiveBranch: (branchId: string) =>
    apiRequest<{ activeBranchId: string }>('/workspace/active-branch', {
      method: 'PUT',
      body: { branchId },
    }),

  // Branches & Overheads
  listBranches: () => apiRequest<FleetBranch[]>('/branches'),

  createBranch: (payload: Omit<FleetBranch, 'id'> & { id?: string }) =>
    apiRequest<FleetBranch>('/branches', { method: 'POST', body: payload }),

  updateBranch: (branchId: string, payload: Partial<FleetBranch>) =>
    apiRequest<FleetBranch>(`/branches/${encodeURIComponent(branchId)}`, {
      method: 'PATCH',
      body: payload,
    }),

  // Fleet Equipment
  updateEquipmentStatus: (
    equipmentId: string,
    payload: { status: Equipment['status']; assignedSite?: string; reason?: string },
  ) =>
    apiRequest<Equipment>(`/fleet/equipment/${encodeURIComponent(equipmentId)}/status`, {
      method: 'PATCH',
      body: payload,
    }),

  updateEquipment: (equipmentId: string, payload: Partial<Equipment>) =>
    apiRequest<Equipment>(`/fleet/equipment/${encodeURIComponent(equipmentId)}`, {
      method: 'PATCH',
      body: payload,
    }),

  bulkUpdateEquipmentCosts: (
    patches: Array<{
      equipmentId: string;
      fuelCostMonth: number;
      driverSalaryMonth: number;
      repairCostMonth: number;
      transportCostMonth: number;
      hourlyRate?: number;
      fuelRateHour?: number;
      subcontractCostMonth?: number;
      overheadsAllocated?: number;
    }>,
  ) =>
    apiRequest<{ updated: number }>('/fleet/equipment/bulk-costs', {
      method: 'PUT',
      body: patches,
    }),

  // Timesheets & Shifts
  submitShift: (payload: Omit<ShiftReport, 'id' | 'shiftNumber' | 'fuelHourlyCalculated' | 'status' | 'calculatedSalary'> & Record<string, any>) =>
    apiRequest<ShiftReport>('/timesheets/shifts/submit', { method: 'POST', body: payload }),

  approveShift: (shiftId: string) =>
    apiRequest<ShiftReport>(`/timesheets/shifts/${encodeURIComponent(shiftId)}/approve`, {
      method: 'POST',
    }),

  moderateShift: (shiftId: string, payload: Partial<ShiftReport>) =>
    apiRequest<ShiftReport>(`/timesheets/shifts/${encodeURIComponent(shiftId)}/moderate`, {
      method: 'PATCH',
      body: payload,
    }),

  getOcrStatus: () =>
    apiRequest<{
      enabled: boolean;
      engineConfigured: string;
      ready: boolean;
      activeEngine: string | null;
      readyEngines: string[];
      weightsDir: string;
      weightsCount: number;
      weightsFiles: Array<{ name: string; relativePath: string; engine: string; sizeMb: number }>;
      manifestModelsCount: number;
      minConfidence: number;
      installedLibraries: Record<string, boolean>;
      manualFallbackAlwaysSafe: boolean;
      cliCommand: string;
      reminder: string;
    }>('/timesheets/ocr-status'),

  getLastMeter: (equipmentId: string) =>
    apiRequest<{
      equipmentId: string;
      branchId: string;
      equipmentName: string;
      equipmentType: string;
      nextStartHours: number;
      source: 'previous_shift_stop' | 'equipment_current_hours' | string;
      lastShiftId?: string | null;
      lastShiftNumber?: string | null;
      lastShiftDate?: string | null;
      lastStartHours?: number | null;
      lastStopHours?: number | null;
      equipmentCurrentHours: number;
      lastShiftMileageKm: number;
      totalMileageKm: number;
      meterUnit: string;
      odometerUnit: string;
    }>(`/timesheets/last-meter/${encodeURIComponent(equipmentId)}`),

  getDriverBotShiftTemplate: (equipmentId: string) =>
    apiRequest<{
      equipmentId: string;
      startValue: number;
      stopValue: number | null;
      source: string;
      lastShiftNumber?: string | null;
      lastShiftDate?: string | null;
      ocrReady: boolean;
      ocrEngine: string | null;
      requiresManualOrPhoto: boolean;
      promptText: string;
    }>(`/driver-bot/shift-template/${encodeURIComponent(equipmentId)}`),

  ocrMeter: (
    equipmentType: string,
    imageBase64?: string,
    options?: {
      equipmentId?: string;
      meterKind?: 'hour_meter' | 'odometer';
      stage?: 'start' | 'stop' | 'both';
      previousStopValue?: number;
    },
  ) =>
    apiRequest<{
      success: boolean;
      available: boolean;
      status: string;
      mode: 'ocr' | 'manual_fallback' | string;
      needsManualInput: boolean;
      engine: string;
      meterKind: 'hour_meter' | 'odometer';
      unit: string;
      stage: 'start' | 'stop' | 'both';
      detectedValue: number | null;
      confidence: number;
      rawText: string;
      suggestedStartValue: number | null;
      discrepancyWarning: string | null;
      reminder: string;
      weightsHint?: string | null;
      extractedData: {
        hourMeterPhotoConfidence: number;
        detectedStartHours: number | null;
        detectedEndHours: number | null;
        detectedValue: number | null;
        calculatedWorkHours: number | null;
        anomalyScore: number;
        status: string;
        engine?: string;
        unit?: string;
      } | null;
    }>('/timesheets/ocr-meter', {
      method: 'POST',
      body: {
        equipmentType,
        imageBase64,
        equipmentId: options?.equipmentId,
        meterKind: options?.meterKind || 'hour_meter',
        stage: options?.stage || 'stop',
        previousStopValue: options?.previousStopValue,
      },
    }),

  // CRM Deals
  createDeal: (payload: Partial<CRMDeal>) =>
    apiRequest<CRMDeal>('/crm/deals', { method: 'POST', body: payload }),

  updateDeal: (dealId: string, payload: Partial<CRMDeal>) =>
    apiRequest<CRMDeal>(`/crm/deals/${encodeURIComponent(dealId)}`, {
      method: 'PATCH',
      body: payload,
    }),

  moveDealStage: (dealId: string, stage: CRMStage) =>
    apiRequest<CRMDeal>(`/crm/deals/${encodeURIComponent(dealId)}/stage`, {
      method: 'PATCH',
      body: { stage },
    }),

  closeDealShift: (dealId: string, payload: { date: string; shiftSlot: 1 | 2; hours: number }) =>
    apiRequest(`/crm/deals/${encodeURIComponent(dealId)}/close-shift`, {
      method: 'POST',
      body: payload,
    }),

  closeDealVolume: (dealId: string, volumeHours: number) =>
    apiRequest(`/crm/deals/${encodeURIComponent(dealId)}/close-volume`, {
      method: 'POST',
      body: { volumeHours },
    }),

  archiveExpiredDeals: () =>
    apiRequest<{ archivedCount: number }>('/crm/deals/archive-expired', { method: 'POST' }),

  // Rental Orders & Closing Docs
  createOrder: (payload: {
    branchId: string;
    dealId?: string;
    orderNumber?: string;
    clientName: string;
    clientType?: string;
    hasContract?: boolean;
    accountingSubject?: AccountingSubjectId;
    equipmentId: string;
    operatorName: string;
    siteAddress: string;
    startDate: string;
    endDate: string;
    plannedHours: number;
    hourlyRate: number;
  }) => apiRequest<RentalOrder>('/rentals/orders', { method: 'POST', body: payload }),

  toggleOrderAct: (orderId: string) =>
    apiRequest<{
      id: string;
      actSigned: boolean;
      signedAt?: string | null;
      notification?: StatusNotificationItem | null;
    }>(`/rentals/orders/${encodeURIComponent(orderId)}/toggle-act`, { method: 'PATCH' }),

  saveClosingDoc: (payload: ClosingDocumentRecord) =>
    apiRequest<{ document: ClosingDocumentRecord; notification?: StatusNotificationItem | null }>(
      '/closing-docs',
      { method: 'POST', body: payload },
    ),

  closeVolumeAndSign: (payload: {
    sourceType: 'order' | 'deal';
    sourceId: string;
    actNumber: string;
    ks2Number: string;
    ks3Number?: string;
    docDate: string;
    periodStart: string;
    periodEnd: string;
    quantity: number;
    unitLabel: string;
    rateRub: number;
    workDescription: string;
    accountingSubject: AccountingSubjectId;
  }) =>
    apiRequest<{
      act: ClosingDocumentRecord;
      ks2: ClosingDocumentRecord;
      ks3?: ClosingDocumentRecord | null;
      notification?: StatusNotificationItem | null;
    }>('/closing-docs/close-volume', { method: 'POST', body: payload }),

  issueInvoice: (payload: {
    sourceType: 'order' | 'deal';
    sourceId: string;
    invoiceNumber: string;
    invoiceDate: string;
    periodStart: string;
    periodEnd: string;
    quantity: number;
    unitLabel: string;
    rateRub: number;
    workDescription: string;
    accountingSubject: AccountingSubjectId;
    invoiceStatus: InvoiceStatus;
    paidAmountRub: number;
  }) =>
    apiRequest<{ invoice: ClosingDocumentRecord; notification?: StatusNotificationItem | null }>(
      '/closing-docs/invoices/issue',
      { method: 'POST', body: payload },
    ),

  updateInvoiceStatus: (
    sourceType: 'order' | 'deal',
    sourceId: string,
    payload: { invoiceStatus: InvoiceStatus; paidAmountRub: number },
  ) =>
    apiRequest<{
      sourceType: string;
      sourceId: string;
      invoiceStatus: InvoiceStatus;
      paidAmount: number;
      debtAmount: number;
      notification?: StatusNotificationItem | null;
    }>(
      `/closing-docs/invoices/${encodeURIComponent(sourceType)}/${encodeURIComponent(sourceId)}/status`,
      { method: 'PATCH', body: payload },
    ),

  // Drivers & Replacements & Driver Bot
  createDriver: (payload: Omit<DriverProfile, 'id'>) =>
    apiRequest<DriverProfile>('/drivers', { method: 'POST', body: payload }),

  updateDriver: (driverId: string, payload: Partial<DriverProfile>) =>
    apiRequest<DriverProfile>(`/drivers/${encodeURIComponent(driverId)}`, {
      method: 'PATCH',
      body: payload,
    }),

  setDriverReplacement: (equipmentId: string, payload: DriverReplacementRecord) =>
    apiRequest<DriverReplacementRecord>(
      `/drivers/replacements/${encodeURIComponent(equipmentId)}`,
      { method: 'PUT', body: payload },
    ),

  clearDriverReplacement: (equipmentId: string) =>
    apiRequest(`/drivers/replacements/${encodeURIComponent(equipmentId)}`, {
      method: 'DELETE',
    }),

  // Operational Chat, Files & MAX Bot
  postChatMessage: (payload: Omit<ChatMessage, 'id' | 'timestamp'>) =>
    apiRequest<ChatMessage>('/chat/messages', { method: 'POST', body: payload }),

  uploadFile: (
    file: File,
    category: 'requisites' | 'site_photo' | 'other' = 'other',
    branchId?: string,
  ) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('category', category);
    if (branchId && branchId !== 'all') {
      fd.append('branch_id', branchId);
    }
    return apiRequest<ChatAttachment>('/files/upload', { method: 'POST', body: fd });
  },

  fetchFileBlob: (fileUrlOrId: string) => {
    const trimmed = fileUrlOrId.trim();
    const path = trimmed.startsWith('/') ? trimmed : `/files/${encodeURIComponent(trimmed)}`;
    return apiRequest<Blob>(path, { rawResponse: true });
  },

  confirmWorkInChat: (payload: {
    branchId: string;
    type: 'hours' | 'shift_close' | 'volume_trips';
    value: string;
    shiftId?: string;
    equipmentId?: string;
    dealId?: string;
    requestLabel?: string;
    comment?: string;
  }) =>
    apiRequest<{ success: boolean; chatMessage: ChatMessage }>('/chat/confirm-work', {
      method: 'POST',
      body: payload,
    }),

  queryChatAgent: (payload: {
    query: string;
    history?: Array<{ role: string; text: string }>;
    branchId?: string;
    branchName?: string;
    chatMessages?: unknown[];
    knowledgeBase?: unknown[];
    crmDeals?: unknown[];
    rentalOrders?: unknown[];
    fleetUnits?: unknown[];
    drivers?: unknown[];
    legalDocuments?: unknown[];
    closingDocs?: unknown[];
    shiftReports?: unknown[];
    llmConfig?: { model?: string; systemInstructionSuffix?: string };
  }) =>
    apiRequest<{
      success: boolean;
      model: string;
      data: {
        answer: string;
        chatSummary?: string;
        suggestedReply?: string;
        matchedSources?: Array<{ sourceType: string; title: string; detail: string }>;
      };
    }>('/chat/agent', { method: 'POST', body: payload }),

  updateMaxBotConfig: (branchId: string, config: MaxCustomerBotConfig) =>
    apiRequest<MaxCustomerBotConfig>(`/max-bot/config/${encodeURIComponent(branchId)}`, {
      method: 'PUT',
      body: config,
    }),

  // Legal Registry & Knowledge Base
  createLegalDocument: (payload: Partial<LegalDocument>) =>
    apiRequest<LegalDocument>('/legal/documents', { method: 'POST', body: payload }),

  updateLegalDocument: (
    docId: string,
    payload: Partial<LegalDocument> & { actionDetails?: string },
  ) =>
    apiRequest<LegalDocument>(`/legal/documents/${encodeURIComponent(docId)}`, {
      method: 'PATCH',
      body: payload,
    }),

  importLegalDocuments: (items: Partial<LegalDocument>[]) =>
    apiRequest<LegalDocument[]>('/legal/documents/import', { method: 'POST', body: items }),

  autoCustomerContract: (payload: {
    branchId: string;
    clientName: string;
    subjectId: AccountingSubjectId;
    hasContract: boolean;
    orderNumber?: string;
  }) =>
    apiRequest<LegalDocument>('/legal/documents/auto-from-customer', {
      method: 'POST',
      body: payload,
    }),

  publishLegalToKb: (
    docId: string,
    payload: { mode: 'anonymized' | 'full'; targetCategory: KnowledgeDoc['category'] },
  ) =>
    apiRequest<KnowledgeDoc>(`/legal/documents/${encodeURIComponent(docId)}/publish-to-kb`, {
      method: 'POST',
      body: payload,
    }),

  logLegalExport: (documentId: string | null, details: string) =>
    apiRequest<{ logged: boolean }>('/legal/export-log', {
      method: 'POST',
      body: { documentId, details },
    }),

  reindexKnowledgeBase: (indexedCategories?: KnowledgeDoc['category'][]) =>
    apiRequest<{ reindexedDocs: number; chunksCount: number; lastIndexedAt: string }>(
      '/knowledge/reindex',
      {
        method: 'POST',
        body: indexedCategories ? { indexedCategories } : {},
      },
    ),

  // Notifications, 1C, Admin, Telemetry, AI, Anomalies
  updateNotificationSettings: (payload: StatusNotificationSettings) =>
    apiRequest<StatusNotificationSettings>('/notifications/settings', {
      method: 'PUT',
      body: payload,
    }),

  markNotificationsRead: (branchId?: string) =>
    apiRequest<{ success: boolean }>('/notifications/mark-read', {
      method: 'POST',
      body: branchId ? { branchId } : {},
    }),

  save1CConfig: (payload: OneCIntegrationConfig) =>
    apiRequest<OneCIntegrationConfig>('/integrations/1c/config', {
      method: 'PUT',
      body: payload,
    }),

  test1CConnection: (payload: {
    subjectId: AccountingSubjectId;
    entityName?: string;
    odataUrl: string;
    apiLogin?: string;
    exchangeFormat?: string;
  }) =>
    apiRequest<{ connected: boolean; checkedAt: string; message: string }>(
      '/integrations/1c/test-connection',
      { method: 'POST', body: payload },
    ),

  saveAdminConfig: (payload: SystemAdminConfig & { adminConfirmationAllowed?: boolean }) =>
    apiRequest<SystemAdminConfig & { adminConfirmationAllowed?: boolean }>('/admin/config', {
      method: 'PUT',
      body: payload,
    }),

  getAdminUsers: () => apiRequest<AdminUserRecord[]>('/admin/users'),

  resetAdminUserPassword: (userId: string, newPassword: string) =>
    apiRequest<{ success: boolean; userId: string; email: string }>(
      `/admin/users/${encodeURIComponent(userId)}/reset-password`,
      { method: 'POST', body: { newPassword } },
    ),

  patchConfirmationGate: (adminConfirmationAllowed: boolean) =>
    apiRequest<{ adminConfirmationAllowed: boolean }>('/admin/confirmation-gate', {
      method: 'PATCH',
      body: { adminConfirmationAllowed },
    }),

  getTelemetryPresets: () =>
    apiRequest<{
      presets: Array<{
        id: string;
        label: string;
        provider: string;
        protocol: string;
        defaultUrl: string;
        defaultPort: number;
        authMode: 'bearer_token' | 'api_key_header' | 'basic' | 'none';
        description: string;
      }>;
      webhookPath: string;
      webhookSecretConfigured: boolean;
      glonassTokenConfigured: boolean;
      allowLocalNetworkProbes: boolean;
    }>('/telemetry/connectors/presets'),

  testTelemetryConnection: (payload: {
    provider: string;
    protocol: string;
    endpointUrl: string;
    serverPort: number;
    pollIntervalSec: number;
    authMode?: 'bearer_token' | 'api_key_header' | 'basic' | 'none';
    apiKeyHeader?: string;
    tlsVerify?: boolean;
  }) =>
    apiRequest<{ connected: boolean; checkedAt: string; statusCode?: number | null; message: string }>(
      '/telemetry/test-connection',
      { method: 'POST', body: payload },
    ),

  updateTelemetryBinding: (equipmentId: string, payload: TelemetryEquipmentBinding) =>
    apiRequest(`/telemetry/bindings/${encodeURIComponent(equipmentId)}`, {
      method: 'PUT',
      body: payload,
    }),

  queryAiAnalyst: (
    payload: {
      query: string;
      agentType: string;
      contextData?: Record<string, any>;
      llmConfig?: Record<string, any>;
    },
    customEndpoint?: string,
  ) =>
    apiRequest<{ success: boolean; source: string; data: any }>(
      customEndpoint || '/ai/query',
      { method: 'POST', body: payload },
    ),

  resolveAnomaly: (anomalyId: string) =>
    apiRequest<{ id: string; resolved: boolean }>(
      `/ai/anomalies/${encodeURIComponent(anomalyId)}/resolve`,
      { method: 'PATCH' },
    ),

  // Excel (.xlsx) Exchange (100% server-side openpyxl)
  exportBranchExcel: (scope: string, branchId: string) =>
    apiRequest<Blob>(
      `/exchange/excel/export?scope=${encodeURIComponent(scope)}&branch_id=${encodeURIComponent(branchId)}`,
      { rawResponse: true },
    ),

  exportBranchesSummaryExcel: (periodLabel: string) =>
    apiRequest<Blob>(
      `/exchange/excel/export?scope=branches_summary&period_label=${encodeURIComponent(periodLabel)}`,
      { rawResponse: true },
    ),

  downloadExcelTemplate: () =>
    apiRequest<Blob>('/exchange/excel/template', { rawResponse: true }),

  buildExcelWorkbook: (payload: {
    filename: string;
    sheets: Array<{
      name: string;
      rows: Array<Record<string, unknown>>;
      columns?: string[];
      colWidths?: number[];
    }>;
  }) =>
    apiRequest<Blob>('/exchange/excel/build', {
      method: 'POST',
      body: payload,
      rawResponse: true,
    }),

  parseExcelPreview: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return apiRequest<{
      success: boolean;
      fileName: string;
      sheetNames: string[];
      sheets: Record<string, Array<Record<string, unknown>>>;
      summary: {
        equipmentCount: number;
        shiftsCount: number;
        ordersCount: number;
        firstSheetRows: number;
      };
      previewEquipment: Array<{
        inventoryNumber: string;
        name: string;
        type: string;
        brand: string;
        plateNumber: string;
        status: string;
        assignedSite: string;
        assignedOperator: string;
        monthHours: number;
        hourlyRate: number;
        revenueMonth: number;
      }>;
    }>('/exchange/excel/parse-preview', { method: 'POST', body: fd });
  },

  importBranchExcel: (file: File, mode: 'merge' | 'replace', branchId: string) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('mode', mode);
    fd.append('branch_id', branchId);
    return apiRequest<{
      success: boolean;
      branchId: string;
      importedUnits: number;
      importedShifts: number;
      importedOrders: number;
      mode: 'merge' | 'replace';
    }>('/exchange/excel/import', { method: 'POST', body: fd });
  },
};
