import { ChangeEvent, FormEvent, useEffect, useState } from 'react';
import {
  apiClient,
  MedicalConversation,
  MedicalMessage,
  MedicalOverview,
  MedicalProfile,
  MedicalRecord,
} from '../../api/client';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void };
type Tab = 'chat' | 'card' | 'archive';

const emptyProfile: MedicalProfile = {
  full_name: '', birth_date: '', blood_type: '', allergies: '',
  chronic_conditions: '', medications: '', notes: '',
};

export function MedicalWorkspace({ isAuthenticated = false, onRequireAuth }: Props) {
  const [tab, setTab] = useState<Tab>('chat');
  const [projectId, setProjectId] = useState('');
  const [profile, setProfile] = useState<MedicalProfile>(emptyProfile);
  const [conversations, setConversations] = useState<MedicalConversation[]>([]);
  const [records, setRecords] = useState<MedicalRecord[]>([]);
  const [messages, setMessages] = useState<MedicalMessage[]>([]);
  const [activeConversationId, setActiveConversationId] = useState('');
  const [input, setInput] = useState('');
  const [saveToArchive, setSaveToArchive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(isAuthenticated ? null : 'Изучите раздел. Войти нужно перед отправкой материалов или сохранением медкарты.');

  const applyOverview = (overview: MedicalOverview) => {
    setProjectId(overview.project_id);
    setProfile(overview.profile.data);
    setConversations(overview.conversations);
    setRecords(overview.records);
    setActiveConversationId((current) => current || overview.conversations[0]?.id || '');
  };

  const loadMessages = async (conversationId: string) => {
    if (!isAuthenticated || !conversationId) return;
    setError(null);
    try { setMessages(await apiClient.getMedicalMessages(conversationId)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось загрузить беседу'); }
  };

  useEffect(() => {
    if (!isAuthenticated) {
      setConversations([]);
      setMessages([]);
      setActiveConversationId('');
      setRecords([]);
      setProfile(emptyProfile);
      return undefined;
    }
    let cancelled = false;
    void apiClient.getMedicalOverview().then(async (overview) => {
      if (cancelled) return;
      applyOverview(overview);
      let conversationId = overview.conversations[0]?.id;
      if (!conversationId) {
        const created = await apiClient.createMedicalConversation();
        if (cancelled) return;
        conversationId = created.id;
        setConversations([created]);
        setActiveConversationId(created.id);
      }
      if (conversationId) await loadMessages(conversationId);
    }).catch((reason) => {
      if (!cancelled) setError(reason instanceof Error ? reason.message : 'Не удалось открыть AI-Медицину');
    });
    return () => { cancelled = true; };
  }, [isAuthenticated]);

  useEffect(() => {
    if (activeConversationId && isAuthenticated) void loadMessages(activeConversationId);
  }, [activeConversationId, isAuthenticated]);

  const refreshOverview = async () => {
    if (!isAuthenticated) return;
    const overview = await apiClient.getMedicalOverview();
    applyOverview(overview);
  };

  const createConversation = async () => {
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы создать медицинскую беседу.');
      onRequireAuth?.();
      return;
    }
    setError(null);
    try {
      const conversation = await apiClient.createMedicalConversation();
      setConversations((items) => [conversation, ...items]);
      setActiveConversationId(conversation.id);
      setMessages([]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось создать беседу'); }
  };

  const sendMessage = async (event: FormEvent) => {
    event.preventDefault();
    const content = input.trim();
    if (!content || busy) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы отправить запрос. Текст останется в форме.');
      onRequireAuth?.();
      return;
    }
    if (!activeConversationId) {
      setNotice('Подготавливаем медицинскую беседу. Повторите отправку через мгновение.');
      return;
    }
    setBusy(true); setError(null); setNotice(null); setInput('');
    const userMessage: MedicalMessage = { id: `local-user-${Date.now()}`, role: 'user', content };
    setMessages((items) => [...items, userMessage]);
    try {
      const response = await apiClient.sendMedicalMessage(activeConversationId, content, saveToArchive);
      setMessages((items) => [...items, response.assistant_message]);
      if (response.record) setRecords((items) => [response.record as MedicalRecord, ...items]);
      setNotice(saveToArchive ? 'Ответ сохранён в архиве.' : 'Ответ добавлен в беседу.');
    } catch (reason) {
      setMessages((items) => items.filter((item) => item.id !== userMessage.id));
      setError(reason instanceof Error ? reason.message : 'Не удалось получить медицинский разбор');
    } finally { setBusy(false); }
  };

  const saveProfile = async (event: FormEvent) => {
    event.preventDefault();
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы сохранить медкарту.');
      onRequireAuth?.();
      return;
    }
    setBusy(true); setError(null);
    try { await apiClient.updateMedicalProfile(profile); setNotice('Медкарта сохранена.'); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось сохранить медкарту'); }
    finally { setBusy(false); }
  };

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || uploading) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, затем выберите файл. Файл останется на устройстве.');
      onRequireAuth?.();
      return;
    }
    if (!activeConversationId) {
      setNotice('Сначала дождитесь открытия медицинской беседы.');
      return;
    }
    setUploading(true); setError(null); setNotice(null);
    try {
      const asset = await apiClient.createAsset(projectId, file);
      await apiClient.uploadAsset(asset.id, file);
      const response = await apiClient.analyzeMedicalAsset({
        asset_id: asset.id,
        conversation_id: activeConversationId,
        instruction: 'Разбери файл простыми словами, выдели важные показатели и подготовь вопросы врачу.',
        title: file.name,
        save_to_archive: saveToArchive,
        idempotency_key: `medical-file-${crypto.randomUUID()}`,
      });
      setMessages((items) => [
        ...items,
        { id: `file-${Date.now()}`, role: 'user', content: `📎 ${file.name}` },
        response.assistant_message,
      ]);
      if (response.record) setRecords((items) => [response.record as MedicalRecord, ...items]);
      setNotice(saveToArchive ? 'Файл разобран и сохранён в архиве.' : 'Файл разобран и добавлен в беседу.');
      await refreshOverview();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось обработать файл'); }
    finally { setUploading(false); }
  };

  const field = (key: keyof MedicalProfile, label: string, placeholder: string, multiline = false) => (
    <label className="medical-field" key={key}>
      <span>{label}</span>
      {multiline ? <textarea value={profile[key]} onChange={(event) => setProfile({ ...profile, [key]: event.target.value })} placeholder={placeholder} rows={3} /> : <input value={profile[key]} onChange={(event) => setProfile({ ...profile, [key]: event.target.value })} placeholder={placeholder} />}
    </label>
  );

  return (
    <section className="medical-workspace" aria-label="AI-Медицина">
      <div className="medical-heading">
        <div><div className="eyebrow">🩺 Личное медицинское пространство</div><h1>AI-Медицина</h1><p>Медкарта, беседы и архив разборов — в одном защищённом разделе.</p></div>
        <button className="button ghost dark-ghost" type="button" onClick={createConversation}>+ Новая беседа</button>
      </div>
      <div className="medical-warning">⚠️ Сервис помогает понять документы и подготовить вопросы врачу. Он не ставит диагноз и не заменяет очную медицинскую помощь.</div>
      {error && <div className="alert" role="alert">{error}</div>}
      {notice && <div className="medical-notice" role="status">{notice}</div>}
      <div className="medical-tabs" role="tablist" aria-label="Разделы AI-Медицины">
        <button className={tab === 'chat' ? 'active' : ''} type="button" onClick={() => setTab('chat')}>💬 Чаты</button>
        <button className={tab === 'card' ? 'active' : ''} type="button" onClick={() => setTab('card')}>🗂 Медкарта</button>
        <button className={tab === 'archive' ? 'active' : ''} type="button" onClick={() => setTab('archive')}>📚 Архив</button>
      </div>

      {tab === 'chat' && <div className="medical-chat-layout">
        <aside className="medical-conversations">
          <div className="section-title"><h2>Беседы</h2><button className="link-button" type="button" onClick={createConversation}>Добавить</button></div>
          {conversations.length === 0 ? <p className="muted">Бесед пока нет.</p> : conversations.map((conversation) => <button key={conversation.id} type="button" className={`medical-conversation ${conversation.id === activeConversationId ? 'active' : ''}`} onClick={() => { setActiveConversationId(conversation.id); setMessages([]); }}>{conversation.title}<small>{conversation.last_message || 'Открыть беседу'}</small></button>)}
        </aside>
        <section className="medical-chat-card">
          <div className="medical-chat-title"><div><span className="status-dot" />Нейро-Ботик · Врач</div><small>справочный режим</small></div>
          <div className="medical-messages" aria-live="polite">
            {messages.length === 0 && <div className="medical-empty"><span>🩺</span><strong>С чего начнём?</strong><p>Опишите вопрос или загрузите выписку, анализы, МРТ/КТ, рентген или фото документа.</p></div>}
            {messages.map((message) => <div className={`medical-message ${message.role}`} key={message.id}><span>{message.role === 'assistant' ? '🩺 Нейро-Ботик' : 'Вы'}</span><p>{message.content}</p></div>)}
            {busy && <div className="medical-message assistant"><span>🩺 Нейро-Ботик</span><p className="typing">Разбираю материал…</p></div>}
          </div>
          <form className="medical-composer" onSubmit={sendMessage}>
            <textarea value={input} onChange={(event) => setInput(event.target.value)} placeholder="Напишите вопрос врачу или цель разбора…" rows={3} disabled={busy} />
            <div className="medical-composer-actions"><label className="upload-button">{uploading ? 'Обрабатываю…' : '📎 Загрузить файл'}<input type="file" accept=".pdf,.docx,.txt,.png,.jpg,.jpeg,.webp" onChange={handleFile} disabled={busy || uploading} /></label><label className="archive-check"><input type="checkbox" checked={saveToArchive} onChange={(event) => setSaveToArchive(event.target.checked)} /> Сохранять ответы в архив</label><button className="button primary" type="submit" disabled={busy || !input.trim()}>{busy ? 'Ждём…' : 'Отправить'}</button></div>
          </form>
        </section>
      </div>}

      {tab === 'card' && <form className="medical-card-form" onSubmit={saveProfile}>
        <div className="section-title"><div><h2>Медицинская карта</h2><p className="muted">Заполняйте только то, чем готовы поделиться с медицинским помощником.</p></div><button className="button primary" type="submit" disabled={busy}>{busy ? 'Сохраняем…' : 'Сохранить медкарту'}</button></div>
        <div className="medical-fields">{field('full_name', 'Имя', 'Как к вам обращаться')}{field('birth_date', 'Дата рождения', 'Например, 12.04.1985')}{field('blood_type', 'Группа крови', 'Если известна')}{field('allergies', 'Аллергии', 'Лекарства, продукты, реакции', true)}{field('chronic_conditions', 'Хронические состояния', 'Что важно учитывать', true)}{field('medications', 'Текущие препараты', 'Название и дозировка', true)}{field('notes', 'Дополнительные заметки', 'Операции, ограничения, важный контекст', true)}</div>
      </form>}

      {tab === 'archive' && <section className="medical-archive"><div className="section-title"><div><h2>Архив медицинских разборов</h2><p className="muted">Сохранённые ответы и документы доступны только вашему аккаунту.</p></div><span className="archive-count">{records.length} записей</span></div>{records.length === 0 ? <div className="empty-card">Архив пока пуст. Включите сохранение ответа и начните беседу или загрузите первый файл.</div> : <div className="medical-record-list">{records.map((record) => <details className="medical-record" key={record.id}><summary><span><strong>{record.title}</strong><small>{record.record_type} · {record.created_at ? new Date(record.created_at).toLocaleDateString('ru-RU') : 'сейчас'}</small></span><b>⌄</b></summary><p>{record.summary}</p></details>)}</div>}</section>}
    </section>
  );
}
