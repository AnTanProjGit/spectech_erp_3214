import type { CRMDeal } from '../types';

export interface SyncNotice {
  kind: 'error' | 'info';
  text: string;
  rehydrating?: boolean;
}

export type RunBackendSyncFn = (
  label: string,
  task: Promise<unknown>,
  options?: {
    rollbackOnError?: boolean;
    onErrorRollback?: () => void;
  }
) => Promise<unknown | undefined>;

export const CRM_COMPLETED_RETENTION_MS = 2 * 24 * 60 * 60 * 1000;

export function formatNowTimestamp(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(
    now.getHours()
  )}:${pad(now.getMinutes())}`;
}

export function replaceLeadingPrefix(
  value: string,
  oldPrefix: string,
  newPrefix: string
): string {
  if (!value || !oldPrefix || !newPrefix || oldPrefix === newPrefix) return value;
  if (value.startsWith(oldPrefix)) {
    return `${newPrefix}${value.slice(oldPrefix.length)}`;
  }
  return value;
}

export function archiveExpiredCompletedDeals(
  list: CRMDeal[],
  nowMs = Date.now()
): { next: CRMDeal[]; changed: boolean } {
  let changed = false;
  const nowIso = new Date(nowMs).toISOString();
  const next = list.map(deal => {
    if (deal.stage === 'completed' && deal.debtAmount <= 0 && !deal.archivedAt) {
      const completedAt = deal.completedAt || deal.stageUpdatedAt || nowIso;
      const completedMs = Date.parse(completedAt);
      if (Number.isFinite(completedMs) && nowMs - completedMs >= CRM_COMPLETED_RETENTION_MS) {
        changed = true;
        return {
          ...deal,
          completedAt,
          archivedAt: nowIso
        };
      }
      if (!deal.completedAt) {
        changed = true;
        return {
          ...deal,
          completedAt
        };
      }
    }
    return deal;
  });
  return { next, changed };
}
