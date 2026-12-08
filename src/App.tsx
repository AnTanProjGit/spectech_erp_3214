/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Header } from './components/Header';
import { Sidebar } from './components/Sidebar';
import { DashboardView } from './components/views/DashboardView';
import { FleetView } from './components/views/FleetView';
import { RentalsView } from './components/views/RentalsView';
import { CrmView } from './components/views/CrmView';
import { TimesheetsView } from './components/views/TimesheetsView';
import { AiAnalystView } from './components/views/AiAnalystView';
import { KnowledgeBaseView } from './components/views/KnowledgeBaseView';
import { Integrations1CView } from './components/views/Integrations1CView';
import { BranchesView } from './components/views/BranchesView';
import { ChatView, CustomerChatTarget } from './components/views/ChatView';
import { AdminPanelView } from './components/views/AdminPanelView';
import { FleetManagerView } from './components/views/FleetManagerView';
import { ContractsView } from './components/views/ContractsView';

import { LoginModal } from './components/LoginModal';
import { QuickShiftModal } from './components/QuickShiftModal';
import { NewDealModal } from './components/NewDealModal';
import { EquipmentDetailModal } from './components/EquipmentDetailModal';
import { ExcelExchangeModal } from './components/ExcelExchangeModal';
import { ClosingDocsModal, ClosingModalTarget } from './components/ClosingDocsModal';
import { StatusNotificationSettingsModal } from './components/StatusNotificationSettingsModal';

import {
  ClosingDocumentRecord,
  Equipment,
  FleetBranch,
  ChatAttachment,
  ChatConfirmation,
  ChatMessage,
  DriverProfile,
  DriverReplacementRecord,
  MaxCustomerBotConfig,
  SystemRoleId
} from './types';
import {
  CLOSING_DOC_KIND_LABELS,
  deriveActServicesPrefix,
  generateClosingDocPlainText
} from './utils/closingDocuments';
import { AuthSession, fastApiClient } from './services/apiClient';
import { formatNowTimestamp, replaceLeadingPrefix } from './hooks/types';
import { useAuthSession } from './hooks/useAuthSession';
import { useWorkspaceData } from './hooks/useWorkspaceData';
import { useShiftActions } from './hooks/useShiftActions';
import { useCrmActions } from './hooks/useCrmActions';
import { useLegalActions } from './hooks/useLegalActions';
import { useClosingDocsActions } from './hooks/useClosingDocsActions';

