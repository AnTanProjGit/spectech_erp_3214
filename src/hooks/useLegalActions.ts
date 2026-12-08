import type { Dispatch, SetStateAction } from 'react';
import type { NavTab } from '../components/Sidebar';
import type { LawyerTab } from '../components/views/ContractsView';
import {
  AccountingSubjectId,
  CRMDeal,
  FleetBranch,
  KnowledgeDoc,
  LegalDocument,
  LegalHistoryEntry,
  LegalRole,
  OneCIntegrationConfig,
  RentalOrder
} from '../types';
import { anonymizeLegalText } from '../utils/legalDocExport';
import { CLIENT_ORG_DIRECTORY } from '../utils/clientDirectory';
import { fastApiClient } from '../services/apiClient';
import { formatNowTimestamp, RunBackendSyncFn } from './types';

interface UseLegalActionsParams {
  branches: FleetBranch[];
  orders: RentalOrder[];
  deals: CRMDeal[];
  oneCConfig: OneCIntegrationConfig;
  legalDocuments: LegalDocument[];
  setLegalDocuments: Dispatch<SetStateAction<LegalDocument[]>>;
  setLegalHistory: Dispatch<SetStateAction<LegalHistoryEntry[]>>;
  setDocs: Dispatch<SetStateAction<KnowledgeDoc[]>>;
  setContractsTabRequest: Dispatch<
    SetStateAction<{ tab: LawyerTab; docCode?: string; nonce: number } | null>
  >;
  setCurrentTab: Dispatch<SetStateAction<NavTab>>;
  runBackendSync: RunBackendSyncFn;
}

