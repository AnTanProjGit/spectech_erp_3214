import React, { useEffect, useState } from 'react';
import { AlertCircle, CheckCircle2, KeyRound, RefreshCw, ShieldCheck } from 'lucide-react';
import { AdminUserRecord, fastApiClient } from '../../services/apiClient';

const ROLE_LABELS: Record<string, string> = {
  admin: 'Администратор',
  top_manager: 'Руководитель',
  fleet_manager: 'Руководитель участка',
  lawyer: 'Юрист',
  accountant: 'Бухгалтер',
  driver: 'Машинист'
};

type PasswordDraft = {
  password: string;
  confirmation: string;
};

export const AdminUsersSection: React.FC = () => {
  const [users, setUsers] = useState<AdminUserRecord[]>([]);
  const [passwordDrafts, setPasswordDrafts] = useState<Record<string, PasswordDraft>>({});
  const [loading, setLoading] = useState(true);
  const [savingUserId, setSavingUserId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadUsers = async () => {
    setLoading(true);
    setError(null);
    try {
      setUsers(await fastApiClient.getAdminUsers());
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Не удалось загрузить пользователей.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadUsers();
  }, []);

  const updateDraft = (userId: string, field: keyof PasswordDraft, value: string) => {
    setPasswordDrafts(current => {
      const previous = current[userId] || { password: '', confirmation: '' };
      return { ...current, [userId]: { ...previous, [field]: value } };
    });
  };

  const setUserPassword = async (user: AdminUserRecord) => {
    const draft = passwordDrafts[user.id] || { password: '', confirmation: '' };
    if (draft.password.length < 8) {
      setError('Пароль должен содержать не менее 8 символов.');
      return;
    }
    if (new TextEncoder().encode(draft.password).length > 72) {
      setError('Пароль не должен превышать 72 байта в кодировке UTF-8.');
      return;
    }
    if (draft.password !== draft.confirmation) {
      setError('Пароли не совпадают.');
      return;
    }

    setSavingUserId(user.id);
    setError(null);
    setNotice(null);
    try {
      await fastApiClient.resetAdminUserPassword(user.id, draft.password);
      setUsers(current =>
        current.map(item => (item.id === user.id ? { ...item, passwordConfigured: true } : item))
      );
      setPasswordDrafts(current => ({ ...current, [user.id]: { password: '', confirmation: '' } }));
      setNotice(`Пароль для ${user.email} сохранён. Передайте его пользователю по защищённому каналу.`);
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Не удалось сохранить пароль.');
    } finally {
      setSavingUserId(null);
    }
  };

  return (
    <section className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-white inline-flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-amber-400" />
            Пользователи и пароли
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Администратор задаёт или сбрасывает пароль. Пароль хранится только в виде хеша и не
            отображается после сохранения.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadUsers()}
          disabled={loading}
          className="inline-flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-700 text-slate-200 hover:bg-slate-800 disabled:opacity-50 text-xs font-semibold"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Обновить список
        </button>
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {loading && users.length === 0 ? (
        <p className="text-sm text-slate-400">Загружаем пользователей…</p>
      ) : users.length === 0 ? (
        <p className="text-sm text-slate-400">Пользователи не найдены.</p>
      ) : (
        <div className="space-y-3">
          {users.map(user => {
            const draft = passwordDrafts[user.id] || { password: '', confirmation: '' };
            const saving = savingUserId === user.id;
            return (
              <article
                key={user.id}
                className="grid gap-3 rounded-lg border border-slate-800 bg-slate-950 p-3 lg:grid-cols-[minmax(220px,1fr)_minmax(360px,1.3fr)]"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-white">{user.fullName}</div>
                  <div className="text-xs text-slate-300 break-all">{user.email}</div>
                  <div className="mt-1 text-[11px] text-slate-400">
                    {ROLE_LABELS[user.role] || user.role}
                    {user.isActive ? '' : ' · отключён'}
                  </div>
                  <div
                    className={`mt-2 inline-flex rounded-full px-2 py-1 text-[11px] font-semibold ${
                      user.passwordConfigured
                        ? 'bg-emerald-500/10 text-emerald-300'
                        : 'bg-amber-500/10 text-amber-300'
                    }`}
                  >
                    {user.passwordConfigured ? 'Пароль задан' : 'Пароль ещё не задан'}
                  </div>
                </div>

                <div className="grid gap-2 sm:grid-cols-2 sm:items-end">
                  <label className="text-[11px] font-medium text-slate-400">
                    Новый пароль (минимум 8 символов)
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={draft.password}
                      onChange={event => updateDraft(user.id, 'password', event.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white outline-none focus:border-amber-400"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-400">
                    Повторите пароль
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={draft.confirmation}
                      onChange={event => updateDraft(user.id, 'confirmation', event.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white outline-none focus:border-amber-400"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => void setUserPassword(user)}
                    disabled={saving || loading}
                    className="inline-flex items-center justify-center gap-2 rounded-lg bg-amber-500 px-3 py-2 text-xs font-bold text-slate-950 hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50 sm:col-span-2"
                  >
                    <KeyRound className="w-3.5 h-3.5" />
                    {saving ? 'Сохраняем…' : user.passwordConfigured ? 'Сменить пароль' : 'Назначить пароль'}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