export default function App() {
  const {
    authSession,
    setAuthSessionState,
    authSessionRef,
    bootstrapError,
    setBootstrapError
  } = useAuthSession();

  const {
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
  } = useWorkspaceData({
    authSessionRef,
    setAuthSessionState,
    setBootstrapError
  });

  const handleSaveBranch = async (updatedBranch: FleetBranch): Promise<boolean> => {
    const prevBranch = branches.find(b => b.id === updatedBranch.id);
    const cleanCode =
      updatedBranch.code.trim().toUpperCase() || prevBranch?.code || 'FIL';
    const normalizedBranch: FleetBranch = {
      ...updatedBranch,
      code: cleanCode,
      documentFlow: {
        ...updatedBranch.documentFlow,
        orderPrefix:
          updatedBranch.documentFlow.orderPrefix.trim() ||
          prevBranch?.documentFlow.orderPrefix ||
          `RO-${cleanCode}-`,
        waybillPrefix:
          updatedBranch.documentFlow.waybillPrefix.trim() ||
          prevBranch?.documentFlow.waybillPrefix ||
          `ПЛ-${cleanCode}-`,
        shiftPrefix:
          updatedBranch.documentFlow.shiftPrefix.trim() ||
          prevBranch?.documentFlow.shiftPrefix ||
          `SH-${cleanCode}-`,
        actPrefix:
          updatedBranch.documentFlow.actPrefix.trim() ||
          prevBranch?.documentFlow.actPrefix ||
          `КС2-${cleanCode}-`,
        oneCDepartmentCode:
          updatedBranch.documentFlow.oneCDepartmentCode.trim() ||
          prevBranch?.documentFlow.oneCDepartmentCode ||
          `ПОДР-${cleanCode}-01`
      }
    };

    setBranches(prev => prev.map(b => (b.id === normalizedBranch.id ? normalizedBranch : b)));
    const saveTask = runBackendSync(
      'Сохранение настроек участка',
      fastApiClient.updateBranch(normalizedBranch.id, {
        code: normalizedBranch.code,
        name: normalizedBranch.name,
        city: normalizedBranch.city,
        isHeadquarters: normalizedBranch.isHeadquarters,
        fleetManagerName: normalizedBranch.fleetManagerName,
        fleetManagerPhone: normalizedBranch.fleetManagerPhone,
        chiefMechanicName: normalizedBranch.chiefMechanicName,
        chiefMechanicPhone: normalizedBranch.chiefMechanicPhone,
        baseAddress: normalizedBranch.baseAddress,
        regularClients: normalizedBranch.regularClients,
        documentFlow: normalizedBranch.documentFlow,
        fixedOverheads: normalizedBranch.fixedOverheads
      })
    );

    if (prevBranch) {
      const oldOrderPrefix = prevBranch.documentFlow.orderPrefix;
      const newOrderPrefix = normalizedBranch.documentFlow.orderPrefix;
      const oldWaybillPrefix = prevBranch.documentFlow.waybillPrefix;
      const newWaybillPrefix = normalizedBranch.documentFlow.waybillPrefix;
      const oldShiftPrefix = prevBranch.documentFlow.shiftPrefix;
      const newShiftPrefix = normalizedBranch.documentFlow.shiftPrefix;
      const oldActPrefix = prevBranch.documentFlow.actPrefix;
      const newActPrefix = normalizedBranch.documentFlow.actPrefix;
      const oldActServicesPrefix = deriveActServicesPrefix(oldActPrefix, prevBranch.code);
      const newActServicesPrefix = deriveActServicesPrefix(
        newActPrefix,
        normalizedBranch.code
      );
      const oldOneCCode = prevBranch.documentFlow.oneCDepartmentCode;
      const newOneCCode = normalizedBranch.documentFlow.oneCDepartmentCode;

      const orderPrefixChanged = oldOrderPrefix !== newOrderPrefix;
      const waybillPrefixChanged = oldWaybillPrefix !== newWaybillPrefix;
      const shiftPrefixChanged = oldShiftPrefix !== newShiftPrefix;
      const actPrefixChanged = oldActPrefix !== newActPrefix;
      const actServicesPrefixChanged = oldActServicesPrefix !== newActServicesPrefix;
      const oneCCodeChanged = oldOneCCode !== newOneCCode;
      const branchMetaChanged =
        prevBranch.name !== normalizedBranch.name ||
        prevBranch.city !== normalizedBranch.city ||
        prevBranch.fleetManagerName !== normalizedBranch.fleetManagerName ||
        prevBranch.baseAddress !== normalizedBranch.baseAddress ||
        prevBranch.code !== normalizedBranch.code;

      const remapActNumber = (val?: string) => {
        if (!val) return val;
        const afterServices = replaceLeadingPrefix(
          val,
          oldActServicesPrefix,
          newActServicesPrefix
        );
        return replaceLeadingPrefix(afterServices, oldActPrefix, newActPrefix);
      };

      const remapKs2Number = (val?: string) =>
        val ? replaceLeadingPrefix(val, oldActPrefix, newActPrefix) : val;

      const replaceTextTokens = (text: string) => {
        let out = text;
        if (orderPrefixChanged) out = out.split(oldOrderPrefix).join(newOrderPrefix);
        if (waybillPrefixChanged) out = out.split(oldWaybillPrefix).join(newWaybillPrefix);
        if (shiftPrefixChanged) out = out.split(oldShiftPrefix).join(newShiftPrefix);
        if (actPrefixChanged) out = out.split(oldActPrefix).join(newActPrefix);
        if (actServicesPrefixChanged) {
          out = out.split(oldActServicesPrefix).join(newActServicesPrefix);
        }
        if (oneCCodeChanged) out = out.split(oldOneCCode).join(newOneCCode);
        return out;
      };

      if (orderPrefixChanged || actPrefixChanged || actServicesPrefixChanged) {
        setOrders(prev =>
          prev.map(order =>
            order.branchId === normalizedBranch.id
              ? {
                  ...order,
                  orderNumber: replaceLeadingPrefix(
                    order.orderNumber,
                    oldOrderPrefix,
                    newOrderPrefix
                  ),
                  actNumber: remapActNumber(order.actNumber),
                  ks2Number: remapKs2Number(order.ks2Number)
                }
              : order
          )
        );
      }

      if (actPrefixChanged || actServicesPrefixChanged) {
        setDeals(prev =>
          prev.map(deal =>
            deal.branchId === normalizedBranch.id
              ? {
                  ...deal,
                  actNumber: remapActNumber(deal.actNumber),
                  ks2Number: remapKs2Number(deal.ks2Number)
                }
              : deal
          )
        );
      }

      const updatedClosingDocsMap = new Map<string, ClosingDocumentRecord>();
      if (
        orderPrefixChanged ||
        actPrefixChanged ||
        actServicesPrefixChanged ||
        oneCCodeChanged ||
        branchMetaChanged
      ) {
        setClosingDocs(prev =>
          prev.map(doc => {
            if (doc.branchId !== normalizedBranch.id) return doc;
            const nextNumber =
              doc.kind === 'ks2'
                ? remapKs2Number(doc.number) || doc.number
                : doc.kind === 'act_services'
                ? remapActNumber(doc.number) || doc.number
                : doc.number;
            const nextOrderOrDealNumber =
              doc.sourceType === 'order'
                ? replaceLeadingPrefix(
                    doc.orderOrDealNumber,
                    oldOrderPrefix,
                    newOrderPrefix
                  )
                : doc.orderOrDealNumber;
            const updatedDoc: ClosingDocumentRecord = {
              ...doc,
              number: nextNumber,
              orderOrDealNumber: nextOrderOrDealNumber
            };
            updatedDoc.contentText = generateClosingDocPlainText(
              updatedDoc,
              normalizedBranch,
              oneCConfig
            );
            updatedClosingDocsMap.set(updatedDoc.id, updatedDoc);
            return updatedDoc;
          })
        );
      }

      if (
        orderPrefixChanged ||
        waybillPrefixChanged ||
        shiftPrefixChanged ||
        actPrefixChanged ||
        actServicesPrefixChanged ||
        oneCCodeChanged ||
        branchMetaChanged
      ) {
        setLegalDocuments(prev =>
          prev.map(doc => {
            if (doc.branchId !== normalizedBranch.id) return doc;

            if (doc.id.startsWith('leg-cdoc-')) {
              const cdocId = doc.id.slice('leg-'.length);
              const syncedClosing = updatedClosingDocsMap.get(cdocId);
              if (syncedClosing) {
                return {
                  ...doc,
                  number: syncedClosing.number,
                  title: `${CLOSING_DOC_KIND_LABELS[syncedClosing.kind]} № ${syncedClosing.number} (${syncedClosing.clientName})`,
                  linkedOrderNumber: syncedClosing.orderOrDealNumber,
                  content: syncedClosing.contentText
                };
              }
              const isKs2 = doc.id.endsWith('-ks2');
              const isAct = doc.id.endsWith('-act_services');
              const nextNumber = isKs2
                ? remapKs2Number(doc.number) || doc.number
                : isAct
                ? remapActNumber(doc.number) || doc.number
                : doc.number;
              const nextLinked = doc.linkedOrderNumber
                ? replaceLeadingPrefix(
                    doc.linkedOrderNumber,
                    oldOrderPrefix,
                    newOrderPrefix
                  )
                : doc.linkedOrderNumber;
              return {
                ...doc,
                number: nextNumber,
                linkedOrderNumber: nextLinked,
                title:
                  doc.number !== nextNumber
                    ? doc.title.split(doc.number).join(nextNumber)
                    : doc.title,
                content: replaceTextTokens(
                  doc.number !== nextNumber
                    ? doc.content.split(doc.number).join(nextNumber)
                    : doc.content
                )
              };
            }

            const nextNumber = replaceLeadingPrefix(
              doc.number,
              oldOrderPrefix,
              newOrderPrefix
            );
            const nextLinked = doc.linkedOrderNumber
              ? replaceLeadingPrefix(
                  doc.linkedOrderNumber,
                  oldOrderPrefix,
                  newOrderPrefix
                )
              : doc.linkedOrderNumber;

            let nextTitle = doc.title;
            if (doc.number !== nextNumber) {
              nextTitle = nextTitle.split(doc.number).join(nextNumber);
            }
            nextTitle = replaceTextTokens(nextTitle);

            let nextContent = doc.content;
            if (doc.number !== nextNumber) {
              nextContent = nextContent.split(doc.number).join(nextNumber);
            }
            if (
              doc.linkedOrderNumber &&
              nextLinked &&
              doc.linkedOrderNumber !== nextLinked
            ) {
              nextContent = nextContent.split(doc.linkedOrderNumber).join(nextLinked);
            }
            nextContent = replaceTextTokens(nextContent);

            const nextDisputeReason = doc.disputeReason
              ? replaceTextTokens(doc.disputeReason)
              : doc.disputeReason;

            return {
              ...doc,
              number: nextNumber,
              linkedOrderNumber: nextLinked,
              title: nextTitle,
              disputeReason: nextDisputeReason,
              content: nextContent
            };
          })
        );
      }

      if (shiftPrefixChanged || waybillPrefixChanged) {
        setShiftReports(prev =>
          prev.map(shift => {
            if (shift.branchId !== normalizedBranch.id) return shift;
            return {
              ...shift,
              shiftNumber: replaceLeadingPrefix(
                shift.shiftNumber,
                oldShiftPrefix,
                newShiftPrefix
              ),
              waybillNumber: shift.waybillNumber
                ? replaceLeadingPrefix(
                    shift.waybillNumber,
                    oldWaybillPrefix,
                    newWaybillPrefix
                  )
                : undefined
            };
          })
        );
      }

      if (shiftPrefixChanged) {
        setAnomalies(prev =>
          prev.map(anomaly =>
            anomaly.branchId === normalizedBranch.id
              ? {
                  ...anomaly,
                  title: anomaly.title.split(oldShiftPrefix).join(newShiftPrefix),
                  description: anomaly.description
                    .split(oldShiftPrefix)
                    .join(newShiftPrefix)
                }
              : anomaly
          )
        );
      }

      if (
        shiftPrefixChanged ||
        waybillPrefixChanged ||
        orderPrefixChanged ||
        actPrefixChanged ||
        actServicesPrefixChanged ||
        oneCCodeChanged
      ) {
        setChatMessages(prev =>
          prev.map(msg => {
            if (msg.branchId !== normalizedBranch.id) return msg;
            return {
              ...msg,
              text: replaceTextTokens(msg.text),
              confirmation: msg.confirmation
                ? {
                    ...msg.confirmation,
                    shiftNumber: msg.confirmation.shiftNumber
                      ? replaceLeadingPrefix(
                          msg.confirmation.shiftNumber,
                          oldShiftPrefix,
                          newShiftPrefix
                        )
                      : msg.confirmation.shiftNumber
                  }
                : undefined
            };
          })
        );
      }
    }

    const savedBranch = await saveTask;
    if (savedBranch && typeof savedBranch === 'object') {
      setBranches(prev =>
        prev.map(branch =>
          branch.id === normalizedBranch.id ? (savedBranch as FleetBranch) : branch
        )
      );
      return true;
    }
    return false;
  };

  const handleCreateBranch = (newBranch: FleetBranch) => {
    const cleanCode = newBranch.code.trim().toUpperCase() || 'FIL';
    const tempId = newBranch.id;
    const normalizedNew: FleetBranch = {
      ...newBranch,
      code: cleanCode,
      documentFlow: {
        ...newBranch.documentFlow,
        orderPrefix: newBranch.documentFlow.orderPrefix.trim() || `RO-${cleanCode}-`,
        waybillPrefix:
          newBranch.documentFlow.waybillPrefix.trim() || `ПЛ-${cleanCode}-`,
        shiftPrefix: newBranch.documentFlow.shiftPrefix.trim() || `SH-${cleanCode}-`,
        actPrefix: newBranch.documentFlow.actPrefix.trim() || `КС2-${cleanCode}-`,
        oneCDepartmentCode:
          newBranch.documentFlow.oneCDepartmentCode.trim() || `ПОДР-${cleanCode}-01`
      }
    };
    setBranches(prev => [...prev, normalizedNew]);
    runBackendSync(
      'Создание участка',
      fastApiClient
        .createBranch({
          code: normalizedNew.code,
          name: normalizedNew.name,
          city: normalizedNew.city,
          isHeadquarters: normalizedNew.isHeadquarters,
          fleetManagerName: normalizedNew.fleetManagerName,
          fleetManagerPhone: normalizedNew.fleetManagerPhone,
          chiefMechanicName: normalizedNew.chiefMechanicName,
          chiefMechanicPhone: normalizedNew.chiefMechanicPhone,
          baseAddress: normalizedNew.baseAddress,
          regularClients: normalizedNew.regularClients,
          documentFlow: normalizedNew.documentFlow,
          fixedOverheads: normalizedNew.fixedOverheads
        })
        .then(created => {
          setBranches(prev => prev.map(b => (b.id === tempId ? created : b)));
        })
    );
  };

  const activeBranch: FleetBranch | null =
    activeBranchId === 'all'
      ? null
      : branches.find(b => b.id === activeBranchId) || branches[0] || null;

  const isIsolatedWorkspace =
    activeBranch !== null && activeBranch.documentFlow.isolateCrmAndErp;

  const scopedEquipment = isIsolatedWorkspace
    ? equipmentList.filter(e => e.branchId === activeBranch.id)
    : equipmentList;
  const scopedDeals = isIsolatedWorkspace
    ? deals.filter(d => d.branchId === activeBranch.id)
    : deals;
  const scopedOrders = isIsolatedWorkspace
    ? orders.filter(o => o.branchId === activeBranch.id)
    : orders;
  const scopedShiftReports = isIsolatedWorkspace
    ? shiftReports.filter(s => s.branchId === activeBranch.id)
    : shiftReports;
  const scopedAnomalies = isIsolatedWorkspace
    ? anomalies.filter(a => a.branchId === activeBranch.id)
    : anomalies;
  const scopedChatMessages = isIsolatedWorkspace
    ? chatMessages.filter(m => m.branchId === activeBranch.id)
    : chatMessages;
  const scopedDrivers = isIsolatedWorkspace
    ? drivers.filter(d => d.branchId === activeBranch.id)
    : drivers;
  const scopedClosingDocs = isIsolatedWorkspace
    ? closingDocs.filter(d => d.branchId === activeBranch.id)
    : closingDocs;

  const activeDealsCount = scopedDeals.filter(d => d.stage === 'active').length;
  const activeOrdersCount = scopedOrders.filter(o => o.status === 'active').length;
  const activeRequestsCount = activeDealsCount + activeOrdersCount;
  const hasActiveRequest = activeRequestsCount > 0;

  // Sidebar collapse state
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [fleetConfirmRequest, setFleetConfirmRequest] = useState<{
    dealId?: string;
    confirmType?: ChatConfirmation['type'];
    nonce: number;
  } | null>(null);
  const [chatTargetRequest, setChatTargetRequest] = useState<CustomerChatTarget | null>(
    null
  );

  // Modals
  const [isShiftModalOpen, setIsShiftModalOpen] = useState(false);
  const [isDealModalOpen, setIsDealModalOpen] = useState(false);
  const [isExcelModalOpen, setIsExcelModalOpen] = useState(false);
  const [selectedEquipmentForDetail, setSelectedEquipmentForDetail] =
    useState<Equipment | null>(null);
  const [closingModalTarget, setClosingModalTarget] = useState<ClosingModalTarget | null>(
    null
  );
  const [isNotificationModalOpen, setIsNotificationModalOpen] = useState(false);
  const [activeStatusToast, setActiveStatusToast] = useState<{
    id: string;
    title: string;
    message: string;
  } | null>(null);

  // Domain action handlers (decomposed into src/hooks/*)
  const handleSendChatMessage = (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => {
    const tempId = `chat-${Date.now()}`;
    const newMsg: ChatMessage = {
      ...msg,
      id: tempId,
      timestamp: formatNowTimestamp()
    };
    setChatMessages(prev => [...prev, newMsg]);
    runBackendSync(
      'Отправка сообщения в чат',
      fastApiClient.postChatMessage(msg).then(created => {
        setChatMessages(prev => prev.map(m => (m.id === tempId ? created : m)));
      })
    );
  };

  const {
    appendLegalHistory,
    handleCreateLegalDocument,
    handleUpdateLegalDocument,
    handleImportLegalDocuments,
    handleSaveLegalDocToBase,
    handleLogLegalExport,
    handleOpenCustomerContract
  } = useLegalActions({
    branches,
    orders,
    deals,
    oneCConfig,
    legalDocuments,
    setLegalDocuments,
    setLegalHistory,
    setDocs,
    setContractsTabRequest,
    setCurrentTab,
    runBackendSync
  });

  const {
    handleSaveClosingDoc,
    handleCloseVolumeAndSign,
    handleIssueInvoice,
    handleUpdateInvoiceStatus,
    handleUpdateNotificationSettings,
    handleMarkNotificationsRead,
    handleToggleActSigned
  } = useClosingDocsActions({
    activeBranch,
    activeBranchId,
    orders,
    setOrders,
    deals,
    setDeals,
    setClosingDocs,
    setLegalDocuments,
    appendLegalHistory,
    notificationSettings,
    setNotificationSettings,
    setStatusNotifications,
    setActiveStatusToast,
    maxBotConfigs,
    setChatMessages,
    handleSendChatMessage,
    runBackendSync
  });

  const {
    handleCreateShift,
    handleModerateShift,
    handleApproveShift,
    handleToggleAdminPermission
  } = useShiftActions({
    activeBranch,
    equipmentList,
    setEquipmentList,
    setShiftReports,
    setAnomalies,
    adminConfirmationAllowed,
    setAdminConfirmationAllowed,
    hasActiveRequest,
    runBackendSync
  });

  const {
    handleCreateDeal,
    handleUpdateDeal,
    handleMoveDealStage,
    handleCloseDealShift,
    handleCloseDealVolume
  } = useCrmActions({
    authSession,
    branches,
    equipmentList,
    deals,
    setDeals,
    oneCConfig,
    handleSendChatMessage,
    handleCloseVolumeAndSign,
    runBackendSync
  });

  const handleUpdateEquipmentSite = (eqId: string, site: string) => {
    setEquipmentList(prev =>
      prev.map(e => (e.id === eqId ? { ...e, assignedSite: site } : e))
    );
    runBackendSync(
      'Назначение объекта технике',
      fastApiClient.updateEquipment(eqId, { assignedSite: site })
    );
  };

  const handleUpdateMaxBotConfig = (
    branchId: string,
    config: MaxCustomerBotConfig
  ) => {
    setMaxBotConfigs(prev => ({ ...prev, [branchId]: config }));
    runBackendSync(
      'Настройка клиент-бота MAX',
      fastApiClient.updateMaxBotConfig(branchId, config)
    );
  };

  const handleOpenCustomerChat = (payload: {
    branchId: string;
    clientName: string;
    contactPerson: string;
    phone: string;
    dealId?: string;
  }) => {
    if (activeBranch && activeBranch.id !== payload.branchId) {
      handleSelectBranch(payload.branchId);
    }
    setChatTargetRequest({
      ...payload,
      nonce: Date.now()
    });
    setCurrentTab('chat');
  };

  const handleUpdateDriver = (updatedDriver: DriverProfile) => {
    setDrivers(prev =>
      prev.map(d => (d.id === updatedDriver.id ? updatedDriver : d))
    );
    runBackendSync(
      'Обновление карточки машиниста',
      fastApiClient.updateDriver(updatedDriver.id, {
        name: updatedDriver.name,
        phone: updatedDriver.phone,
        maxLinked: updatedDriver.maxLinked,
        cardLast4: updatedDriver.cardLast4,
        cardLimitRub: updatedDriver.cardLimitRub,
        assignedEquipmentIds: updatedDriver.assignedEquipmentIds,
        shiftRoster: updatedDriver.shiftRoster,
        needsReplacement: updatedDriver.needsReplacement,
        replacementReason: updatedDriver.replacementReason,
        timesheetDays: updatedDriver.timesheetDays
      })
    );
  };

  const handleAddDriver = (newDriver: DriverProfile) => {
    const tempId = newDriver.id;
    setDrivers(prev => [newDriver, ...prev]);
    runBackendSync(
      'Добавление машиниста',
      fastApiClient
        .createDriver({
          branchId: newDriver.branchId,
          name: newDriver.name,
          phone: newDriver.phone,
          maxLinked: newDriver.maxLinked,
          cardLast4: newDriver.cardLast4,
          cardLimitRub: newDriver.cardLimitRub,
          assignedEquipmentIds: newDriver.assignedEquipmentIds,
          shiftRoster: newDriver.shiftRoster,
          needsReplacement: newDriver.needsReplacement,
          replacementReason: newDriver.replacementReason,
          timesheetDays: newDriver.timesheetDays
        })
        .then(created => {
          setDrivers(prev => prev.map(d => (d.id === tempId ? created : d)));
        })
    );
  };

  const handleSetReplacement = (
    equipmentId: string,
    record: DriverReplacementRecord | null
  ) => {
    setDriverReplacements(prev => {
      const next = { ...prev };
      if (record === null) {
        delete next[equipmentId];
      } else {
        next[equipmentId] = record;
      }
      return next;
    });
    if (record === null) {
      runBackendSync(
        'Снятие замены машиниста',
        fastApiClient.clearDriverReplacement(equipmentId)
      );
    } else {
      runBackendSync(
        'Назначение замены машиниста',
        fastApiClient.setDriverReplacement(equipmentId, record)
      );
    }
  };

  const handleSendAttachmentToChat = (payload: {
    branchId: string;
    attachment: ChatAttachment;
    text: string;
    senderName: string;
  }) => {
    const resolvedBranchId =
      payload.branchId || activeBranch?.id || 'branch-hq';
    handleSendChatMessage({
      branchId: resolvedBranchId,
      senderName: payload.senderName,
      senderRole: 'fleet_manager',
      text: payload.text,
      attachment: payload.attachment
    });
  };

  const handleConfirmWork = (payload: {
    type: ChatConfirmation['type'];
    value: string;
    shiftId?: string;
    equipmentId?: string;
    requestLabel?: string;
    comment?: string;
  }) => {
    if (!adminConfirmationAllowed || !hasActiveRequest) return;

    const targetShift = payload.shiftId
      ? shiftReports.find(s => s.id === payload.shiftId)
      : undefined;
    const targetEq = payload.equipmentId
      ? equipmentList.find(e => e.id === payload.equipmentId)
      : undefined;

    if (targetShift) {
      setShiftReports(prev =>
        prev.map(s =>
          s.id === targetShift.id ? { ...s, status: 'approved' as const } : s
        )
      );
    }

    const labelMap: Record<ChatConfirmation['type'], string> = {
      hours: 'Подтверждены часы работы',
      shift_close: 'Закрытие смены (ЭСМ-7)',
      volume_trips: 'Подтверждён объём (рейсы)'
    };

    const resolvedBranchId =
      targetShift?.branchId ||
      targetEq?.branchId ||
      activeBranch?.id ||
      'branch-hq';

    const tempId = `chat-${Date.now()}`;
    const confirmMsg: ChatMessage = {
      id: tempId,
      branchId: resolvedBranchId,
      senderName: 'Администратор системы',
      senderRole: 'admin',
      text:
        payload.comment ||
        `${labelMap[payload.type]} (${payload.value})${
          payload.requestLabel
            ? ` по активной заявке «${payload.requestLabel}»`
            : ''
        }. Отметка зафиксирована с разрешения администратора.`,
      timestamp: formatNowTimestamp(),
      confirmation: {
        type: payload.type,
        label: labelMap[payload.type],
        value: payload.value,
        shiftNumber: targetShift?.shiftNumber,
        equipmentName: targetEq
          ? `[${targetEq.inventoryNumber}] ${targetEq.name}`
          : undefined,
        approvedByAdmin: true
      }
    };
    setChatMessages(prev => [...prev, confirmMsg]);

    runBackendSync(
      'Подтверждение работ в чате',
      fastApiClient
        .confirmWorkInChat({
          branchId: resolvedBranchId,
          type: payload.type,
          value: payload.value,
          shiftId: payload.shiftId,
          equipmentId: payload.equipmentId,
          requestLabel: payload.requestLabel,
          comment: payload.comment
        })
        .then(res => {
          if (res?.chatMessage) {
            setChatMessages(prev =>
              prev.map(m => (m.id === tempId ? res.chatMessage : m))
            );
          }
        })
    );
  };

  const handleResolveAnomaly = (anomalyId: string) => {
    setAnomalies(prev =>
      prev.map(a => (a.id === anomalyId ? { ...a, resolved: true } : a))
    );
    runBackendSync('Закрытие инцидента ГСМ', fastApiClient.resolveAnomaly(anomalyId));
  };

  const handleEditEquipmentStatus = (
    eqId: string,
    newStatus: Equipment['status']
  ) => {
    setEquipmentList(prev =>
      prev.map(e => (e.id === eqId ? { ...e, status: newStatus } : e))
    );
    if (selectedEquipmentForDetail && selectedEquipmentForDetail.id === eqId) {
      setSelectedEquipmentForDetail(prev =>
        prev ? { ...prev, status: newStatus } : null
      );
    }
    runBackendSync(
      'Изменение статуса техники',
      fastApiClient.updateEquipmentStatus(eqId, { status: newStatus })
    );
  };

  const handleExcelImportSuccess = async (result: {
    branchId: string;
    importedUnits: number;
    importedShifts: number;
    importedOrders: number;
    mode: 'merge' | 'replace';
  }) => {
    if (authSession) {
      await hydrateWorkspace(authSession);
    }
    setSyncNotice({
      kind: 'info',
      text: `Импорт Excel сохранён в PostgreSQL (${result.branchId}): техники ${result.importedUnits}, смен ${result.importedShifts}, заказов ${result.importedOrders}.`
    });
  };

  if (!authSession) {
    return (
      <LoginModal
        initialError={bootstrapError}
        onLoginSuccess={session => {
          setBootstrapError(null);
          setAuthSessionState(session);
          hydrateWorkspace(session);
        }}
      />
    );
  }

  if (isBootstrapping) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl px-8 py-6 text-center space-y-3 shadow-2xl max-w-md w-full">
          <div className="w-8 h-8 rounded-full border-2 border-amber-400 border-t-transparent animate-spin mx-auto" />
          <div className="text-sm font-semibold text-white">
            Загрузка SpecialTech AI ERP из PostgreSQL 17...
          </div>
          <div className="text-xs text-slate-400">
            Синхронизация участков, техники, смен ЭСМ-7, договоров и CRM
          </div>
        </div>
      </div>
    );
  }

  const unresolvedAnomaliesCount = scopedAnomalies.filter(a => !a.resolved).length;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans selection:bg-amber-500 selection:text-slate-950">
      {/* Top Header */}
      <Header
        equipmentList={scopedEquipment}
        anomalies={scopedAnomalies}
        branches={branches}
        activeBranchId={activeBranchId}
        onSelectBranch={handleSelectBranch}
        onOpenBranchesSettings={() => setCurrentTab('branches')}
        onOpenShiftModal={() => setIsShiftModalOpen(true)}
        onOpenDealModal={() => setIsDealModalOpen(true)}
        onOpenAiAnalyst={() => setCurrentTab('ai_analyst')}
        onOpenFleetManager={() => setCurrentTab('fleet_manager')}
        onOpenDashboard={() => setCurrentTab('dashboard')}
        adminConfirmationAllowed={adminConfirmationAllowed}
        onToggleAdminPermission={handleToggleAdminPermission}
        isSidebarCollapsed={isSidebarCollapsed}
        onToggleSidebar={() => setIsSidebarCollapsed(prev => !prev)}
        currentUser={authSession.user}
        onLogout={handleLogout}
      />

      {syncNotice && (
        <div
          className={`px-4 py-2 text-xs flex flex-wrap items-center justify-between gap-2 border-b ${
            syncNotice.kind === 'info'
              ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-200'
              : 'bg-rose-500/15 border-rose-500/40 text-rose-200'
          }`}
        >
          <span>{syncNotice.text}</span>
          <div className="flex items-center gap-3">
            {syncNotice.kind === 'error' && authSession && (
              <button
                type="button"
                disabled={Boolean(syncNotice.rehydrating)}
                onClick={() => {
                  const branchScope = activeBranchId === 'all' ? undefined : activeBranchId;
                  setSyncNotice(prev => (prev ? { ...prev, rehydrating: true } : prev));
                  void hydrateWorkspace(authSession, branchScope, { silent: true }).then(ok => {
                    if (ok) {
                      setSyncNotice({
                        kind: 'info',
                        text: 'Состояние синхронизировано с PostgreSQL 17.'
                      });
                    }
                  });
                }}
                className="px-2.5 py-0.5 rounded border border-rose-400/40 bg-rose-500/20 hover:bg-rose-500/30 disabled:opacity-50 text-rose-100 font-semibold cursor-pointer"
              >
                {syncNotice.rehydrating ? 'Синхронизация...' : 'Повторить'}
              </button>
            )}
            <button
              type="button"
              onClick={() => setSyncNotice(null)}
              className={`font-semibold cursor-pointer ${
                syncNotice.kind === 'info'
                  ? 'text-emerald-300 hover:text-white'
                  : 'text-rose-300 hover:text-white'
              }`}
            >
              Скрыть
            </button>
          </div>
        </div>
      )}

      {/* Main Body with Sidebar + Active View */}
      <div className="flex-1 flex overflow-hidden">
        <Sidebar
          currentTab={currentTab}
          onSelectTab={setCurrentTab}
          unresolvedAnomaliesCount={unresolvedAnomaliesCount}
          chatMessagesCount={scopedChatMessages.length}
          isCollapsed={isSidebarCollapsed}
          onToggleCollapse={() => setIsSidebarCollapsed(prev => !prev)}
          onOpenExcelExchange={() => setIsExcelModalOpen(true)}
        />

        <main className="flex-1 overflow-y-auto bg-slate-950">
          {currentTab === 'dashboard' && (
            <DashboardView
              equipmentList={scopedEquipment}
              anomalies={scopedAnomalies}
              shiftReports={scopedShiftReports}
              activeBranch={activeBranch}
              branches={branches}
              onSelectEquipment={setSelectedEquipmentForDetail}
              onOpenAiAnalyst={() => setCurrentTab('ai_analyst')}
              onNavigateToTab={setCurrentTab}
              onResolveAnomaly={handleResolveAnomaly}
              onSelectBranch={handleSelectBranch}
            />
          )}

          {currentTab === 'fleet_manager' && (
            <FleetManagerView
              branches={branches}
              activeBranch={activeBranch}
              equipmentList={equipmentList}
              deals={deals}
              orders={orders}
              shiftReports={shiftReports}
              drivers={drivers}
              replacements={driverReplacements}
              oneCConfig={oneCConfig}
              legalDocuments={legalDocuments}
              maxBotConfigs={maxBotConfigs}
              onUpdateMaxBotConfig={handleUpdateMaxBotConfig}
              onSaveBranch={handleSaveBranch}
              onSelectBranchWorkspace={branchId => {
                handleSelectBranch(branchId);
              }}
              onSubmitDeal={handleCreateDeal}
              onUpdateDeal={handleUpdateDeal}
              onSubmitShift={handleCreateShift}
              onModerateShift={handleModerateShift}
              onEditEquipmentStatus={handleEditEquipmentStatus}
              onUpdateEquipmentSite={handleUpdateEquipmentSite}
              onUpdateDriver={handleUpdateDriver}
              onAddDriver={handleAddDriver}
              onSetReplacement={handleSetReplacement}
              onSendChatMessage={handleSendChatMessage}
              onSendAttachmentToChat={handleSendAttachmentToChat}
              onOpenAdminPanel={() => setCurrentTab('admin_panel')}
              adminConfirmationAllowed={adminConfirmationAllowed}
              onToggleAdminPermission={handleToggleAdminPermission}
              onConfirmWork={handleConfirmWork}
              confirmRequest={fleetConfirmRequest}
              onOpenCrm={() => setCurrentTab('crm')}
              onOpenContract={handleOpenCustomerContract}
              onOpenCustomerChat={handleOpenCustomerChat}
            />
          )}

          {currentTab === 'fleet' && (
            <FleetView
              equipmentList={scopedEquipment}
              activeBranch={activeBranch}
              branches={branches}
              onSelectEquipment={setSelectedEquipmentForDetail}
              onAddEquipmentClick={() => {}}
              onOpenExcelExchange={() => setIsExcelModalOpen(true)}
            />
          )}

          {currentTab === 'rentals' && (
            <RentalsView
              orders={scopedOrders}
              equipmentList={scopedEquipment}
              activeBranch={activeBranch}
              branches={branches}
              oneCConfig={oneCConfig}
              savedClosingDocs={scopedClosingDocs}
              unreadNotificationsCount={
                (isIsolatedWorkspace
                  ? statusNotifications.filter(n => n.branchId === activeBranch?.id)
                  : statusNotifications
                ).filter(n => !n.read).length
              }
              onToggleActSigned={handleToggleActSigned}
              onOpenDealModal={() => setIsDealModalOpen(true)}
              onOpenClosingModal={setClosingModalTarget}
              onQuickSaveClosingDoc={handleSaveClosingDoc}
              onUpdateInvoiceStatus={handleUpdateInvoiceStatus}
              onOpenNotificationSettings={() => setIsNotificationModalOpen(true)}
            />
          )}

          {currentTab === 'crm' && (
            <CrmView
              deals={scopedDeals}
              activeBranch={activeBranch}
              branches={branches}
              drivers={scopedDrivers}
              equipmentList={scopedEquipment}
              replacements={driverReplacements}
              oneCConfig={oneCConfig}
              savedClosingDocs={scopedClosingDocs}
              unreadNotificationsCount={
                (isIsolatedWorkspace
                  ? statusNotifications.filter(n => n.branchId === activeBranch?.id)
                  : statusNotifications
                ).filter(n => !n.read).length
              }
              adminConfirmationAllowed={adminConfirmationAllowed}
              onMoveDealStage={handleMoveDealStage}
              onOpenDealModal={() => setIsDealModalOpen(true)}
              onCloseDealShift={handleCloseDealShift}
              onCloseDealVolume={handleCloseDealVolume}
              onCloseShiftForDeal={dealId => {
                setFleetConfirmRequest({
                  dealId,
                  confirmType: 'shift_close',
                  nonce: Date.now()
                });
                setCurrentTab('fleet_manager');
              }}
              onOpenClosingModal={setClosingModalTarget}
              onQuickSaveClosingDoc={handleSaveClosingDoc}
              onUpdateInvoiceStatus={handleUpdateInvoiceStatus}
              onOpenNotificationSettings={() => setIsNotificationModalOpen(true)}
            />
          )}

          {currentTab === 'timesheets' && (
            <TimesheetsView
              shiftReports={scopedShiftReports}
              equipmentList={scopedEquipment}
              drivers={scopedDrivers}
              activeBranch={activeBranch}
              branches={branches}
              tableConfig={adminConfig.tables.timesheets}
              adminConfirmationAllowed={adminConfirmationAllowed}
              hasActiveRequest={hasActiveRequest}
              onApproveShift={handleApproveShift}
              onUpdateDriver={handleUpdateDriver}
              onAddDriver={handleAddDriver}
            />
          )}

          {currentTab === 'chat' && (
            <ChatView
              messages={scopedChatMessages}
              deals={scopedDeals}
              activeBranch={activeBranch}
              branches={branches}
              orders={scopedOrders}
              equipmentList={scopedEquipment}
              drivers={scopedDrivers}
              shiftReports={scopedShiftReports}
              knowledgeDocs={docs}
              legalDocuments={legalDocuments}
              closingDocs={scopedClosingDocs}
              llmConfig={adminConfig.llm}
              requestedChatTarget={chatTargetRequest}
              onSendMessage={handleSendChatMessage}
            />
          )}

          {currentTab === 'ai_analyst' && (
            <AiAnalystView
              equipmentList={scopedEquipment}
              anomalies={scopedAnomalies}
              deals={scopedDeals}
              orders={scopedOrders}
              shiftReports={scopedShiftReports}
              oneCConfig={oneCConfig}
              activeBranch={activeBranch}
              llmConfig={adminConfig.llm}
            />
          )}

          {currentTab === 'contracts' && (
            <ContractsView
              documents={legalDocuments}
              history={legalHistory}
              knowledgeDocs={docs}
              branches={branches}
              activeBranch={activeBranch}
              currentRole={legalRole}
              onChangeRole={setLegalRole}
              onCreateDocument={handleCreateLegalDocument}
              onUpdateDocument={handleUpdateLegalDocument}
              onImportDocuments={handleImportLegalDocuments}
              onSaveToKnowledgeBase={handleSaveLegalDocToBase}
              onLogExport={handleLogLegalExport}
              onOpenKnowledgeBase={() => setCurrentTab('knowledge')}
              requestedTab={contractsTabRequest}
            />
          )}

          {currentTab === 'knowledge' && (
            <KnowledgeBaseView
              docs={docs}
              onOpenAiWithContext={() => {
                setCurrentTab('ai_analyst');
              }}
              onOpenContractsTemplates={docCode => {
                setContractsTabRequest({
                  tab: 'templates',
                  docCode,
                  nonce: Date.now()
                });
                setCurrentTab('contracts');
              }}
            />
          )}

          {currentTab === 'branches' && (
            <BranchesView
              branches={branches}
              activeBranchId={activeBranchId}
              equipmentList={equipmentList}
              deals={deals}
              orders={orders}
              onSelectBranchWorkspace={branchId => {
                handleSelectBranch(branchId);
                setCurrentTab('dashboard');
              }}
              onOpenFleetManager={branchId => {
                handleSelectBranch(branchId);
                setCurrentTab('fleet_manager');
              }}
              onSaveBranch={handleSaveBranch}
              onCreateBranch={handleCreateBranch}
            />
          )}

          {currentTab === 'admin_panel' && (
            <AdminPanelView
              canManageUsers={authSession?.user.role === 'admin'}
              config={adminConfig}
              knowledgeDocsCount={docs.length}
              branches={branches}
              equipmentList={equipmentList}
              onSaveConfig={handleSaveAdminConfig}
              onSaveBranch={handleSaveBranch}
              onUpdateEquipmentList={handleUpdateEquipmentList}
              onOpenKnowledgeBase={() => setCurrentTab('knowledge')}
            />
          )}

          {currentTab === 'integrations_1c' && (
            <Integrations1CView
              config={oneCConfig}
              onSaveConfig={handleSaveOneCConfig}
              branches={branches}
              onOpenBranches={() => setCurrentTab('branches')}
            />
          )}
        </main>
      </div>

      {/* Modals */}
      <QuickShiftModal
        isOpen={isShiftModalOpen}
        onClose={() => setIsShiftModalOpen(false)}
        equipmentList={scopedEquipment}
        shiftReports={scopedShiftReports}
        drivers={scopedDrivers}
        deals={scopedDeals}
        orders={scopedOrders}
        replacements={driverReplacements}
        activeBranch={activeBranch}
        branches={branches}
        onSubmitShift={handleCreateShift}
        onSendChatNote={payload =>
          handleSendChatMessage({
            branchId: payload.branchId,
            senderName: payload.senderName,
            senderRole: 'driver',
            text: payload.text
          })
        }
        onOpenFleetManagerPanel={() => setCurrentTab('fleet_manager')}
        onOpenAdminPanel={() => setCurrentTab('admin_panel')}
      />

      <NewDealModal
        isOpen={isDealModalOpen}
        onClose={() => setIsDealModalOpen(false)}
        equipmentList={scopedEquipment}
        drivers={scopedDrivers}
        replacements={driverReplacements}
        deals={scopedDeals}
        orders={scopedOrders}
        branches={branches}
        activeBranch={activeBranch}
        oneCConfig={oneCConfig}
        onSubmitDeal={handleCreateDeal}
        onSendAttachmentToChat={handleSendAttachmentToChat}
        onSendChatMessage={handleSendChatMessage}
      />

      <EquipmentDetailModal
        equipment={selectedEquipmentForDetail}
        onClose={() => setSelectedEquipmentForDetail(null)}
        onEditStatus={handleEditEquipmentStatus}
      />

      <ExcelExchangeModal
        isOpen={isExcelModalOpen}
        onClose={() => setIsExcelModalOpen(false)}
        data={{
          equipmentList,
          shiftReports,
          deals,
          orders,
          branches,
          activeBranch
        }}
        currentUserRole={authSession.user.role as SystemRoleId}
        onImportSuccess={handleExcelImportSuccess}
      />

      <ClosingDocsModal
        target={closingModalTarget}
        equipmentList={scopedEquipment}
        branches={branches}
        oneCConfig={oneCConfig}
        savedClosingDocs={scopedClosingDocs}
        onClose={() => setClosingModalTarget(null)}
        onSaveClosingDoc={handleSaveClosingDoc}
        onCloseVolumeAndSign={handleCloseVolumeAndSign}
        onIssueInvoice={handleIssueInvoice}
        onUpdateInvoiceStatus={handleUpdateInvoiceStatus}
      />

      <StatusNotificationSettingsModal
        isOpen={isNotificationModalOpen}
        settings={notificationSettings}
        notifications={
          isIsolatedWorkspace
            ? statusNotifications.filter(n => n.branchId === activeBranch?.id)
            : statusNotifications
        }
        onClose={() => setIsNotificationModalOpen(false)}
        onUpdateSettings={handleUpdateNotificationSettings}
        onMarkAllRead={handleMarkNotificationsRead}
      />

      {activeStatusToast && (
        <div className="fixed bottom-4 right-4 z-[60] max-w-md bg-slate-900 border border-amber-500/50 rounded-xl shadow-2xl p-3 flex items-start gap-2.5">
          <div className="w-2 h-2 rounded-full bg-emerald-400 mt-1.5 shrink-0" />
          <div className="flex-1 min-w-0">
            <div className="text-xs font-bold text-white">
              {activeStatusToast.title}
            </div>
            <div className="text-[11px] text-slate-300 mt-0.5 leading-snug">
              {activeStatusToast.message}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setActiveStatusToast(null)}
            className="text-slate-400 hover:text-white text-xs px-1 cursor-pointer"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}
