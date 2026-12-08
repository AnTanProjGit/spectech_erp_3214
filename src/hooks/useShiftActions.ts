import type { Dispatch, SetStateAction } from 'react';
import { AnomalyAlert, Equipment, FleetBranch, ShiftReport } from '../types';
import { fastApiClient } from '../services/apiClient';
import type { RunBackendSyncFn } from './types';

interface UseShiftActionsParams {
  activeBranch: FleetBranch | null | undefined;
  equipmentList: Equipment[];
  setEquipmentList: Dispatch<SetStateAction<Equipment[]>>;
  setShiftReports: Dispatch<SetStateAction<ShiftReport[]>>;
  setAnomalies: Dispatch<SetStateAction<AnomalyAlert[]>>;
  adminConfirmationAllowed: boolean;
  setAdminConfirmationAllowed: Dispatch<SetStateAction<boolean>>;
  hasActiveRequest: boolean;
  runBackendSync: RunBackendSyncFn;
}

export function useShiftActions({
  activeBranch,
  equipmentList,
  setEquipmentList,
  setShiftReports,
  setAnomalies,
  adminConfirmationAllowed,
  setAdminConfirmationAllowed,
  hasActiveRequest,
  runBackendSync
}: UseShiftActionsParams) {
  const handleCreateShift = (newShift: ShiftReport) => {
    const eq = equipmentList.find(e => e.id === newShift.equipmentId);
    const resolvedBranchId =
      newShift.branchId || eq?.branchId || activeBranch?.id || 'branch-hq';
    const tempId = newShift.id;
    const roundedSalary = Math.round(newShift.calculatedSalary);
    const roundedPaymentRub =
      newShift.paymentAmountRub !== undefined
        ? Math.round(newShift.paymentAmountRub)
        : undefined;
    const roundedSubcontractRub =
      newShift.subcontractCostRub !== undefined
        ? Math.round(newShift.subcontractCostRub)
        : undefined;

    const shiftWithBranch: ShiftReport = {
      ...newShift,
      branchId: resolvedBranchId,
      calculatedSalary: roundedSalary,
      paymentAmountRub: roundedPaymentRub,
      subcontractCostRub: roundedSubcontractRub
    };

    setShiftReports(prev => [shiftWithBranch, ...prev]);

    const cardFuelOrExpenseRub =
      roundedPaymentRub !== undefined
        ? roundedPaymentRub
        : Math.round(shiftWithBranch.fuelLitersAdded * 65);

    const transferTargetEq =
      shiftWithBranch.paymentCategory === 'fuel_for_equipment' &&
      shiftWithBranch.paymentTargetEquipmentId
        ? equipmentList.find(
            e =>
              e.id === shiftWithBranch.paymentTargetEquipmentId &&
              e.branchId === resolvedBranchId
          )
        : undefined;

    const isFuelTransferred = Boolean(transferTargetEq);

    setEquipmentList(prev =>
      prev.map(item => {
        let updatedEq = item;

        if (item.id === shiftWithBranch.equipmentId) {
          const addedHours = shiftWithBranch.workHours;
          const addedRevenue = Math.round(addedHours * item.hourlyRate);
          const newTotalHours = item.currentHours + addedHours;
          const nextTO = Math.max(0, item.nextMaintenanceInHours - addedHours);

          const ownFuelAdd =
            !isFuelTransferred &&
            (shiftWithBranch.paymentCategory === undefined ||
              shiftWithBranch.paymentCategory === 'fuel_own_tank')
              ? cardFuelOrExpenseRub
              : 0;
          const ownRepairAdd =
            shiftWithBranch.paymentCategory === 'parts' ? cardFuelOrExpenseRub : 0;
          const ownOtherAdd =
            shiftWithBranch.paymentCategory === 'other' ? cardFuelOrExpenseRub : 0;

          updatedEq = {
            ...item,
            currentHours: newTotalHours,
            monthHours: item.monthHours + addedHours,
            mileageKmMonth:
              (item.mileageKmMonth ?? 0) + (shiftWithBranch.mileageKm ?? 0),
            tripsMonth:
              item.type === 'dump_truck'
                ? (item.tripsMonth ?? 0) + (shiftWithBranch.tripsCount ?? 0)
                : item.tripsMonth,
            fuelCostMonth: Math.round(item.fuelCostMonth + ownFuelAdd),
            repairCostMonth: Math.round(item.repairCostMonth + ownRepairAdd),
            subcontractCostMonth: Math.round(
              (item.subcontractCostMonth ?? 0) + (roundedSubcontractRub ?? 0)
            ),
            overheadsAllocated: Math.round(item.overheadsAllocated + ownOtherAdd),
            driverSalaryMonth: Math.round(item.driverSalaryMonth + roundedSalary),
            revenueMonth: Math.round(item.revenueMonth + addedRevenue),
            nextMaintenanceInHours: nextTO
          };
        }

        if (isFuelTransferred && item.id === shiftWithBranch.paymentTargetEquipmentId) {
          updatedEq = {
            ...updatedEq,
            fuelCostMonth: Math.round(updatedEq.fuelCostMonth + cardFuelOrExpenseRub)
          };
        }

        return updatedEq;
      })
    );

    if (shiftWithBranch.status === 'anomaly') {
      setAnomalies(prev => [
        {
          id: `ano-${Date.now()}`,
          branchId: resolvedBranchId,
          severity: 'critical',
          category: 'shift',
          title: `Отклонение в смене ${shiftWithBranch.shiftNumber}`,
          description:
            shiftWithBranch.anomalyMessage ||
            'Отклонение в сменном рапорте — зафиксировано в логах, водитель уведомлён к отчёту в конце месяца.',
          equipmentId: shiftWithBranch.equipmentId,
          equipmentName: eq ? `[${eq.inventoryNumber}] ${eq.name}` : undefined,
          date: shiftWithBranch.date,
          impactRubles: 15000,
          resolved: false
        },
        ...prev
      ]);
    }

    runBackendSync(
      'Регистрация смены машиниста',
      fastApiClient
        .submitShift({
          branchId: resolvedBranchId,
          equipmentId: shiftWithBranch.equipmentId,
          driverId: shiftWithBranch.driverId,
          operatorName: shiftWithBranch.operatorName,
          driverPhone: shiftWithBranch.driverPhone,
          cardLast4: shiftWithBranch.cardLast4,
          clientName: shiftWithBranch.clientName,
          orderId: shiftWithBranch.orderId,
          dealId: shiftWithBranch.dealId,
          siteName: shiftWithBranch.siteName,
          date: shiftWithBranch.date,
          shiftStartTime: shiftWithBranch.shiftStartTime,
          workStartTime: shiftWithBranch.workStartTime,
          workEndTime: shiftWithBranch.workEndTime,
          relocationHours: shiftWithBranch.relocationHours ?? 0,
          startHours: shiftWithBranch.startHours,
          endHours: shiftWithBranch.endHours,
          workHours: shiftWithBranch.workHours,
          downtimeHours: shiftWithBranch.downtimeHours ?? 0,
          downtimeReason: shiftWithBranch.downtimeReason,
          mileageKm: shiftWithBranch.mileageKm,
          tripsCount: shiftWithBranch.tripsCount,
          fuelLitersAdded: shiftWithBranch.fuelLitersAdded,
          paymentCategory: shiftWithBranch.paymentCategory || 'fuel_own_tank',
          paymentTargetEquipmentId: shiftWithBranch.paymentTargetEquipmentId,
          paymentAmountRub: roundedPaymentRub,
          subcontractCostRub: roundedSubcontractRub ?? 0,
          paymentComment: shiftWithBranch.paymentComment,
          chatNote: shiftWithBranch.chatNote,
          waybillGenerated: Boolean(shiftWithBranch.waybillGenerated),
          waybillNumber: shiftWithBranch.waybillNumber,
          photoVerified: Boolean(shiftWithBranch.photoVerified)
        })
        .then(created => {
          setShiftReports(prev => prev.map(s => (s.id === tempId ? created : s)));
        })
    );
  };

  const handleModerateShift = (shiftId: string, patch: Partial<ShiftReport>) => {
    const normalizedPatch: Partial<ShiftReport> =
      patch.calculatedSalary !== undefined
        ? { ...patch, calculatedSalary: Math.round(patch.calculatedSalary) }
        : patch;

    setShiftReports(prev =>
      prev.map(s => (s.id === shiftId ? { ...s, ...normalizedPatch } : s))
    );
    runBackendSync(
      'Модерация смены',
      fastApiClient.moderateShift(shiftId, {
        operatorName: normalizedPatch.operatorName,
        workHours: normalizedPatch.workHours,
        downtimeHours: normalizedPatch.downtimeHours,
        fuelLitersAdded: normalizedPatch.fuelLitersAdded,
        calculatedSalary: normalizedPatch.calculatedSalary,
        status: normalizedPatch.status,
        anomalyMessage: normalizedPatch.anomalyMessage,
        chatNote: normalizedPatch.chatNote
      })
    );
  };

  const handleApproveShift = (shiftId: string) => {
    if (!adminConfirmationAllowed || !hasActiveRequest) return;
    setShiftReports(prev =>
      prev.map(s => (s.id === shiftId ? { ...s, status: 'approved' as const } : s))
    );
    runBackendSync('Утверждение смены', fastApiClient.approveShift(shiftId));
  };

  const handleToggleAdminPermission = () => {
    const nextAllowed = !adminConfirmationAllowed;
    setAdminConfirmationAllowed(nextAllowed);
    runBackendSync(
      'Переключение прав подтверждения',
      fastApiClient.patchConfirmationGate(nextAllowed)
    );
  };

  return {
    handleCreateShift,
    handleModerateShift,
    handleApproveShift,
    handleToggleAdminPermission
  };
}
