import type { Dispatch, SetStateAction } from 'react';
import {
  ChatMessage,
  ClosingDocumentRecord,
  CRMDeal,
  FleetBranch,
  InvoiceStatus,
  LegalDocument,
  LegalHistoryEntry,
  MaxCustomerBotConfig,
  RentalOrder,
  StatusNotificationItem,
  StatusNotificationSettings
} from '../types';
import {
  CLOSING_DOC_KIND_LABELS,
  INVOICE_STATUS_META
} from '../utils/closingDocuments';
import { fastApiClient } from '../services/apiClient';
import { formatNowTimestamp, RunBackendSyncFn } from './types';

interface StatusToast {
  id: string;
  title: string;
  message: string;
}

interface UseClosingDocsActionsParams {
  activeBranch: FleetBranch | null | undefined;
  activeBranchId: string | 'all';
  orders: RentalOrder[];
  setOrders: Dispatch<SetStateAction<RentalOrder[]>>;
  deals: CRMDeal[];
  setDeals: Dispatch<SetStateAction<CRMDeal[]>>;
  setClosingDocs: Dispatch<SetStateAction<ClosingDocumentRecord[]>>;
  setLegalDocuments: Dispatch<SetStateAction<LegalDocument[]>>;
  appendLegalHistory: (entry: Omit<LegalHistoryEntry, 'id' | 'timestamp'>) => void;
  notificationSettings: StatusNotificationSettings;
  setNotificationSettings: Dispatch<SetStateAction<StatusNotificationSettings>>;
  setStatusNotifications: Dispatch<SetStateAction<StatusNotificationItem[]>>;
  setActiveStatusToast: Dispatch<SetStateAction<StatusToast | null>>;
  maxBotConfigs: Record<string, MaxCustomerBotConfig>;
  setChatMessages: Dispatch<SetStateAction<ChatMessage[]>>;
  handleSendChatMessage: (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => void;
  runBackendSync: RunBackendSyncFn;
}

export function useClosingDocsActions({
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
}: UseClosingDocsActionsParams) {
  const dispatchStatusNotification = (
    payload: {
      branchId: string;
      category: StatusNotificationItem['category'];
      title: string;
      message: string;
      entityLabel: string;
    },
    skipBackendChatSync = false
  ) => {
    if (!notificationSettings.enabled) return;
    if (
      payload.category === 'act_ks2' &&
      !notificationSettings.onVolumeCloseActKs2 &&
      !notificationSettings.onActSignedChange
    ) {
      return;
    }
    if (payload.category === 'invoice' && !notificationSettings.onInvoiceIssued) {
      return;
    }
    if (
      payload.category === 'payment_status' &&
      !notificationSettings.onInvoiceStatusChange
    ) {
      return;
    }

    const channels = ['ERP журнал'];
    if (notificationSettings.sendToBranchChat) channels.push('Чат участка');
    if (
      notificationSettings.sendToMaxClientBot &&
      maxBotConfigs[payload.branchId]?.enabled
    ) {
      channels.push('Клиент-бот MAX');
    }

    const item: StatusNotificationItem = {
      id: `notif-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      timestamp: formatNowTimestamp(),
      branchId: payload.branchId,
      title: payload.title,
      message: payload.message,
      category: payload.category,
      entityLabel: payload.entityLabel,
      channels,
      read: false
    };

    setStatusNotifications(prev => [item, ...prev].slice(0, 80));

    setActiveStatusToast({
      id: item.id,
      title: item.title,
      message: item.message
    });
    setTimeout(() => {
      setActiveStatusToast(curr => (curr?.id === item.id ? null : curr));
    }, 5500);

    if (notificationSettings.sendToBranchChat) {
      if (skipBackendChatSync) {
        const localChatMsg: ChatMessage = {
          id: `chat-${Date.now()}`,
          branchId: payload.branchId,
          senderName: 'Уведомление ERP',
          senderRole: 'admin',
          text: `[${payload.title}] ${payload.message}`,
          timestamp: formatNowTimestamp()
        };
        setChatMessages(prev => [...prev, localChatMsg]);
      } else {
        handleSendChatMessage({
          branchId: payload.branchId,
          senderName: 'Уведомление ERP',
          senderRole: 'admin',
          text: `[${payload.title}] ${payload.message}`
        });
      }
    }
  };

  const syncClosingDocToSourceAndLegal = (
    doc: ClosingDocumentRecord,
    opts?: {
      markActSigned?: boolean;
      invoiceStatus?: InvoiceStatus;
      paidAmountRub?: number;
    }
  ) => {
    const roundedTotal = Math.round(doc.totalAmountRub);
    const roundedRate = Math.round(doc.rateRub);
    const roundedVat = Math.round(doc.vatAmountRub);
    const roundedPaidOpt =
      opts?.paidAmountRub !== undefined ? Math.round(opts.paidAmountRub) : undefined;

    const savedDoc: ClosingDocumentRecord = {
      ...doc,
      rateRub: roundedRate,
      totalAmountRub: roundedTotal,
      vatAmountRub: roundedVat,
      savedToBase: true,
      savedAt: doc.savedAt || formatNowTimestamp()
    };

    setClosingDocs(prev => {
      const exists = prev.some(d => d.id === savedDoc.id);
      return exists
        ? prev.map(d => (d.id === savedDoc.id ? savedDoc : d))
        : [savedDoc, ...prev];
    });

    const legalDocId = `leg-${savedDoc.id}`;
    const legalTitle = `${CLOSING_DOC_KIND_LABELS[savedDoc.kind]} № ${savedDoc.number} (${savedDoc.clientName})`;
    const legalEntry: LegalDocument = {
      id: legalDocId,
      number: savedDoc.number,
      title: legalTitle,
      kind: 'addendum',
      branchId: savedDoc.branchId,
      counterparty: savedDoc.clientName,
      accountingSubject: savedDoc.accountingSubject,
      status: 'active',
      createdAt: savedDoc.date,
      updatedAt: savedDoc.date,
      authorName: 'ERP / Закрытие объёма',
      amountRub: roundedTotal,
      linkedOrderNumber: savedDoc.orderOrDealNumber,
      inKnowledgeBase: true,
      content: savedDoc.contentText
    };

    setLegalDocuments(prev => {
      const exists = prev.some(d => d.id === legalDocId);
      return exists
        ? prev.map(d => (d.id === legalDocId ? legalEntry : d))
        : [legalEntry, ...prev];
    });

    appendLegalHistory({
      documentId: legalDocId,
      documentNumber: savedDoc.number,
      documentTitle: legalTitle,
      action: 'saved_to_base',
      actorRole: 'admin',
      actorName: 'Закрытие объёма / Аренда и CRM',
      details: `${CLOSING_DOC_KIND_LABELS[savedDoc.kind]} на сумму ${roundedTotal.toLocaleString('ru-RU')} ₽ сохранён в базу.`
    });

    if (savedDoc.sourceType === 'order') {
      setOrders(prev =>
        prev.map(o => {
          if (o.id !== savedDoc.sourceId) return o;
          return {
            ...o,
            closedVolumeHours: savedDoc.quantity,
            totalAmount: roundedTotal,
            actSigned: opts?.markActSigned ? true : o.actSigned,
            actNumber:
              savedDoc.kind === 'act_services' ? savedDoc.number : o.actNumber,
            ks2Number: savedDoc.kind === 'ks2' ? savedDoc.number : o.ks2Number,
            ks3Number: savedDoc.kind === 'ks3' ? savedDoc.number : o.ks3Number,
            actSavedToBase:
              savedDoc.kind === 'act_services' ? true : o.actSavedToBase,
            ks2SavedToBase: savedDoc.kind === 'ks2' ? true : o.ks2SavedToBase,
            ks3SavedToBase: savedDoc.kind === 'ks3' ? true : o.ks3SavedToBase,
            invoiceNumber:
              savedDoc.kind === 'invoice' ? savedDoc.number : o.invoiceNumber,
            invoiceDate:
              savedDoc.kind === 'invoice' ? savedDoc.date : o.invoiceDate,
            invoiceSavedToBase:
              savedDoc.kind === 'invoice' ? true : o.invoiceSavedToBase,
            invoiceStatus: opts?.invoiceStatus ?? o.invoiceStatus,
            paidAmount:
              roundedPaidOpt !== undefined ? roundedPaidOpt : o.paidAmount
          };
        })
      );
    } else {
      const nowIso = new Date().toISOString();
      setDeals(prev =>
        prev.map(d => {
          if (d.id !== savedDoc.sourceId) return d;
          const nextTotal = roundedTotal || Math.round(d.estimatedAmount);
          const nextPaid =
            roundedPaidOpt !== undefined
              ? roundedPaidOpt
              : Math.round(d.paidAmount ?? Math.max(0, nextTotal - (d.debtAmount || 0)));
          const nextDebt = Math.max(0, nextTotal - nextPaid);
          const revertedFromCompleted = d.stage === 'completed' && nextDebt > 0;
          return {
            ...d,
            closedVolumeHours: savedDoc.quantity,
            estimatedAmount: nextTotal,
            actSigned: opts?.markActSigned ? true : d.actSigned,
            actNumber:
              savedDoc.kind === 'act_services' ? savedDoc.number : d.actNumber,
            ks2Number: savedDoc.kind === 'ks2' ? savedDoc.number : d.ks2Number,
            ks3Number: savedDoc.kind === 'ks3' ? savedDoc.number : d.ks3Number,
            actSavedToBase:
              savedDoc.kind === 'act_services' ? true : d.actSavedToBase,
            ks2SavedToBase: savedDoc.kind === 'ks2' ? true : d.ks2SavedToBase,
            ks3SavedToBase: savedDoc.kind === 'ks3' ? true : d.ks3SavedToBase,
            invoiceNumber:
              savedDoc.kind === 'invoice' ? savedDoc.number : d.invoiceNumber,
            invoiceDate:
              savedDoc.kind === 'invoice' ? savedDoc.date : d.invoiceDate,
            invoiceSavedToBase:
              savedDoc.kind === 'invoice' ? true : d.invoiceSavedToBase,
            invoiceStatus: opts?.invoiceStatus ?? d.invoiceStatus,
            paidAmount: nextPaid,
            debtAmount: nextDebt,
            stage: revertedFromCompleted ? 'active' : d.stage,
            completedAt: revertedFromCompleted ? undefined : d.completedAt,
            archivedAt: revertedFromCompleted ? undefined : d.archivedAt,
            stageUpdatedAt: revertedFromCompleted ? nowIso : d.stageUpdatedAt
          };
        })
      );
    }
  };

  const handleSaveClosingDoc = (doc: ClosingDocumentRecord) => {
    const roundedTotal = Math.round(doc.totalAmountRub);
    syncClosingDocToSourceAndLegal(doc);
    dispatchStatusNotification(
      {
        branchId: doc.branchId,
        category: doc.kind === 'invoice' ? 'invoice' : 'act_ks2',
        title: `Сохранено в базу: ${CLOSING_DOC_KIND_LABELS[doc.kind]} № ${doc.number}`,
        message: `${doc.clientName} · ${doc.quantity} ${doc.unitLabel} на сумму ${roundedTotal.toLocaleString('ru-RU')} ₽.`,
        entityLabel: `${doc.orderOrDealNumber} · ${doc.number}`
      },
      true
    );
    runBackendSync(
      'Сохранение закрывающего документа',
      fastApiClient.saveClosingDoc({
        ...doc,
        rateRub: Math.round(doc.rateRub),
        totalAmountRub: roundedTotal,
        vatAmountRub: Math.round(doc.vatAmountRub),
        savedToBase: true
      })
    );
  };

  const handleCloseVolumeAndSign = (
    actDoc: ClosingDocumentRecord,
    ks2Doc: ClosingDocumentRecord,
    ks3Doc?: ClosingDocumentRecord
  ) => {
    const roundedTotal = Math.round(actDoc.totalAmountRub);
    syncClosingDocToSourceAndLegal(actDoc, { markActSigned: true });
    syncClosingDocToSourceAndLegal(ks2Doc, { markActSigned: true });
    if (ks3Doc) {
      syncClosingDocToSourceAndLegal(ks3Doc, { markActSigned: true });
    }
    dispatchStatusNotification(
      {
        branchId: actDoc.branchId,
        category: 'act_ks2',
        title: `Закрыт объём работ: Акт № ${actDoc.number}, КС-2 № ${ks2Doc.number}${
          ks3Doc ? ` и КС-3 № ${ks3Doc.number}` : ''
        }`,
        message: `${actDoc.clientName}: объём ${actDoc.quantity} ${actDoc.unitLabel} (${roundedTotal.toLocaleString('ru-RU')} ₽) зафиксирован документально.`,
        entityLabel: `${actDoc.orderOrDealNumber}`
      },
      true
    );
    runBackendSync(
      'Закрытие объёма работ (Акт + КС-2/КС-3)',
      fastApiClient.closeVolumeAndSign({
        sourceType: actDoc.sourceType,
        sourceId: actDoc.sourceId,
        actNumber: actDoc.number,
        ks2Number: ks2Doc.number,
        ks3Number: ks3Doc?.number,
        docDate: actDoc.date,
        periodStart: actDoc.periodStart,
        periodEnd: actDoc.periodEnd,
        quantity: actDoc.quantity,
        unitLabel: actDoc.unitLabel,
        rateRub: Math.round(actDoc.rateRub),
        workDescription: actDoc.workDescription,
        accountingSubject: actDoc.accountingSubject
      })
    );
  };

  const handleIssueInvoice = (
    invoiceDoc: ClosingDocumentRecord,
    invoiceStatus: InvoiceStatus,
    paidAmountRub: number
  ) => {
    const roundedPaid = Math.round(paidAmountRub);
    const roundedTotal = Math.round(invoiceDoc.totalAmountRub);
    syncClosingDocToSourceAndLegal(invoiceDoc, {
      invoiceStatus,
      paidAmountRub: roundedPaid
    });
    dispatchStatusNotification(
      {
        branchId: invoiceDoc.branchId,
        category: 'invoice',
        title: `Выставлен счёт № ${invoiceDoc.number}`,
        message: `${invoiceDoc.clientName} · сумма ${roundedTotal.toLocaleString('ru-RU')} ₽ · статус «${INVOICE_STATUS_META[invoiceStatus].label}».`,
        entityLabel: `${invoiceDoc.orderOrDealNumber} · ${invoiceDoc.number}`
      },
      true
    );
    runBackendSync(
      'Выставление счёта на оплату',
      fastApiClient.issueInvoice({
        sourceType: invoiceDoc.sourceType,
        sourceId: invoiceDoc.sourceId,
        invoiceNumber: invoiceDoc.number,
        invoiceDate: invoiceDoc.date,
        periodStart: invoiceDoc.periodStart,
        periodEnd: invoiceDoc.periodEnd,
        quantity: invoiceDoc.quantity,
        unitLabel: invoiceDoc.unitLabel,
        rateRub: Math.round(invoiceDoc.rateRub),
        workDescription: invoiceDoc.workDescription,
        accountingSubject: invoiceDoc.accountingSubject,
        invoiceStatus,
        paidAmountRub: roundedPaid
      })
    );
  };

  const handleUpdateInvoiceStatus = (
    sourceType: 'order' | 'deal',
    sourceId: string,
    invoiceStatus: InvoiceStatus,
    paidAmountRub: number
  ) => {
    const roundedPaid = Math.round(paidAmountRub);
    let branchId = activeBranch?.id || 'branch-hq';
    let entityLabel = sourceId;
    let clientName = '';
    let totalRub = 0;

    if (sourceType === 'order') {
      const target = orders.find(o => o.id === sourceId);
      if (target) {
        branchId = target.branchId;
        entityLabel = target.invoiceNumber || target.orderNumber;
        clientName = target.clientName;
        totalRub = Math.round(target.totalAmount);
      }
      setOrders(prev =>
        prev.map(o =>
          o.id === sourceId
            ? {
                ...o,
                invoiceStatus,
                paidAmount: roundedPaid
              }
            : o
        )
      );
    } else {
      const target = deals.find(d => d.id === sourceId);
      if (target) {
        branchId = target.branchId;
        entityLabel = target.invoiceNumber || `CRM-${target.id.toUpperCase()}`;
        clientName = target.clientName;
        totalRub = Math.round(target.estimatedAmount);
      }
      const nowIso = new Date().toISOString();
      setDeals(prev => {
        const targetDeal = prev.find(d => d.id === sourceId);
        if (!targetDeal) return prev;
        const nextDebt = Math.max(0, Math.round(targetDeal.estimatedAmount) - roundedPaid);
        const revertedFromCompleted =
          targetDeal.stage === 'completed' && nextDebt > 0;
        const debtChanged =
          (targetDeal.debtAmount > 0) !== (nextDebt > 0) ||
          revertedFromCompleted;
        const updatedDeal: CRMDeal = {
          ...targetDeal,
          invoiceStatus,
          paidAmount: roundedPaid,
          debtAmount: nextDebt,
          stage: revertedFromCompleted ? 'active' : targetDeal.stage,
          completedAt: revertedFromCompleted
            ? undefined
            : targetDeal.completedAt,
          archivedAt: revertedFromCompleted ? undefined : targetDeal.archivedAt,
          stageUpdatedAt: debtChanged ? nowIso : targetDeal.stageUpdatedAt
        };
        return debtChanged
          ? [updatedDeal, ...prev.filter(d => d.id !== sourceId)]
          : prev.map(d => (d.id === sourceId ? updatedDeal : d));
      });
    }

    setClosingDocs(prev =>
      prev.map(doc =>
        doc.sourceType === sourceType &&
        doc.sourceId === sourceId &&
        doc.kind === 'invoice'
          ? { ...doc, invoiceStatus, paidAmountRub: roundedPaid }
          : doc
      )
    );

    dispatchStatusNotification(
      {
        branchId,
        category: 'payment_status',
        title: `Статус счёта: ${INVOICE_STATUS_META[invoiceStatus].label}`,
        message: `${clientName} · оплачено ${roundedPaid.toLocaleString('ru-RU')} из ${totalRub.toLocaleString('ru-RU')} ₽.`,
        entityLabel
      },
      true
    );

    runBackendSync(
      'Обновление статуса оплаты счёта',
      fastApiClient.updateInvoiceStatus(sourceType, sourceId, {
        invoiceStatus,
        paidAmountRub: roundedPaid
      })
    );
  };

  const handleUpdateNotificationSettings = (next: StatusNotificationSettings) => {
    setNotificationSettings(next);
    runBackendSync(
      'Сохранение настроек уведомлений',
      fastApiClient.updateNotificationSettings(next)
    );
  };

  const handleMarkNotificationsRead = () => {
    setStatusNotifications(prev => prev.map(n => ({ ...n, read: true })));
    runBackendSync(
      'Прочтение уведомлений',
      fastApiClient.markNotificationsRead(
        activeBranchId === 'all' ? undefined : activeBranchId
      )
    );
  };

  const handleToggleActSigned = (orderId: string) => {
    const targetOrder = orders.find(o => o.id === orderId);
    const nextSigned = targetOrder ? !targetOrder.actSigned : true;
    setOrders(prev =>
      prev.map(o => (o.id === orderId ? { ...o, actSigned: !o.actSigned } : o))
    );
    if (targetOrder && notificationSettings.onActSignedChange) {
      dispatchStatusNotification(
        {
          branchId: targetOrder.branchId,
          category: 'act_ks2',
          title: nextSigned ? 'Акт КС-2 подписан' : 'Акт КС-2 отозван',
          message: `Заказ ${targetOrder.orderNumber} (${targetOrder.clientName}) на сумму ${Math.round(targetOrder.totalAmount).toLocaleString('ru-RU')} ₽.`,
          entityLabel: targetOrder.orderNumber
        },
        true
      );
    }
    runBackendSync(
      'Подписание акта по заказу',
      fastApiClient.toggleOrderAct(orderId)
    );
  };

  return {
    dispatchStatusNotification,
    syncClosingDocToSourceAndLegal,
    handleSaveClosingDoc,
    handleCloseVolumeAndSign,
    handleIssueInvoice,
    handleUpdateInvoiceStatus,
    handleUpdateNotificationSettings,
    handleMarkNotificationsRead,
    handleToggleActSigned
  };
}
