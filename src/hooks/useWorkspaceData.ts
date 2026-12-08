import { useCallback, useEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import type { NavTab } from '../components/Sidebar';
import type { LawyerTab } from '../components/views/ContractsView';
import {
  AnomalyAlert,
  ChatMessage,
  ClosingDocumentRecord,
  CRMDeal,
  DriverProfile,
  DriverReplacementRecord,
  Equipment,
  FleetBranch,
  KnowledgeDoc,
  LegalDocument,
  LegalHistoryEntry,
  LegalRole,
  MaxCustomerBotConfig,
  OneCIntegrationConfig,
  RentalOrder,
  ShiftReport,
  StatusNotificationItem,
  StatusNotificationSettings,
  SystemAdminConfig,
  SystemRoleId
} from '../types';
import { defaultOneCConfig } from '../utils/accounting1c';
import { defaultSystemAdminConfig, mergeAdminConfig } from '../utils/adminConfig';
import { DEFAULT_STATUS_NOTIFICATION_SETTINGS } from '../utils/closingDocuments';
import { AuthSession, fastApiClient } from '../services/apiClient';
import { archiveExpiredCompletedDeals, RunBackendSyncFn, SyncNotice } from './types';

export const ORDERED_NAV_TABS: NavTab[] = [
  'dashboard',
  'fleet_manager',
  'fleet',
  'rentals',
  'crm',
  'timesheets',
  'chat',
  'ai_analyst',
  'contracts',
  'knowledge',
  'branches',
  'admin_panel',
  'integrations_1c'
];

interface UseWorkspaceDataParams {
  authSessionRef: MutableRefObject<AuthSession | null>;
  setAuthSessionState: Dispatch<SetStateAction<AuthSession | null>>;
  setBootstrapError: Dispatch<SetStateAction<string | null>>;
}

export function useWorkspaceData({
  authSessionRef,
  setAuthSessionState,
  setBootstrapError
}: UseWorkspaceDataParams) {
  const [isBootstrapping, setIsBootstrapping] = useState<boolean>(false);
  const [syncNotice, setSyncNotice] = useState<SyncNotice | null>(null);

  const [currentTab, setCurrentTab] = useState<NavTab>('dashboard');
  const [branches, setBranches] = useState<FleetBranch[]>([]);
  const [activeBranchId, setActiveBranchId] = useState<string | 'all'>('branch-hq');
  const activeBranchIdRef = useRef<string | 'all'>('branch-hq');
  const rollbackTimerRef = useRef<number | null>(null);

  const [equipmentList, setEquipmentList] = useState<Equipment[]>([]);
  const [deals, setDeals] = useState<CRMDeal[]>([]);
  const [orders, setOrders] = useState<RentalOrder[]>([]);
  const [closingDocs, setClosingDocs] = useState<ClosingDocumentRecord[]>([]);
  const [notificationSettings, setNotificationSettings] =
    useState<StatusNotificationSettings>(DEFAULT_STATUS_NOTIFICATION_SETTINGS);
  const [statusNotifications, setStatusNotifications] = useState<StatusNotificationItem[]>([]);
  const [shiftReports, setShiftReports] = useState<ShiftReport[]>([]);
  const [anomalies, setAnomalies] = useState<AnomalyAlert[]>([]);
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [legalDocuments, setLegalDocuments] = useState<LegalDocument[]>([]);
  const [legalHistory, setLegalHistory] = useState<LegalHistoryEntry[]>([]);
  const [legalRole, setLegalRole] = useState<LegalRole>('lawyer');
  const [contractsTabRequest, setContractsTabRequest] = useState<{
    tab: LawyerTab;
    docCode?: string;
    nonce: number;
  } | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [adminConfirmationAllowed, setAdminConfirmationAllowed] = useState<boolean>(false);
  const [drivers, setDrivers] = useState<DriverProfile[]>([]);
  const [driverReplacements, setDriverReplacements] = useState<
    Record<string, DriverReplacementRecord>
  >({});
  const [maxBotConfigs, setMaxBotConfigs] = useState<Record<string, MaxCustomerBotConfig>>({});
  const [oneCConfig, setOneCConfig] = useState<OneCIntegrationConfig>(defaultOneCConfig);
  const [adminConfig, setAdminConfig] = useState<SystemAdminConfig>(defaultSystemAdminConfig);

  useEffect(() => {
    activeBranchIdRef.current = activeBranchId;
  }, [activeBranchId]);

  useEffect(() => {
    return () => {
      if (rollbackTimerRef.current !== null) {
        window.clearTimeout(rollbackTimerRef.current);
      }
    };
  }, []);

  const hydrateWorkspace = useCallback(
    async (
      session: AuthSession,
      requestedBranchId?: string,
      options?: { silent?: boolean }
    ) => {
      const silent = Boolean(options?.silent);
      if (!silent) {
        setIsBootstrapping(true);
        setBootstrapError(null);
      }
      try {
        const data = await fastApiClient.bootstrapWorkspace(requestedBranchId);
        const mergedCfg = mergeAdminConfig(data.adminConfig);
        const branchList = Array.isArray(data.branches) ? data.branches : [];

        setBranches(branchList);
        if (!silent) {
          setActiveBranchId(
            data.activeBranchId === 'all' && branchList.length > 0 && !requestedBranchId
              ? branchList[0].id
              : data.activeBranchId || branchList[0]?.id || 'all'
          );
        }
        setEquipmentList(Array.isArray(data.equipmentList) ? data.equipmentList : []);
        const { next: cleanedDeals } = archiveExpiredCompletedDeals(
          Array.isArray(data.deals) ? data.deals : []
        );
        setDeals(cleanedDeals);
        setOrders(Array.isArray(data.orders) ? data.orders : []);
        setClosingDocs(Array.isArray(data.closingDocs) ? data.closingDocs : []);
        setShiftReports(Array.isArray(data.shiftReports) ? data.shiftReports : []);
        setDrivers(Array.isArray(data.drivers) ? data.drivers : []);
        setDriverReplacements(data.driverReplacements || {});
        setAnomalies(Array.isArray(data.anomalies) ? data.anomalies : []);
        setChatMessages(Array.isArray(data.chatMessages) ? data.chatMessages : []);
        setLegalDocuments(Array.isArray(data.legalDocuments) ? data.legalDocuments : []);
        setLegalHistory(Array.isArray(data.legalHistory) ? data.legalHistory : []);
        setDocs(Array.isArray(data.knowledgeDocs) ? data.knowledgeDocs : []);
        setMaxBotConfigs(data.maxBotConfigs || {});
        if (data.oneCConfig) {
          setOneCConfig(data.oneCConfig);
        }
        setAdminConfig(mergedCfg);
        setAdminConfirmationAllowed(Boolean(data.adminConfig?.adminConfirmationAllowed));
        setNotificationSettings({
          ...DEFAULT_STATUS_NOTIFICATION_SETTINGS,
          ...(data.notificationSettings || {})
        });
        setStatusNotifications(
          Array.isArray(data.statusNotifications) ? data.statusNotifications : []
        );

        const userRole = session.user.role as SystemRoleId;
        if (userRole === 'lawyer') {
          setLegalRole('lawyer');
        } else if (userRole === 'admin' || userRole === 'top_manager') {
          setLegalRole('admin');
        }

        const rolePages = mergedCfg.accessPolicies?.[userRole]?.pages;
        if (rolePages) {
          setCurrentTab(prev => {
            if (rolePages[prev] && rolePages[prev] !== 'hidden') return prev;
            if (userRole === 'driver') {
              if (rolePages.chat !== 'hidden') return 'chat';
              if (rolePages.timesheets !== 'hidden') return 'timesheets';
            }
            const firstVisible = ORDERED_NAV_TABS.find(
              tab => rolePages[tab] && rolePages[tab] !== 'hidden'
            );
            return firstVisible || prev;
          });
        }
        return true;
      } catch (err: any) {
        const errMsg =
          err?.message || 'Не удалось загрузить рабочее пространство из FastAPI + PostgreSQL 17.';
        if (silent) {
          setSyncNotice({
            kind: 'error',
            text: `Не удалось восстановить актуальные данные из БД: ${errMsg}`,
            rehydrating: false
          });
          return false;
        }
        setBootstrapError(errMsg);
        void fastApiClient.logout();
        setAuthSessionState(null);
        return false;
      } finally {
        if (!silent) {
          setIsBootstrapping(false);
        }
      }
    },
    [setAuthSessionState, setBootstrapError]
  );

  const runBackendSync: RunBackendSyncFn = useCallback(
    (label, task, options) => {
      const shouldRollback = options?.rollbackOnError !== false;
      return task.catch((err: any) => {
        const msg = err?.message || 'Ошибка синхронизации с PostgreSQL 17';
        if (options?.onErrorRollback) {
          options.onErrorRollback();
        }
        const currentSession = authSessionRef.current;
        if (shouldRollback && currentSession) {
          setSyncNotice({
            kind: 'error',
            text: `${label}: ${msg}. Восстанавливаем данные из PostgreSQL 17...`,
            rehydrating: true
          });
          if (rollbackTimerRef.current !== null) {
            window.clearTimeout(rollbackTimerRef.current);
          }
          rollbackTimerRef.current = window.setTimeout(() => {
            rollbackTimerRef.current = null;
            const latestSession = authSessionRef.current;
            if (!latestSession) return;
            const branchScope =
              activeBranchIdRef.current === 'all' ? undefined : activeBranchIdRef.current;
            void hydrateWorkspace(latestSession, branchScope, { silent: true }).then(ok => {
              if (ok) {
                setSyncNotice({
                  kind: 'error',
                  text: `${label}: ${msg}. Локальные изменения откачены к состоянию БД.`,
                  rehydrating: false
                });
              }
            });
          }, 250);
        } else {
          setSyncNotice({
            kind: 'error',
            text: `${label}: ${msg}`,
            rehydrating: false
          });
        }
        return undefined;
      });
    },
    [authSessionRef, hydrateWorkspace]
  );

  const handleLogout = useCallback(() => {
    void fastApiClient.logout();
    setAuthSessionState(null);
    setBootstrapError(null);
    setSyncNotice(null);
    setBranches([]);
    setEquipmentList([]);
    setDeals([]);
    setOrders([]);
    setClosingDocs([]);
    setShiftReports([]);
    setAnomalies([]);
    setDocs([]);
    setLegalDocuments([]);
    setLegalHistory([]);
    setChatMessages([]);
    setDrivers([]);
    setDriverReplacements({});
    setMaxBotConfigs({});
    setStatusNotifications([]);
  }, [setAuthSessionState, setBootstrapError]);

  const handleUpdateEquipmentList = useCallback(
    (nextList: Equipment[]) => {
      setEquipmentList(nextList);
      const patches = nextList.map(eq => ({
        equipmentId: eq.id,
        fuelCostMonth: Math.round(eq.fuelCostMonth),
        driverSalaryMonth: Math.round(eq.driverSalaryMonth),
        repairCostMonth: Math.round(eq.repairCostMonth),
        transportCostMonth: Math.round(eq.transportCostMonth),
        hourlyRate: Math.round(eq.hourlyRate),
        fuelRateHour: eq.fuelRateHour,
        subcontractCostMonth: Math.round(eq.subcontractCostMonth ?? 0),
        overheadsAllocated: Math.round(eq.overheadsAllocated)
      }));
      runBackendSync(
        'Обновление переменных расходов парка',
        fastApiClient.bulkUpdateEquipmentCosts(patches)
      );
    },
    [runBackendSync]
  );

  const handleSaveAdminConfig = useCallback(
    (nextConfig: SystemAdminConfig) => {
      setAdminConfig(nextConfig);
      runBackendSync(
        'Сохранение системных настроек',
        fastApiClient.saveAdminConfig({
          ...nextConfig,
          adminConfirmationAllowed
        })
      );
    },
    [adminConfirmationAllowed, runBackendSync]
  );

  const handleSaveOneCConfig = useCallback(
    (nextConfig: OneCIntegrationConfig) => {
      setOneCConfig(nextConfig);
      runBackendSync('Сохранение настроек 1С', fastApiClient.save1CConfig(nextConfig));
    },
    [runBackendSync]
  );

  const handleSelectBranch = useCallback(
    (branchId: string | 'all') => {
      setActiveBranchId(branchId);
      runBackendSync('Смена активного участка', fastApiClient.setActiveBranch(branchId));
    },
    [runBackendSync]
  );

  return {
    isBootstrapping,
    syncNotice,
    setSyncNotice,
    currentTab,
    setCurrentTab,
    branches,
    setBranches,
    activeBranchId,
    setActiveBranchId,
    equipmentList,
    setEquipmentList,
    deals,
    setDeals,
    orders,
    setOrders,
    closingDocs,
    setClosingDocs,
    notificationSettings,
    setNotificationSettings,
    statusNotifications,
    setStatusNotifications,
    shiftReports,
    setShiftReports,
    anomalies,
    setAnomalies,
    docs,
    setDocs,
    legalDocuments,
    setLegalDocuments,
    legalHistory,
    setLegalHistory,
    legalRole,
    setLegalRole,
    contractsTabRequest,
    setContractsTabRequest,
    chatMessages,
    setChatMessages,
    adminConfirmationAllowed,
    setAdminConfirmationAllowed,
    drivers,
    setDrivers,
    driverReplacements,
    setDriverReplacements,
    maxBotConfigs,
    setMaxBotConfigs,
    oneCConfig,
    setOneCConfig,
    adminConfig,
    setAdminConfig,
    hydrateWorkspace,
    runBackendSync,
    handleLogout,
    handleUpdateEquipmentList,
    handleSaveAdminConfig,
    handleSaveOneCConfig,
    handleSelectBranch
  };
}
