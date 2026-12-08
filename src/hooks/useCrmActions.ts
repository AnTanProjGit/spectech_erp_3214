import { useEffect } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import {
  ChatMessage,
  ClosingDocumentRecord,
  CRMDeal,
  CRMStage,
  Equipment,
  FleetBranch,
  OneCIntegrationConfig
} from '../types';
import {
  generateClosingDocPlainText,
  getActServicesPrefix,
  getKs2Prefix
} from '../utils/closingDocuments';
import { AuthSession, fastApiClient } from '../services/apiClient';
import {
  archiveExpiredCompletedDeals,
  formatNowTimestamp,
  RunBackendSyncFn
} from './types';

interface UseCrmActionsParams {
  authSession: AuthSession | null;
  branches: FleetBranch[];
  equipmentList: Equipment[];
  deals: CRMDeal[];
  setDeals: Dispatch<SetStateAction<CRMDeal[]>>;
  oneCConfig: OneCIntegrationConfig;
  handleSendChatMessage: (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => void;
  handleCloseVolumeAndSign: (
    actDoc: ClosingDocumentRecord,
    ks2Doc: ClosingDocumentRecord,
    ks3Doc?: ClosingDocumentRecord
  ) => void;
  runBackendSync: RunBackendSyncFn;
}

export function useCrmActions({
  authSession,
  branches,
  equipmentList,
  deals,
  setDeals,
  oneCConfig,
  handleSendChatMessage,
  handleCloseVolumeAndSign,
  runBackendSync
}: UseCrmActionsParams) {
  useEffect(() => {
    if (!authSession) return;
    const checkCompletedRetention = () => {
      setDeals(prev => {
        const { next, changed } = archiveExpiredCompletedDeals(prev);
        if (!changed) return prev;
        runBackendSync('Архивация сделок CRM', fastApiClient.archiveExpiredDeals());
        return next;
      });
    };
    const timer = window.setInterval(checkCompletedRetention, 60 * 1000);
    return () => window.clearInterval(timer);
  }, [authSession, runBackendSync, setDeals]);

  const handleCreateDeal = (newDeal: CRMDeal) => {
    const nowIso = new Date().toISOString();
    const tempId = newDeal.id;
    const stampedDeal: CRMDeal = {
      ...newDeal,
      hourlyRateAgreed: Math.round(newDeal.hourlyRateAgreed),
      estimatedAmount: Math.round(newDeal.estimatedAmount),
      stageUpdatedAt: newDeal.stageUpdatedAt || nowIso
    };
    setDeals(prev => [stampedDeal, ...prev]);

    runBackendSync(
      'Создание заявки CRM',
      fastApiClient
        .createDeal({
          branchId: stampedDeal.branchId,
          clientName: stampedDeal.clientName,
          contactPerson: stampedDeal.contactPerson,
          phone: stampedDeal.phone,
          clientType: stampedDeal.clientType || 'legal_entity',
          hasContract: stampedDeal.hasContract ?? true,
          accountingSubject: stampedDeal.accountingSubject || 'ooo_specialtech',
          equipmentType: stampedDeal.equipmentType,
          equipmentAssignedId: stampedDeal.equipmentAssignedId,
          assignedDriverId: stampedDeal.assignedDriverId,
          assignedDriverName: stampedDeal.assignedDriverName,
          assignedDriverPhone: stampedDeal.assignedDriverPhone,
          driverAssignmentMode: stampedDeal.driverAssignmentMode || 'default_single',
          hoursRequested: stampedDeal.hoursRequested,
          shiftsRequested: stampedDeal.shiftsRequested,
          hourlyRateAgreed: stampedDeal.hourlyRateAgreed,
          siteAddress: stampedDeal.siteAddress,
          manager: stampedDeal.manager,
          attachments: stampedDeal.attachments || []
        })
        .then(created => {
          setDeals(prev => prev.map(d => (d.id === tempId ? created : d)));
        })
    );
  };

  const handleUpdateDeal = (updatedDeal: CRMDeal) => {
    const normalized: CRMDeal = {
      ...updatedDeal,
      hourlyRateAgreed: Math.round(updatedDeal.hourlyRateAgreed),
      estimatedAmount: Math.round(updatedDeal.estimatedAmount),
      debtAmount: Math.round(updatedDeal.debtAmount),
      paidAmount:
        updatedDeal.paidAmount !== undefined
          ? Math.round(updatedDeal.paidAmount)
          : undefined
    };
    setDeals(prev => prev.map(d => (d.id === normalized.id ? normalized : d)));
    runBackendSync(
      'Обновление заявки CRM',
      fastApiClient.updateDeal(normalized.id, {
        clientName: normalized.clientName,
        contactPerson: normalized.contactPerson,
        phone: normalized.phone,
        clientType: normalized.clientType,
        hasContract: normalized.hasContract,
        accountingSubject: normalized.accountingSubject,
        equipmentType: normalized.equipmentType,
        equipmentAssignedId: normalized.equipmentAssignedId,
        assignedDriverId: normalized.assignedDriverId,
        assignedDriverName: normalized.assignedDriverName,
        assignedDriverPhone: normalized.assignedDriverPhone,
        driverAssignmentMode: normalized.driverAssignmentMode,
        hoursRequested: normalized.hoursRequested,
        shiftsRequested: normalized.shiftsRequested,
        hourlyRateAgreed: normalized.hourlyRateAgreed,
        estimatedAmount: normalized.estimatedAmount,
        debtAmount: normalized.debtAmount,
        paidAmount: normalized.paidAmount,
        siteAddress: normalized.siteAddress,
        manager: normalized.manager,
        attachments: normalized.attachments
      })
    );
  };

  const handleMoveDealStage = (dealId: string, nextStage: CRMStage) => {
    const nowIso = new Date().toISOString();
    const target = deals.find(d => d.id === dealId);
    if (!target) return;

    if (nextStage === 'completed') {
      const hasDocVolume = Boolean(
        target.actSigned ||
          target.actSavedToBase ||
          target.ks2SavedToBase ||
          target.ks3SavedToBase
      );
      if (!hasDocVolume || target.debtAmount > 0) {
        return;
      }
    }

    const updatedTarget: CRMDeal = {
      ...target,
      stage: nextStage,
      stageUpdatedAt: nowIso,
      completedAt: nextStage === 'completed' ? nowIso : undefined,
      archivedAt: undefined
    };

    setDeals(prev => [updatedTarget, ...prev.filter(d => d.id !== dealId)]);
    runBackendSync(
      'Перевод этапа сделки CRM',
      fastApiClient.moveDealStage(dealId, nextStage)
    );
  };

  const handleCloseDealShift = (
    dealId: string,
    payload: { date: string; shiftSlot: 1 | 2; hours: number }
  ) => {
    const clampedHours = Math.min(12, Math.max(1, Number(payload.hours) || 1));
    const targetDeal = deals.find(d => d.id === dealId);
    if (!targetDeal) return;

    const existingLogs = targetDeal.shiftLogs || [];
    const dayLogs = existingLogs.filter(s => s.date === payload.date);
    if (
      dayLogs.length >= 2 ||
      dayLogs.some(s => s.shiftSlot === payload.shiftSlot)
    ) {
      return;
    }

    const newLog = {
      id: `dsh-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      date: payload.date,
      shiftSlot: payload.shiftSlot,
      hours: clampedHours,
      closedAt: formatNowTimestamp()
    };
    const nextLogs = [...existingLogs, newLog];
    const nextShiftTotal = nextLogs.reduce((acc, s) => acc + s.hours, 0);

    setDeals(prev =>
      prev.map(d =>
        d.id === dealId
          ? {
              ...d,
              shiftLogs: nextLogs,
              closedShiftHoursTotal: nextShiftTotal
            }
          : d
      )
    );

    runBackendSync(
      'Закрытие смены по заявке CRM',
      fastApiClient.closeDealShift(dealId, {
        date: payload.date,
        shiftSlot: payload.shiftSlot,
        hours: clampedHours
      })
    );

    handleSendChatMessage({
      branchId: targetDeal.branchId,
      dealId: targetDeal.id,
      senderName:
        branches.find(b => b.id === targetDeal.branchId)?.fleetManagerName ||
        'Fleet Manager',
      senderRole: 'fleet_manager',
      text: `Закрыта ${payload.shiftSlot}-я смена за ${payload.date}: ${clampedHours} м/ч (${targetDeal.clientName}, ${targetDeal.siteAddress}). Итого по сменам: ${nextShiftTotal} м/ч.`
    });
  };

  const handleCloseDealVolume = (dealId: string, volumeHours: number) => {
    const targetDeal = deals.find(d => d.id === dealId);
    if (!targetDeal) return;

    const qty = Math.max(0, Number(volumeHours) || 0);
    const branch = branches.find(b => b.id === targetDeal.branchId) || branches[0];
    const branchCode = branch?.code || 'MSK';
    const actPrefix = getActServicesPrefix(branch);
    const ks2Prefix = getKs2Prefix(branch);
    const tail = targetDeal.id.replace(/\D/g, '') || '201';
    const today = new Date().toISOString().split('T')[0];
    const nowStamp = formatNowTimestamp();
    const subject =
      targetDeal.accountingSubject ||
      (targetDeal.clientType === 'individual' || targetDeal.hasContract === false
        ? 'ip_specialtechnica'
        : 'ooo_specialtech');
    const rateRub = Math.round(targetDeal.hourlyRateAgreed);
    const totalRub = Math.round(qty * rateRub);
    const vatRub =
      subject === 'ooo_specialtech' ? Math.round((totalRub * 20) / 120) : 0;
    const eq = targetDeal.equipmentAssignedId
      ? equipmentList.find(e => e.id === targetDeal.equipmentAssignedId)
      : equipmentList.find(
          e =>
            e.branchId === targetDeal.branchId &&
            e.type === targetDeal.equipmentType
        );
    const eqTitle = eq
      ? `[${eq.inventoryNumber}] ${eq.name} (${eq.plateNumber})`
      : `Спецтехника (${targetDeal.equipmentType})`;
    const operatorName =
      targetDeal.assignedDriverName || eq?.assignedOperator || 'Дежурный экипаж';

    const makeClosing = (
      kind: 'act_services' | 'ks2' | 'ks3',
      number: string
    ): ClosingDocumentRecord => {
      const rec: ClosingDocumentRecord = {
        id: `cdoc-deal-${targetDeal.id}-${kind}`,
        kind,
        number,
        date: today,
        periodStart: targetDeal.dateCreated || today,
        periodEnd: today,
        branchId: targetDeal.branchId,
        sourceType: 'deal',
        sourceId: targetDeal.id,
        orderOrDealNumber: `CRM-${targetDeal.id.toUpperCase()}`,
        clientName: targetDeal.clientName,
        siteAddress: targetDeal.siteAddress,
        equipmentName: eqTitle,
        operatorName,
        workDescription: `Аренда и выполнение работ спецтехникой (${eqTitle})`,
        unitLabel: 'маш.-час',
        quantity: qty,
        rateRub,
        totalAmountRub: totalRub,
        vatAmountRub: vatRub,
        accountingSubject: subject,
        savedToBase: true,
        savedAt: nowStamp,
        contentText: ''
      };
      rec.contentText = generateClosingDocPlainText(rec, branch, oneCConfig);
      return rec;
    };

    const actDoc = makeClosing(
      'act_services',
      targetDeal.actNumber || `${actPrefix}CRM-${tail}`
    );
    const ks2Doc = makeClosing(
      'ks2',
      targetDeal.ks2Number || `${ks2Prefix}CRM-${tail}`
    );
    const ks3Doc = makeClosing(
      'ks3',
      targetDeal.ks3Number || `КС3-${branchCode}-CRM-${tail}`
    );

    handleCloseVolumeAndSign(actDoc, ks2Doc, ks3Doc);
  };

  return {
    handleCreateDeal,
    handleUpdateDeal,
    handleMoveDealStage,
    handleCloseDealShift,
    handleCloseDealVolume
  };
}
