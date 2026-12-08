import React, { useState, useEffect, useMemo } from 'react';
import {
  X,
  FileSpreadsheet,
  Download,
  UploadCloud,
  CheckCircle2,
  AlertCircle,
  FileCheck,
  Table,
  MapPin,
  Loader2,
  ShieldAlert,
} from 'lucide-react';
import { SystemRoleId } from '../types';
import { fastApiClient } from '../services/apiClient';
import {
  exportToExcel,
  downloadSampleExcelTemplate,
  ERPFullData,
} from '../utils/excelUtils';

interface PreviewEquipmentRow {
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
}

interface ParsedPreviewState {
  fileName: string;
  sheetNames: string[];
  summary: {
    equipmentCount: number;
    shiftsCount: number;
    ordersCount: number;
    firstSheetRows: number;
  };
  previewEquipment: PreviewEquipmentRow[];
}

export interface ExcelImportResult {
  branchId: string;
  importedUnits: number;
  importedShifts: number;
  importedOrders: number;
  mode: 'merge' | 'replace';
}

interface ExcelExchangeModalProps {
  isOpen: boolean;
  onClose: () => void;
  data: ERPFullData;
  currentUserRole?: SystemRoleId;
  onImportSuccess: (result: ExcelImportResult) => Promise<void> | void;
}