export function useLegalActions({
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
}: UseLegalActionsParams) {
  const appendLegalHistory = (
    entry: Omit<LegalHistoryEntry, 'id' | 'timestamp'>
  ) => {
    const newEntry: LegalHistoryEntry = {
      ...entry,
      id: `lh-${Date.now()}-${Math.floor(Math.random() * 100)}`,
      timestamp: formatNowTimestamp()
    };
    setLegalHistory(prev => [newEntry, ...prev]);
  };

  const handleCreateLegalDocument = (
    doc: LegalDocument,
    actorRole: LegalRole,
    actorName: string
  ) => {
    const tempId = doc.id;
    const normalized: LegalDocument = {
      ...doc,
      amountRub: Math.round(doc.amountRub),
      disputeAmountRub:
        doc.disputeAmountRub !== undefined
          ? Math.round(doc.disputeAmountRub)
          : undefined
    };
    setLegalDocuments(prev => [normalized, ...prev]);
    appendLegalHistory({
      documentId: normalized.id,
      documentNumber: normalized.number,
      documentTitle: normalized.title,
      action:
        normalized.kind === 'dispute' || normalized.kind === 'claim'
          ? 'dispute_opened'
          : 'created',
      actorRole,
      actorName,
      details: `Создан документ вида «${normalized.kind}» для контрагента ${normalized.counterparty}.`
    });
    runBackendSync(
      'Создание юридического документа',
      fastApiClient
        .createLegalDocument({
          branchId: normalized.branchId,
          number: normalized.number,
          title: normalized.title,
          kind: normalized.kind,
          counterparty: normalized.counterparty,
          accountingSubject: normalized.accountingSubject,
          status: normalized.status,
          amountRub: normalized.amountRub,
          disputeAmountRub: normalized.disputeAmountRub,
          disputeReason: normalized.disputeReason,
          linkedOrderNumber: normalized.linkedOrderNumber,
          inKnowledgeBase: normalized.inKnowledgeBase,
          content: normalized.content
        })
        .then(created => {
          setLegalDocuments(prev =>
            prev.map(d => (d.id === tempId ? created : d))
          );
        })
    );
  };

  const handleUpdateLegalDocument = (
    updatedDoc: LegalDocument,
    actorRole: LegalRole,
    actorName: string,
    actionDetails?: string
  ) => {
    const normalized: LegalDocument = {
      ...updatedDoc,
      amountRub: Math.round(updatedDoc.amountRub),
      disputeAmountRub:
        updatedDoc.disputeAmountRub !== undefined
          ? Math.round(updatedDoc.disputeAmountRub)
          : undefined
    };
    setLegalDocuments(prev =>
      prev.map(d => (d.id === normalized.id ? normalized : d))
    );
    appendLegalHistory({
      documentId: normalized.id,
      documentNumber: normalized.number,
      documentTitle: normalized.title,
      action: actionDetails?.includes('Статус') ? 'status_changed' : 'updated',
      actorRole,
      actorName,
      details: actionDetails || 'Обновлён документ в реестре.'
    });
    runBackendSync(
      'Обновление юридического документа',
      fastApiClient.updateLegalDocument(normalized.id, {
        title: normalized.title,
        status: normalized.status,
        amountRub: normalized.amountRub,
        disputeAmountRub: normalized.disputeAmountRub,
        disputeReason: normalized.disputeReason,
        content: normalized.content,
        actionDetails
      })
    );
  };

  const handleImportLegalDocuments = (
    imported: LegalDocument[],
    actorRole: LegalRole,
    actorName: string
  ) => {
    setLegalDocuments(prev => [...imported, ...prev]);
    imported.forEach(doc => {
      appendLegalHistory({
        documentId: doc.id,
        documentNumber: doc.number,
        documentTitle: doc.title,
        action: 'imported',
        actorRole,
        actorName,
        details: `Импортирован в реестр (${doc.counterparty}).`
      });
    });
    runBackendSync(
      'Импорт юридических документов',
      fastApiClient.importLegalDocuments(
        imported.map(doc => ({
          branchId: doc.branchId,
          number: doc.number,
          title: doc.title,
          kind: doc.kind,
          counterparty: doc.counterparty,
          accountingSubject: doc.accountingSubject,
          status: doc.status,
          amountRub:
            doc.amountRub !== undefined ? Math.round(doc.amountRub) : undefined,
          disputeAmountRub:
            doc.disputeAmountRub !== undefined
              ? Math.round(doc.disputeAmountRub)
              : undefined,
          disputeReason: doc.disputeReason,
          linkedOrderNumber: doc.linkedOrderNumber,
          inKnowledgeBase: doc.inKnowledgeBase,
          content: doc.content
        }))
      )
    );
  };

  const handleSaveLegalDocToBase = (
    doc: LegalDocument,
    actorRole: LegalRole,
    actorName: string,
    options?: {
      mode: 'anonymized' | 'full';
      targetCategory: KnowledgeDoc['category'];
    }
  ) => {
    const defaultCategory: KnowledgeDoc['category'] =
      doc.kind === 'template'
        ? 'templates'
        : doc.kind === 'dispute' || doc.kind === 'claim' || doc.status === 'dispute'
        ? 'disputes'
        : 'contracts';
    const category = options?.targetCategory || defaultCategory;
    const mode = options?.mode || (doc.kind === 'template' ? 'full' : 'anonymized');
    const shouldAnonymize = mode === 'anonymized';

    const publishedText = shouldAnonymize
      ? anonymizeLegalText(doc.content, doc.counterparty)
      : doc.content;
    const publishedTitle =
      shouldAnonymize && doc.kind !== 'template'
        ? `Обезличенный образец: ${anonymizeLegalText(doc.title, doc.counterparty)}`
        : doc.title;
    const publishedCode =
      shouldAnonymize && doc.kind !== 'template'
        ? `ОБРАЗЕЦ-${doc.number}`
        : doc.number;

    const kbEntry: KnowledgeDoc = {
      id: `kb-${doc.id}`,
      title: publishedTitle,
      category,
      code: publishedCode,
      dateUpdated: doc.updatedAt,
      excerpt: shouldAnonymize
        ? `Обезличенный документ из изолированной базы юриста (${doc.authorName})`
        : `${doc.counterparty} · ${
            doc.disputeReason
              ? doc.disputeReason
              : `Документ юриста (${doc.authorName})`
          }`,
      tags: [
        category === 'disputes'
          ? 'споры'
          : category === 'templates'
          ? 'шаблон'
          : category === 'regulations'
          ? 'регламент'
          : 'договор',
        shouldAnonymize ? 'обезличено' : 'полный-текст',
        doc.accountingSubject === 'ip_specialtechnica' ? 'ИП' : 'ООО'
      ],
      fullText: publishedText
    };

    setDocs(prev => {
      const exists = prev.some(
        item => item.id === kbEntry.id || item.code === kbEntry.code
      );
      return exists
        ? prev.map(item =>
            item.id === kbEntry.id || item.code === kbEntry.code ? kbEntry : item
          )
        : [kbEntry, ...prev];
    });

    setLegalDocuments(prev =>
      prev.map(d => (d.id === doc.id ? { ...d, inKnowledgeBase: true } : d))
    );

    const catLabelMap: Record<KnowledgeDoc['category'], string> = {
      templates: 'Шаблоны',
      contracts: 'Договора',
      disputes: 'Споры',
      regulations: 'Регламенты аренды',
      fuel_norms: 'Нормы ГСМ',
      maintenance: 'Техобслуживание',
      payroll: 'Оплата труда'
    };

    appendLegalHistory({
      documentId: doc.id,
      documentNumber: doc.number,
      documentTitle: doc.title,
      action: 'saved_to_base',
      actorRole,
      actorName,
      details: `Осознанная передача в «Базу знаний» (раздел «${catLabelMap[category]}», режим: ${
        shouldAnonymize ? 'обезличенный образец' : 'полный текст'
      }).`
    });

    runBackendSync(
      'Публикация в Базу знаний',
      fastApiClient
        .publishLegalToKb(doc.id, {
          mode,
          targetCategory: category
        })
        .then(savedKb => {
          setDocs(prev =>
            prev.map(item => (item.id === kbEntry.id ? savedKb : item))
          );
        })
    );
  };

  const handleLogLegalExport = (
    details: string,
    doc: LegalDocument | null,
    actorRole: LegalRole,
    actorName: string
  ) => {
    appendLegalHistory({
      documentId: doc?.id || 'base-export',
      documentNumber: doc?.number || 'БАЗА-ЭКСПОРТ',
      documentTitle: doc?.title || 'Полная база документов',
      action: 'exported',
      actorRole,
      actorName,
      details
    });
    runBackendSync(
      'Логирование экспорта документа',
      fastApiClient.logLegalExport(doc?.id || null, details)
    );
  };

  const handleOpenCustomerContract = (payload: {
    docId?: string;
    docNumber?: string;
    clientName: string;
    branchId: string;
    orderNumber?: string;
    subjectId: AccountingSubjectId;
    hasContract: boolean;
  }) => {
    const existingDoc =
      (payload.docId && legalDocuments.find(d => d.id === payload.docId)) ||
      legalDocuments.find(
        d =>
          d.branchId === payload.branchId &&
          d.counterparty === payload.clientName &&
          (d.kind === 'contract' || d.kind === 'addendum')
      ) ||
      (payload.orderNumber
        ? legalDocuments.find(
            d =>
              d.branchId === payload.branchId &&
              d.linkedOrderNumber === payload.orderNumber
          )
        : undefined);

    if (existingDoc) {
      setContractsTabRequest({
        tab:
          existingDoc.kind === 'dispute' || existingDoc.kind === 'claim'
            ? 'disputes'
            : 'registry',
        docCode: existingDoc.number,
        nonce: Date.now()
      });
      setCurrentTab('contracts');
      return;
    }

    const branch = branches.find(b => b.id === payload.branchId) || branches[0];
    const branchCode = branch?.code || 'MSK';
    const orgMeta = CLIENT_ORG_DIRECTORY[payload.clientName];
    const clientOrders = orders.filter(
      o => o.branchId === payload.branchId && o.clientName === payload.clientName
    );
    const clientDeals = deals.filter(
      d => d.branchId === payload.branchId && d.clientName === payload.clientName
    );
    const latestOrder = clientOrders[clientOrders.length - 1];
    const latestDeal = clientDeals[clientDeals.length - 1];
    const amountRub = Math.round(
      clientOrders.reduce((acc, o) => acc + o.totalAmount, 0) ||
        clientDeals.reduce((acc, d) => acc + d.estimatedAmount, 0)
    );
    const today = new Date().toISOString().split('T')[0];
    const seq = String(legalDocuments.length + 10).padStart(3, '0');
    const rawOrderPrefix =
      branch?.documentFlow.orderPrefix?.trim() || `ДОГ-${branchCode}-`;
    const normalizedOrderPrefix =
      rawOrderPrefix.endsWith('-') || rawOrderPrefix.endsWith('/')
        ? rawOrderPrefix
        : `${rawOrderPrefix}-`;
    const docNumber = payload.hasContract
      ? `${normalizedOrderPrefix}2026/${seq}`
      : `ОФР-${branchCode}-2026/${seq}`;
    const subjectEntity = oneCConfig.subjects[payload.subjectId];
    const siteAddr =
      latestOrder?.siteAddress ||
      latestDeal?.siteAddress ||
      branch?.city ||
      'По заявкам';

    const newContractDoc: LegalDocument = {
      id: `leg-auto-${Date.now()}`,
      number: docNumber,
      title: payload.hasContract
        ? `Договор аренды спецтехники с экипажем № ${docNumber} (${payload.clientName})`
        : `Договор-заявка (оферта) № ${docNumber} (${payload.clientName})`,
      kind: 'contract',
      branchId: payload.branchId,
      counterparty: payload.clientName,
      accountingSubject: payload.subjectId,
      status: latestOrder?.status === 'active' ? 'active' : 'review',
      createdAt: today,
      updatedAt: today,
      authorName: branch?.fleetManagerName || 'Fleet Manager',
      amountRub,
      linkedOrderNumber: latestOrder?.orderNumber || payload.orderNumber,
      inKnowledgeBase: false,
      content: `${
        payload.hasContract
          ? `ДОГОВОР АРЕНДЫ СТРОИТЕЛЬНОЙ СПЕЦТЕХНИКИ С ЭКИПАЖЕМ № ${docNumber}`
          : `ДОГОВОР-ЗАЯВКА НА ОКАЗАНИЕ УСЛУГ СПЕЦТЕХНИКОЙ № ${docNumber}`
      }\n\n${branch?.city || 'г. Москва'} · Дата: ${today}\n\nИсполнитель (Арендодатель): ${
        subjectEntity.entityName
      } (${subjectEntity.taxSystem}, ИНН ${subjectEntity.inn})\nПодразделение 1С: ${
        branch?.documentFlow.oneCDepartmentCode || 'ПОДР-01'
      } (${branch?.name || ''})\n\nЗаказчик (Арендатор): ${
        orgMeta?.fullName || payload.clientName
      }\nИНН ${orgMeta?.inn || '—'}${
        orgMeta?.kpp && orgMeta.kpp !== '—' ? ` / КПП ${orgMeta.kpp}` : ''
      }${
        orgMeta?.ogrn && orgMeta.ogrn !== '—' ? ` / ОГРН ${orgMeta.ogrn}` : ''
      }\nЮр. адрес: ${orgMeta?.legalAddress || siteAddr}\nРуководитель / контакт: ${
        latestDeal?.contactPerson || orgMeta?.director || '—'
      } (${latestDeal?.phone || orgMeta?.phoneFallback || '—'})\nБанковские реквизиты: ${
        orgMeta?.bankName || 'По карточке 1С'
      }, р/с ${orgMeta?.checkingAccount || '—'}\n\n1. ПРЕДМЕТ И ОБЪЕКТ РАБОТ\n1.1. Адрес строительного объекта: ${siteAddr}.\n1.2. Связанный заказ-наряд: ${
        latestOrder?.orderNumber || 'по заявке CRM'
      }.\n1.3. Оценочная сумма / оборот по договору: ${amountRub.toLocaleString('ru-RU')} ₽.`
    };

    handleCreateLegalDocument(
      newContractDoc,
      'admin',
      branch?.fleetManagerName || 'Fleet Manager'
    );
    setContractsTabRequest({
      tab: 'registry',
      docCode: newContractDoc.number,
      nonce: Date.now()
    });
    setCurrentTab('contracts');
  };

  return {
    appendLegalHistory,
    handleCreateLegalDocument,
    handleUpdateLegalDocument,
    handleImportLegalDocuments,
    handleSaveLegalDocToBase,
    handleLogLegalExport,
    handleOpenCustomerContract
  };
}