export const ExcelExchangeModal: React.FC<ExcelExchangeModalProps> = ({
  isOpen,
  onClose,
  data,
  currentUserRole,
  onImportSuccess,
}) => {
  const [activeTab, setActiveTab] = useState<'export' | 'import'>('export');
  const [exportScope, setExportScope] = useState<'all' | 'fleet' | 'shifts' | 'orders'>('all');
  const [selectedBranchId, setSelectedBranchId] = useState<string>(
    data.activeBranch?.id || data.branches?.[0]?.id || 'branch-hq',
  );

  const [isExporting, setIsExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exportSuccessMsg, setExportSuccessMsg] = useState<string | null>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ParsedPreviewState | null>(null);
  const [isParsing, setIsParsing] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [importMode, setImportMode] = useState<'merge' | 'replace'>('merge');
  const [dragActive, setDragActive] = useState(false);
  const [importedSuccessMsg, setImportedSuccessMsg] = useState<string | null>(null);

  const isAdmin = currentUserRole === 'admin';
  const canImport =
    !currentUserRole ||
    currentUserRole === 'admin' ||
    currentUserRole === 'fleet_manager' ||
    currentUserRole === 'accountant';

  useEffect(() => {
    if (!isOpen) return;
    setSelectedBranchId(data.activeBranch?.id || data.branches?.[0]?.id || 'branch-hq');
    setSelectedFile(null);
    setPreview(null);
    setImportError(null);
    setImportedSuccessMsg(null);
    setExportError(null);
    setExportSuccessMsg(null);
    setImportMode('merge');
  }, [isOpen, data.activeBranch, data.branches]);

  const targetBranch = useMemo(
    () =>
      data.activeBranch ||
      data.branches?.find(b => b.id === selectedBranchId) ||
      data.branches?.[0] ||
      null,
    [data.activeBranch, data.branches, selectedBranchId],
  );

  const targetBranchId = targetBranch?.id || selectedBranchId;

  const branchScopedData: ERPFullData = useMemo(
    () => ({
      equipmentList: data.equipmentList.filter(e => e.branchId === targetBranchId),
      shiftReports: data.shiftReports.filter(s => s.branchId === targetBranchId),
      deals: data.deals.filter(d => d.branchId === targetBranchId),
      orders: data.orders.filter(o => o.branchId === targetBranchId),
      branches: data.branches,
      activeBranch: targetBranch,
    }),
    [data, targetBranchId, targetBranch],
  );

  if (!isOpen) return null;

  const handleDownloadExcel = async () => {
    setExportError(null);
    setExportSuccessMsg(null);
    setIsExporting(true);
    try {
      await exportToExcel(branchScopedData, exportScope);
      setExportSuccessMsg(
        `Файл Excel сформирован на сервере для участка [${targetBranch?.code || targetBranchId}].`,
      );
    } catch (err: any) {
      setExportError(err?.message || 'Не удалось выполнить выгрузку Excel с сервера.');
    } finally {
      setIsExporting(false);
    }
  };

  const handleDownloadTemplate = async () => {
    setImportError(null);
    try {
      await downloadSampleExcelTemplate();
    } catch (err: any) {
      setImportError(err?.message || 'Не удалось скачать шаблон .xlsx с сервера.');
    }
  };

  const processUploadedFile = async (file: File) => {
    setImportedSuccessMsg(null);
    setImportError(null);
    setPreview(null);

    if (!file.name.toLowerCase().endsWith('.xlsx')) {
      setSelectedFile(null);
      setImportError('Допускаются только файлы формата .xlsx (до 15 МБ).');
      return;
    }
    if (file.size > 15 * 1024 * 1024) {
      setSelectedFile(null);
      setImportError('Размер файла превышает допустимый лимит 15 МБ.');
      return;
    }

    setSelectedFile(file);
    setIsParsing(true);
    try {
      const res = await fastApiClient.parseExcelPreview(file);
      if (
        res.summary.equipmentCount === 0 &&
        res.summary.shiftsCount === 0 &&
        res.summary.ordersCount === 0
      ) {
        setImportError(
          'В файле не найдено подходящих строк спецтехники, сменных рапортов или заказов-нарядов.',
        );
        setPreview(null);
      } else {
        setPreview({
          fileName: res.fileName,
          sheetNames: res.sheetNames,
          summary: res.summary,
          previewEquipment: res.previewEquipment || [],
        });
      }
    } catch (err: any) {
      setImportError(err?.message || 'Ошибка разбора .xlsx на сервере.');
      setPreview(null);
    } finally {
      setIsParsing(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    void processUploadedFile(file);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    void processUploadedFile(file);
  };

  const handleExecuteImport = async () => {
    if (!selectedFile || !preview) return;
    if (importMode === 'replace' && !isAdmin) {
      setImportError('Полная замена данных участка доступна только администратору.');
      return;
    }
    setImportError(null);
    setImportedSuccessMsg(null);
    setIsImporting(true);
    try {
      const result = await fastApiClient.importBranchExcel(selectedFile, importMode, targetBranchId);
      await onImportSuccess(result);
      setImportedSuccessMsg(
        `Сохранено в PostgreSQL [${targetBranch?.code || targetBranchId}]: техники — ${result.importedUnits}, смен — ${result.importedShifts}, заказов — ${result.importedOrders}.`,
      );
      setSelectedFile(null);
      setPreview(null);
    } catch (err: any) {
      setImportError(err?.message || 'Не удалось импортировать файл .xlsx на сервер.');
    } finally {
      setIsImporting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm">
      <div className="bg-slate-900 border border-slate-800 rounded-2xl max-w-3xl w-full max-h-[92vh] overflow-y-auto shadow-2xl flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800 bg-slate-950/50">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <FileSpreadsheet className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-white tracking-tight">
                Обмен данными Excel (.xlsx)
              </h3>
              <p className="text-xs text-slate-400">
                Серверная обработка через FastAPI (openpyxl) с проверкой формата и защитой формул
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Branch Selector */}
        <div className="px-6 py-3 bg-slate-950/70 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs text-slate-300">
            <MapPin className="w-4 h-4 text-amber-400 shrink-0" />
            <span>Целевой участок:</span>
            {data.activeBranch ? (
              <span className="font-semibold text-white">
                [{data.activeBranch.code}] {data.activeBranch.name}
              </span>
            ) : (
              <select
                value={targetBranchId}
                onChange={e => setSelectedBranchId(e.target.value)}
                className="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-xs text-white focus:outline-none focus:border-amber-500"
              >
                {(data.branches || []).map(br => (
                  <option key={br.id} value={br.id}>
                    [{br.code}] {br.name}
                  </option>
                ))}
              </select>
            )}
          </div>
          <span className="text-[11px] font-mono text-slate-400">
            Техника: {branchScopedData.equipmentList.length} · Смены:{' '}
            {branchScopedData.shiftReports.length} · Заказы: {branchScopedData.orders.length}
          </span>
        </div>

        {/* Tabs */}
        <div className="px-6 pt-4 flex gap-2 border-b border-slate-800">
          <button
            type="button"
            onClick={() => setActiveTab('export')}
            className={`px-4 py-2.5 text-xs font-semibold border-b-2 transition cursor-pointer flex items-center gap-2 ${
              activeTab === 'export'
                ? 'border-emerald-500 text-emerald-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Download className="w-4 h-4" />
            <span>Экспорт в Excel</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('import')}
            className={`px-4 py-2.5 text-xs font-semibold border-b-2 transition cursor-pointer flex items-center gap-2 ${
              activeTab === 'import'
                ? 'border-amber-500 text-amber-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <UploadCloud className="w-4 h-4" />
            <span>Импорт из Excel</span>
          </button>
        </div>

        {/* Body */}
        <div className="p-6 space-y-5">
          {activeTab === 'export' ? (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {[
                  {
                    id: 'all' as const,
                    title: 'Полная книга участка',
                    desc: 'Парк техники, смены ЭСМ-7, заказы-наряды и сводка P&L (4 листа)',
                  },
                  {
                    id: 'fleet' as const,
                    title: 'Только парк техники',
                    desc: `Реестр ОС, ставки, ГСМ, выручка и прибыль (${branchScopedData.equipmentList.length} ед.)`,
                  },
                  {
                    id: 'shifts' as const,
                    title: 'Сменные рапорты ЭСМ-7',
                    desc: `Часы, счётчики START/STOP, топливо и ФОТ (${branchScopedData.shiftReports.length} записей)`,
                  },
                  {
                    id: 'orders' as const,
                    title: 'Заказы-наряды и договоры',
                    desc: `План/факт часов, оплаты и дебиторка (${branchScopedData.orders.length} записей)`,
                  },
                ].map(item => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setExportScope(item.id)}
                    className={`p-3.5 rounded-xl border text-left transition cursor-pointer ${
                      exportScope === item.id
                        ? 'bg-emerald-500/10 border-emerald-500/50 text-white'
                        : 'bg-slate-950/60 border-slate-800 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="text-xs font-bold">{item.title}</div>
                    <div className="text-[11px] text-slate-400 mt-1">{item.desc}</div>
                  </button>
                ))}
              </div>

              {exportError && (
                <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{exportError}</span>
                </div>
              )}

              {exportSuccessMsg && (
                <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{exportSuccessMsg}</span>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition cursor-pointer"
                >
                  Закрыть
                </button>
                <button
                  type="button"
                  disabled={isExporting || !targetBranchId}
                  onClick={() => void handleDownloadExcel()}
                  className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold transition cursor-pointer inline-flex items-center gap-2"
                >
                  {isExporting ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>{isExporting ? 'Формируем .xlsx...' : 'Скачать .xlsx с сервера'}</span>
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {!canImport && (
                <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs flex items-start gap-2">
                  <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>
                    Импорт в базу данных разрешён ролям <strong>Администратор</strong>,{' '}
                    <strong>Fleet Manager</strong> и <strong>Бухгалтер</strong>.
                  </span>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-slate-300">
                  Загрузите файл <code className="text-emerald-300">.xlsx</code> (до 15 МБ).
                  Сервер проверит структуру и покажет предпросмотр до записи в базу.
                </span>
                <button
                  type="button"
                  onClick={() => void handleDownloadTemplate()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 text-xs font-medium transition cursor-pointer"
                >
                  <FileCheck className="w-3.5 h-3.5 text-emerald-400" />
                  <span>Скачать шаблон .xlsx</span>
                </button>
              </div>

              {/* Dropzone */}
              <div
                onDragOver={e => {
                  e.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={handleDrop}
                className={`border-2 border-dashed rounded-xl p-6 text-center transition ${
                  dragActive
                    ? 'border-amber-400 bg-amber-500/10'
                    : 'border-slate-700 bg-slate-950/60 hover:border-slate-600'
                }`}
              >
                <input
                  id="excel-import-input"
                  type="file"
                  accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                  onChange={handleFileChange}
                  disabled={!canImport || isParsing || isImporting}
                  className="hidden"
                />
                <label
                  htmlFor="excel-import-input"
                  className={`flex flex-col items-center gap-2 ${
                    canImport ? 'cursor-pointer' : 'cursor-not-allowed opacity-60'
                  }`}
                >
                  {isParsing ? (
                    <Loader2 className="w-8 h-8 text-amber-400 animate-spin" />
                  ) : (
                    <UploadCloud className="w-8 h-8 text-amber-400" />
                  )}
                  <span className="text-xs font-semibold text-white">
                    {isParsing
                      ? 'Проверяем и разбираем файл на сервере...'
                      : selectedFile
                        ? `Выбран файл: ${selectedFile.name}`
                        : 'Перетащите .xlsx сюда или нажмите для выбора файла'}
                  </span>
                  <span className="text-[11px] text-slate-400">
                    Листы: «Парк техники», «Смены ЭСМ-7», «Заказы-наряды»
                  </span>
                </label>
              </div>

              {/* Mode Selector */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label
                  className={`p-3 rounded-xl border cursor-pointer flex items-start gap-2.5 ${
                    importMode === 'merge'
                      ? 'bg-amber-500/10 border-amber-500/50'
                      : 'bg-slate-950/60 border-slate-800'
                  }`}
                >
                  <input
                    type="radio"
                    name="excelImportMode"
                    checked={importMode === 'merge'}
                    onChange={() => setImportMode('merge')}
                    className="mt-0.5 accent-amber-500"
                  />
                  <div>
                    <div className="text-xs font-bold text-white">Добавить / обновить (merge)</div>
                    <div className="text-[11px] text-slate-400">
                      Существующие записи участка сохраняются и обновляются по номеру.
                    </div>
                  </div>
                </label>

                <label
                  className={`p-3 rounded-xl border flex items-start gap-2.5 ${
                    !isAdmin
                      ? 'opacity-50 cursor-not-allowed bg-slate-950/40 border-slate-800'
                      : importMode === 'replace'
                        ? 'bg-rose-500/10 border-rose-500/50 cursor-pointer'
                        : 'bg-slate-950/60 border-slate-800 cursor-pointer'
                  }`}
                >
                  <input
                    type="radio"
                    name="excelImportMode"
                    checked={importMode === 'replace'}
                    disabled={!isAdmin}
                    onChange={() => setImportMode('replace')}
                    className="mt-0.5 accent-rose-500"
                  />
                  <div>
                    <div className="text-xs font-bold text-white">
                      Полная замена участка (replace)
                    </div>
                    <div className="text-[11px] text-slate-400">
                      {isAdmin
                        ? 'Удаляет старые записи выбранного участка перед загрузкой.'
                        : 'Доступно только роли администратора (admin).'}
                    </div>
                  </div>
                </label>
              </div>

              {/* Preview Summary & Table */}
              {preview && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-bold text-white">
                      <Table className="w-4 h-4 text-emerald-400" />
                      <span>Предпросмотр: {preview.fileName}</span>
                    </div>
                    <div className="text-[11px] font-mono text-emerald-300">
                      Техника: {preview.summary.equipmentCount} · Смены:{' '}
                      {preview.summary.shiftsCount} · Заказы: {preview.summary.ordersCount}
                    </div>
                  </div>
                  {preview.previewEquipment.length > 0 && (
                    <div className="overflow-x-auto max-h-48 overflow-y-auto border border-slate-800 rounded-lg">
                      <table className="w-full text-left text-[11px]">
                        <thead className="bg-slate-900 text-slate-400 sticky top-0">
                          <tr>
                            <th className="px-2.5 py-1.5">Инв. №</th>
                            <th className="px-2.5 py-1.5">Наименование</th>
                            <th className="px-2.5 py-1.5">Тип</th>
                            <th className="px-2.5 py-1.5">Статус</th>
                            <th className="px-2.5 py-1.5 text-right">Часы</th>
                            <th className="px-2.5 py-1.5 text-right">Выручка (₽)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70 text-slate-200">
                          {preview.previewEquipment.slice(0, 15).map((row, i) => (
                            <tr key={`${row.inventoryNumber}-${i}`}>
                              <td className="px-2.5 py-1.5 font-mono text-amber-300">
                                {row.inventoryNumber}
                              </td>
                              <td className="px-2.5 py-1.5">{row.name}</td>
                              <td className="px-2.5 py-1.5 font-mono text-slate-400">{row.type}</td>
                              <td className="px-2.5 py-1.5 font-mono text-slate-400">
                                {row.status}
                              </td>
                              <td className="px-2.5 py-1.5 text-right font-mono">
                                {row.monthHours}
                              </td>
                              <td className="px-2.5 py-1.5 text-right font-mono">
                                {row.revenueMonth.toLocaleString('ru-RU')}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}

              {importError && (
                <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{importError}</span>
                </div>
              )}

              {importedSuccessMsg && (
                <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{importedSuccessMsg}</span>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition cursor-pointer"
                >
                  Закрыть
                </button>
                <button
                  type="button"
                  disabled={!canImport || !selectedFile || !preview || isImporting || isParsing}
                  onClick={() => void handleExecuteImport()}
                  className="px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 text-xs font-bold transition cursor-pointer inline-flex items-center gap-2"
                >
                  {isImporting ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <UploadCloud className="w-4 h-4" />
                  )}
                  <span>
                    {isImporting ? 'Импортируем в БД...' : 'Импортировать данные в PostgreSQL'}
                  </span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
