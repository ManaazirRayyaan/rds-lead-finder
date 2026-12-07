import { useCallback, useEffect, useRef, useState } from 'react';
import { api, store } from '../api';
import ExportMenu from '../components/ExportMenu';
import { loadVisibleDetails, mergeDetailPatches } from '../savedDetails';

const STATUSES = ['New', 'Not Contacted', 'Contacted', 'Follow-up Required', 'Responded', 'Interested', 'Meeting Scheduled', 'Proposal Sent', 'Negotiation', 'Not Interested'];
const OUTCOMES = ['No Answer', 'Busy', 'Spoke to Reception', 'Spoke to Decision Maker', 'Interested', 'Not Interested', 'Requested Follow-up', 'Meeting Requested'];
const CHANNELS = ['WhatsApp', 'Email', 'Phone Call', 'In-person Meeting', 'Video Meeting', 'Other'];
const OPTIONAL = [['email', 'Email'], ['website', 'Website'], ['city', 'City'], ['state', 'State'], ['country', 'Country'], ['source', 'Lead source'], ['assigned_to', 'Assigned salesperson'], ['qualification_score', 'Qualification score'], ['estimated_value', 'Estimated deal value'], ['notes', 'Notes'], ['created_at', 'Date added']];
const date = (value) => value ? new Date(value).toLocaleString() : '—';
const inputDate = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
const localDate = (value) => value ? new Date(new Date(value).getTime() - new Date(value).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : '';
const emptyFilters = { q: '', category: '', city: '', sales_status: '', assigned_to: '', proposal_sent: '', called: '', followup_due: '', deal_created: '', finalized: '', contact_available: '', min_score: '', sort: 'newest' };
const initialForm = { summary: '', message_text: '', phone: '', outcome: '', notes: '', next_action: '', reason: '', channel: 'Phone Call', occurred_at: inputDate(), follow_up_at: '' };
const newKey = () => crypto.randomUUID();

function displayed(row, key) {
  const live = row.details_status === 'loaded' ? row.place : null;
  const fields = { name: live?.name, category: live?.category, phone: live?.phone, website: live?.website,
    city: live?.city, state: live?.state, country: live?.country };
  // Place data is read-only display data. CRM/contact values are preferred when present.
  if (key === 'name') return row.authorized_details?.name || (row.name && !row.name.startsWith('Saved listing · ChIJ') ? row.name : '') || fields.name || (row.details_status === 'loading' ? 'Loading business…' : 'Business details unavailable');
  if (key === 'phone') return row.phone_display || row.authorized_details?.phone || fields.phone || '—';
  if (key === 'email') return row.email_display || row.authorized_details?.email || '—';
  if (key === 'estimated_value') return row.estimated_value == null ? '—' : new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(row.estimated_value);
  return row.authorized_details?.[key] || row[key] || fields[key] || '—';
}

function detailSource(row) {
  if (row.authorized_details?.name) return `${row.authorized_sources?.name || 'Authorized CRM data'} · retained`;
  if (row.details_status === 'loading') return 'Loading Google details…';
  if (row.details_status === 'loaded') return 'Google Maps live · display only';
  if (row.details_status === 'failed') return 'Live details failed';
  return 'Details unavailable';
}

function Modal({ title, children, onClose }) {
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section role="dialog" aria-modal="true" aria-label={title} className="panel max-h-[90dvh] w-full max-w-2xl overflow-y-auto p-5 shadow-2xl"><div className="mb-4 flex items-center justify-between gap-3"><h2 className="text-lg font-semibold">{title}</h2><button className="btn" type="button" onClick={onClose}>Close</button></div>{children}</section>
  </div>;
}

function FormField({ label, children }) { return <label className="block min-w-0"><span className="label">{label}</span>{children}</label>; }

export default function ContactsWorkspace({ notify, role, username }) {
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(0);
  const [limit, setLimit] = useState(25);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState({ total: 0, items: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(new Set());
  const [columns, setColumns] = useState([]);
  const [modal, setModal] = useState(null);
  const [form, setForm] = useState(initialForm);
  const [busy, setBusy] = useState(false);
  const [stages, setStages] = useState([]);
  const [companyDetail, setCompanyDetail] = useState(null);
  const [dealForm, setDealForm] = useState(null);
  const [bulkAction, setBulkAction] = useState('status');
  const [bulkValue, setBulkValue] = useState('Contacted');
  const [bulkDate, setBulkDate] = useState('');
  const [presetName, setPresetName] = useState('');
  const [presets, setPresets] = useState(() => { try { return JSON.parse(store.get('rds_contact_filter_presets') || '{}'); } catch { return {}; } });
  const request = useRef(0);
  const canWrite = ['owner', 'sales_manager', 'sales_executive'].includes(role);

  const reload = useCallback(() => setVersion((current) => current + 1), []);
  const changeFilter = (key, value) => { setFilters((current) => ({ ...current, [key]: value })); setPage(0); setSelected(new Set()); };
  useEffect(() => {
    const id = ++request.current;
    const controller = new AbortController();
    setLoading(true); setError('');
    const params = new URLSearchParams({ limit: String(limit), offset: String(page * limit) });
    Object.entries(filters).forEach(([key, value]) => { if (value !== '') params.set(key, String(value)); });
    void api(`/api/crm/workspace?${params}`, { signal: controller.signal }).then(async (result) => {
      if (request.current !== id) return;
      const items = result.items.map((row) => ({ ...row, details_status: row.place_id ? 'loading' : 'unavailable' }));
      setData({ ...result, items }); setLoading(false);
      const linked = items.filter((row) => row.place_id);
      if (!linked.length) return;
      await loadVisibleDetails({ items: linked, signal: controller.signal, isCurrent: () => request.current === id,
        requestBatch: (ids, signal) => api('/api/crm/workspace/live', { method: 'POST', body: { company_ids: ids }, signal }),
        onProgress: (patches) => setData((current) => request.current === id ?
          { ...current, items: mergeDetailPatches(current.items, patches) } : current) });
    }).catch((err) => { if (request.current === id && err.name !== 'AbortError') { setError(err.message); setLoading(false); } });
    return () => { request.current += 1; controller.abort(); };
  }, [filters, page, limit, version]);

  const retryDetails = async (row) => {
    setData((current) => ({ ...current, items: current.items.map((item) => item.id === row.id ? { ...item, details_status: 'loading' } : item) }));
    const id = request.current;
    await loadVisibleDetails({ items: [row], isCurrent: () => request.current === id,
      requestBatch: (ids, signal) => api('/api/crm/workspace/live', { method: 'POST', body: { company_ids: ids }, signal }),
      onProgress: (patches) => setData((current) => request.current === id ?
        { ...current, items: mergeDetailPatches(current.items, patches) } : current) });
  };
  const setRowStatus = async (row, value) => {
    try { await api(`/api/crm/workspace/${row.id}/status`, { method: 'PATCH', body: { sales_status: value } }); notify('Sales status updated.'); reload(); }
    catch (err) { notify(err.message, 'error'); }
  };
  const openActivity = (row, kind, withdrawing = false) => {
    setForm({ ...initialForm, phone: row.phone_display || '', channel: kind === 'proposal' ? 'WhatsApp' : 'Phone Call',
      summary: kind === 'proposal' ? 'Proposal sent outside CRM' : '', occurred_at: inputDate() });
    setModal({ row, kind, withdrawing, key: newKey() });
  };
  const saveActivity = async (event) => {
    event.preventDefault(); if (!modal) return;
    const { row, kind, withdrawing, key } = modal;
    const action = kind === 'proposal' ? 'whatsapp_proposal' : kind === 'call' ? 'phone_call' : 'conversation';
    setBusy(true);
    try {
      await api('/api/crm/engagements', { method: 'POST', body: { company_id: row.id, contact_id: row.contact_id,
        action, status: withdrawing ? 'withdrawn' : 'confirmed', channel: form.channel, phone: form.phone,
        summary: form.summary, message_text: form.message_text, outcome: form.outcome, notes: form.notes,
        next_action: form.next_action, reason: form.reason, occurred_at: new Date(form.occurred_at).toISOString(),
        follow_up_at: form.follow_up_at ? new Date(form.follow_up_at).toISOString() : null, idempotency_key: key } });
      setModal(null); notify(withdrawing ? 'Correction saved; history retained.' : 'Activity recorded.'); reload();
    } catch (err) { notify(err.message, 'error'); }
    finally { setBusy(false); }
  };
  const openDeal = async (row) => {
    setBusy(true);
    try {
      const [detail, pipeline] = await Promise.all([api(`/api/crm/companies/${row.id}?include_live=false`), api('/api/crm/stages')]);
      setCompanyDetail(detail); setStages(pipeline);
      setDealForm({ existing_deal_id: '', create_another: false, contact_id: row.contact_id || '', stage_id: pipeline.find((s) => s.kind === 'open')?.id || '',
        title: `${row.authorized_details?.name || row.name || 'Business'} project`, service: '', project_scope: '', estimated_value: '', agreed_value: '',
        currency: 'INR', project_start: '', expected_delivery: '', assigned_to: row.assigned_to || username || '', notes: '',
        related_proposal: '', related_quotation: '', finalization_confirmed: false });
      setModal({ row, kind: 'deal' });
    } catch (err) { notify(err.message, 'error'); }
    finally { setBusy(false); }
  };
  const saveDeal = async (event) => {
    event.preventDefault(); setBusy(true);
    try {
      await api(`/api/crm/workspace/${modal.row.id}/convert`, { method: 'POST', body: { ...dealForm,
        existing_deal_id: dealForm.existing_deal_id ? Number(dealForm.existing_deal_id) : null,
        contact_id: dealForm.contact_id ? Number(dealForm.contact_id) : null, stage_id: Number(dealForm.stage_id),
        estimated_value: Number(dealForm.estimated_value || 0), agreed_value: dealForm.agreed_value === '' ? null : Number(dealForm.agreed_value),
        project_start: dealForm.project_start ? new Date(dealForm.project_start).toISOString() : null,
        expected_delivery: dealForm.expected_delivery ? new Date(dealForm.expected_delivery).toISOString() : null } });
      notify('Linked deal saved. Open Deals & pipeline to view it.'); setModal(null); reload();
    } catch (err) { notify(err.message, 'error'); }
    finally { setBusy(false); }
  };
  const action = (row, name) => {
    if (name === 'profile') location.hash = `companies/${row.id}`;
    else if (name === 'email') { store.set('rds_compose_contact', row.contact_id ? String(row.contact_id) : ''); store.set('rds_compose_company', String(row.id)); location.hash = 'communications'; }
    else if (name === 'whatsapp') location.hash = row.contact_id ? `contacts/${row.contact_id}` : `companies/${row.id}`;
    else if (name === 'call') { if (row.phone_display) window.open(`tel:${encodeURIComponent(row.phone_display)}`, '_self'); openActivity(row, 'call'); }
    else if (name === 'conversation') openActivity(row, 'conversation');
    else if (name === 'note') { setForm({ ...initialForm, channel: 'Other' }); setModal({ row, kind: 'note' }); }
    else if (name === 'followup') { setForm({ ...initialForm, channel: 'Other' }); setModal({ row, kind: 'followup' }); }
    else if (name === 'deal') void openDeal(row);
    else if (name === 'communications') { store.set('rds_compose_contact', ''); store.set('rds_compose_company', String(row.id)); location.hash = 'communications'; }
  };
  const saveNoteOrFollowup = async (event) => {
    event.preventDefault(); setBusy(true);
    try {
      if (modal.kind === 'note') await api('/api/crm/activities', { method: 'POST', body: { company_id: modal.row.id, detail: form.notes } });
      else await api('/api/crm/tasks', { method: 'POST', body: { title: form.next_action || 'Follow up with prospect', company_id: modal.row.id, due_at: new Date(form.follow_up_at).toISOString(), priority: 'normal' } });
      notify(modal.kind === 'note' ? 'Note added.' : 'Follow-up scheduled.'); setModal(null); reload();
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  const applyBulk = async () => {
    if (!selected.size) return;
    if (bulkAction === 'archive' && !confirm(`Archive ${selected.size} selected companies?`)) return;
    setBusy(true);
    try { await api('/api/crm/workspace/bulk', { method: 'POST', body: { company_ids: [...selected], action: bulkAction,
      value: bulkValue, due_at: bulkAction === 'followup' ? new Date(bulkDate).toISOString() : null } });
      notify(`Updated ${selected.size} businesses.`); setSelected(new Set()); reload();
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  const savePreset = () => {
    const name = presetName.trim(); if (!name) return;
    const next = { ...presets, [name]: filters }; setPresets(next); store.set('rds_contact_filter_presets', JSON.stringify(next)); setPresetName(''); notify('Filter preset saved.');
  };
  const visible = data.items;
  const allSelected = visible.length > 0 && visible.every((row) => selected.has(row.id));
  const selectedStage = stages.find((stage) => stage.id === Number(dealForm?.stage_id));
  const field = (key, label, type = 'text', required = false) => <FormField label={label}><input className="field" type={type} value={form[key]} required={required} onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))} /></FormField>;
  const dealField = (key, label, type = 'text') => <FormField label={label}><input className="field" type={type} value={dealForm[key]} onChange={(event) => setDealForm((current) => ({ ...current, [key]: event.target.value }))} /></FormField>;
  const rowActions = (row) => <select aria-label={`Actions for ${displayed(row, 'name')}`} className="field min-w-36 text-xs" value="" onChange={(event) => { action(row, event.target.value); event.target.value = ''; }}><option value="">Quick actions…</option>{[['profile', 'Open CRM profile'], ['email', 'Send email'], ['whatsapp', 'Open WhatsApp / API'], ['call', 'Call / log call'], ['conversation', 'Log conversation'], ['note', 'Add note'], ['followup', 'Schedule follow-up'], ['deal', 'Convert to deal'], ['communications', 'View communications']].map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>;
  const proposalBox = (row) => <label className="inline-flex min-h-11 items-center gap-2"><input aria-label={`WhatsApp proposal sent for ${displayed(row, 'name')}`} type="checkbox" checked={!!row.proposal_sent} disabled={!canWrite || (row.proposal_sent && row.proposal_source === 'provider')} onChange={(event) => openActivity(row, 'proposal', !event.target.checked)} /><span className="text-xs text-muted">{row.proposal_source === 'provider' ? `API · ${row.proposal_status}` : row.proposal_sent ? 'Manual' : 'Not recorded'}</span></label>;
  const calledBox = (row) => <label className="inline-flex min-h-11 items-center gap-2"><input aria-label={`Called on phone for ${displayed(row, 'name')}`} type="checkbox" checked={!!row.called} disabled={!canWrite} onChange={(event) => openActivity(row, 'call', !event.target.checked)} /><span className="text-xs text-muted">{row.called ? 'Manual' : 'Not recorded'}</span></label>;
  const statusSelect = (row) => <select aria-label={`Sales status for ${displayed(row, 'name')}`} className="field min-w-40 text-xs" value={row.sales_status || 'New'} disabled={!canWrite} onChange={(event) => setRowStatus(row, event.target.value)}>{[...STATUSES, 'Project Finalized'].map((value) => <option key={value} value={value} disabled={value === 'Project Finalized' && row.sales_status !== value}>{value}</option>)}</select>;

  return <section className="min-w-0 space-y-4" aria-label="Contacts sales workspace">
    <div className="panel grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
      <FormField label="Search business or contact"><input className="field" value={filters.q} onChange={(e) => changeFilter('q', e.target.value)} placeholder="Name, phone, email…" /></FormField>
      <FormField label="Category"><input className="field" value={filters.category} onChange={(e) => changeFilter('category', e.target.value)} /></FormField>
      <FormField label="City"><input className="field" value={filters.city} onChange={(e) => changeFilter('city', e.target.value)} /></FormField>
      <FormField label="Sales status"><select className="field" value={filters.sales_status} onChange={(e) => changeFilter('sales_status', e.target.value)}><option value="">All statuses</option>{[...STATUSES, 'Project Finalized'].map((s) => <option key={s}>{s}</option>)}</select></FormField>
      {[['proposal_sent', 'WhatsApp proposal'], ['called', 'Phone call'], ['followup_due', 'Follow-up due'], ['deal_created', 'Deal created'], ['finalized', 'Project finalized'], ['contact_available', 'Contact available']].map(([key, label]) => <FormField key={key} label={label}><select className="field" value={filters[key]} onChange={(e) => changeFilter(key, e.target.value)}><option value="">Any</option><option value="true">Yes</option><option value="false">No</option></select></FormField>)}
      <FormField label="Assigned salesperson"><input className="field" value={filters.assigned_to} onChange={(e) => changeFilter('assigned_to', e.target.value)} /></FormField>
      <FormField label="Minimum qualification score"><input className="field" type="number" min="0" max="100" value={filters.min_score} onChange={(e) => changeFilter('min_score', e.target.value)} /></FormField>
      <FormField label="Sort"><select className="field" value={filters.sort} onChange={(e) => changeFilter('sort', e.target.value)}>{[['newest', 'Newest'], ['oldest', 'Oldest'], ['name_asc', 'Business A–Z'], ['name_desc', 'Business Z–A'], ['status', 'Sales status'], ['city', 'City']].map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></FormField>
      <FormField label="Rows per page"><select className="field" value={limit} onChange={(e) => { setLimit(Number(e.target.value)); setPage(0); }}><option>25</option><option>50</option><option>100</option></select></FormField>
      <div className="flex flex-wrap items-end gap-2 sm:col-span-2"><button className="btn" onClick={() => { setFilters(emptyFilters); setPage(0); }}>Clear filters</button><input className="field max-w-40" aria-label="Filter preset name" placeholder="Preset name" value={presetName} onChange={(e) => setPresetName(e.target.value)} /><button className="btn" onClick={savePreset}>Save preset</button><select className="field max-w-40" aria-label="Load filter preset" value="" onChange={(e) => { if (presets[e.target.value]) { setFilters(presets[e.target.value]); setPage(0); } }}><option value="">Load preset…</option>{Object.keys(presets).map((name) => <option key={name}>{name}</option>)}</select></div>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted">{loading ? 'Loading…' : `${data.total} business${data.total === 1 ? '' : 'es'} · page ${page + 1}`}</p><div className="flex flex-wrap gap-2"><details className="relative"><summary className="btn cursor-pointer">Columns</summary><div className="absolute right-0 z-30 mt-2 w-56 rounded-xl border border-line bg-surface p-3 shadow-xl">{OPTIONAL.map(([key, label]) => <label key={key} className="flex min-h-9 items-center gap-2 text-sm"><input type="checkbox" checked={columns.includes(key)} onChange={(event) => setColumns((current) => event.target.checked ? [...current, key] : current.filter((item) => item !== key))} />{label}</label>)}</div></details><ExportMenu notify={notify} scopes={[{ label: 'Selected businesses', scope: 'companies_selected', count: selected.size, company_ids: [...selected] }]} /><button className="btn" onClick={reload}>Refresh</button></div></div>
    {selected.size > 0 && <div className="panel flex flex-wrap items-end gap-2 p-3"><span className="text-sm font-medium">{selected.size} selected</span><select className="field max-w-44" aria-label="Bulk action" value={bulkAction} onChange={(e) => { setBulkAction(e.target.value); setBulkValue(e.target.value === 'status' ? 'Contacted' : ''); }}><option value="status">Change status</option>{['owner', 'sales_manager'].includes(role) && <option value="assign">Assign salesperson</option>}<option value="followup">Set follow-up</option><option value="tags">Add tags</option><option value="archive">Archive selected</option></select>{bulkAction === 'status' ? <select className="field max-w-44" value={bulkValue} onChange={(e) => setBulkValue(e.target.value)}>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select> : bulkAction === 'followup' ? <input className="field max-w-52" type="datetime-local" value={bulkDate} onChange={(e) => setBulkDate(e.target.value)} /> : !['archive'].includes(bulkAction) && <input className="field max-w-52" aria-label="Bulk action value" value={bulkValue} onChange={(e) => setBulkValue(e.target.value)} placeholder={bulkAction === 'assign' ? 'Username' : 'Comma-separated tags'} />}<button className="btn btn-primary" disabled={busy || (bulkAction === 'followup' && !bulkDate) || (['assign', 'tags'].includes(bulkAction) && !bulkValue.trim())} onClick={applyBulk}>Apply</button><button className="btn" onClick={() => setSelected(new Set())}>Clear selection</button></div>}
    {error && <p role="alert" className="panel p-4 text-sm text-accent">{error} <button className="underline" onClick={reload}>Retry</button></p>}
    {!loading && !error && visible.length === 0 && <p className="panel p-8 text-center text-sm text-muted">No businesses match these filters. Add a saved lead to CRM or clear filters.</p>}
    {visible.length > 0 && <><div className="hidden max-w-full overflow-x-auto rounded-xl border border-line lg:block"><table className="w-full min-w-max text-left text-sm"><thead className="sticky top-0 z-10 bg-surface"><tr className="border-b border-line text-xs text-muted"><th className="p-3"><input type="checkbox" aria-label="Select visible businesses" checked={allSelected} onChange={(e) => setSelected(e.target.checked ? new Set(visible.map((r) => r.id)) : new Set())} /></th>{['Business name', 'Category', 'Contact person', 'Contact number', 'WhatsApp proposal sent', 'Called on phone', 'Sales status', 'Last contacted', 'Next follow-up', ...OPTIONAL.filter(([key]) => columns.includes(key)).map(([, label]) => label), 'Actions'].map((label) => <th key={label} className="whitespace-nowrap p-3 font-semibold">{label}</th>)}</tr></thead><tbody>{visible.map((row) => <tr key={row.id} className="border-b border-line/70 align-top hover:bg-ink/[0.025]"><td className="p-3"><input type="checkbox" aria-label={`Select ${displayed(row, 'name')}`} checked={selected.has(row.id)} onChange={(e) => setSelected((current) => { const next = new Set(current); e.target.checked ? next.add(row.id) : next.delete(row.id); return next; })} /></td><td className="max-w-56 p-3"><a className="block break-words font-semibold text-accent hover:underline" href={`#companies/${row.id}`}>{displayed(row, 'name')}</a>{row.place_id && <span className="text-[11px] text-muted">{detailSource(row)}</span>}{row.details_status === 'failed' && <button className="ml-1 text-xs underline" onClick={() => retryDetails(row)}>Retry</button>}</td><td className="max-w-40 break-words p-3">{displayed(row, 'category')}</td><td className="max-w-40 break-words p-3">{row.contact_name || (row.contact_count > 1 ? `${row.contact_count} people · choose in profile` : 'Business contact')}</td><td className="whitespace-nowrap p-3">{displayed(row, 'phone')}</td><td className="p-3">{proposalBox(row)}</td><td className="p-3">{calledBox(row)}</td><td className="p-3">{statusSelect(row)}</td><td className="whitespace-nowrap p-3">{date(row.last_contacted_at)}</td><td className="whitespace-nowrap p-3">{date(row.next_follow_up_at)}</td>{OPTIONAL.filter(([key]) => columns.includes(key)).map(([key]) => <td key={key} className="max-w-44 break-words p-3">{key === 'created_at' ? date(row[key]) : displayed(row, key)}</td>)}<td className="p-3">{rowActions(row)}</td></tr>)}</tbody></table></div>
      <div className="space-y-3 lg:hidden">{visible.map((row) => <article key={row.id} className="panel min-w-0 space-y-3 p-4"><div className="flex items-start gap-3"><input className="mt-1 h-5 w-5 shrink-0" type="checkbox" aria-label={`Select ${displayed(row, 'name')}`} checked={selected.has(row.id)} onChange={(e) => setSelected((current) => { const next = new Set(current); e.target.checked ? next.add(row.id) : next.delete(row.id); return next; })} /><div className="min-w-0"><a className="block break-words font-semibold text-accent" href={`#companies/${row.id}`}>{displayed(row, 'name')}</a><p className="break-words text-xs text-muted">{displayed(row, 'category')} · {row.contact_name || 'Business contact'}</p><p className="mt-1 break-all text-sm">{displayed(row, 'phone')}</p>{row.details_status === 'failed' && <button className="text-xs underline" onClick={() => retryDetails(row)}>Retry live details</button>}</div></div><div className="grid grid-cols-2 gap-2"><div><p className="text-xs text-muted">WhatsApp proposal</p>{proposalBox(row)}</div><div><p className="text-xs text-muted">Called on phone</p>{calledBox(row)}</div></div><div><p className="text-xs text-muted">Sales status</p>{statusSelect(row)}</div><p className="text-xs text-muted">Next follow-up: {date(row.next_follow_up_at)}</p>{rowActions(row)}</article>)}</div></>}
    <div className="flex flex-wrap items-center justify-between gap-3 text-sm"><span className="text-muted">Showing {data.total ? page * limit + 1 : 0}–{Math.min((page + 1) * limit, data.total)} of {data.total}</span><div className="flex gap-2"><button className="btn" disabled={page === 0 || loading} onClick={() => { setPage((p) => p - 1); setSelected(new Set()); }}>Previous</button><button className="btn" disabled={(page + 1) * limit >= data.total || loading} onClick={() => { setPage((p) => p + 1); setSelected(new Set()); }}>Next</button></div></div>
    <p className="text-xs text-muted">Google Maps live fields are shown only in this view and cannot be exported or used to personalize outreach. A phone number alone does not establish WhatsApp opt-in. Opening WhatsApp or a dialer never marks an activity complete.</p>
    {modal && modal.kind !== 'deal' && <Modal title={modal.kind === 'proposal' ? (modal.withdrawing ? 'Correct proposal confirmation' : 'Confirm WhatsApp proposal sent') : modal.kind === 'call' ? (modal.withdrawing ? 'Correct call confirmation' : 'Log phone call') : modal.kind === 'conversation' ? 'Log conversation' : modal.kind === 'note' ? 'Add internal note' : 'Schedule follow-up'} onClose={() => setModal(null)}><p className="mb-4 text-sm text-muted">{displayed(modal.row, 'name')} · {modal.withdrawing ? 'The prior record remains in the audit history.' : 'Nothing is sent from this dialog.'}</p><form className="grid gap-3 sm:grid-cols-2" onSubmit={['note', 'followup'].includes(modal.kind) ? saveNoteOrFollowup : saveActivity}>
      {!['note', 'followup'].includes(modal.kind) && <>{modal.kind === 'conversation' && <FormField label="Channel"><select className="field" value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })}>{CHANNELS.map((c) => <option key={c}>{c}</option>)}</select></FormField>}{field('occurred_at', 'Date and time', 'datetime-local', true)}{field('phone', 'Contact number')}{modal.withdrawing ? field('reason', 'Reason for correction', 'text', true) : <>{modal.kind === 'call' && <FormField label="Call outcome"><select className="field" value={form.outcome} onChange={(e) => setForm({ ...form, outcome: e.target.value })}><option value="">Select outcome</option>{OUTCOMES.map((o) => <option key={o}>{o}</option>)}</select></FormField>}{field('summary', modal.kind === 'conversation' ? 'Conversation summary' : 'Summary', 'text', modal.kind === 'conversation')}{modal.kind === 'proposal' && <FormField label="Proposal template / message text"><textarea className="field h-24 py-2" value={form.message_text} onChange={(e) => setForm({ ...form, message_text: e.target.value })} /></FormField>}{field('next_action', 'Next action')}{field('follow_up_at', 'Follow-up date', 'datetime-local')}</>}</>}
      {modal.kind === 'followup' && <>{field('next_action', 'Task title')}{field('follow_up_at', 'Follow-up date and time', 'datetime-local', true)}</>}
      {modal.kind !== 'followup' && <FormField label={modal.kind === 'note' ? 'Note' : 'Full notes'}><textarea className="field h-28 py-2" value={form.notes} required={modal.kind === 'note'} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></FormField>}
      <div className="flex gap-2 sm:col-span-2"><button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save record'}</button><button type="button" className="btn" onClick={() => setModal(null)}>Cancel</button></div>
    </form></Modal>}
    {modal?.kind === 'deal' && dealForm && <Modal title="Convert to Deal / Finalize Project" onClose={() => setModal(null)}><p className="mb-4 text-sm text-muted">{displayed(modal.row, 'name')} · {companyDetail?.phone || modal.row.phone_display || 'No CRM phone'} · {companyDetail?.email || modal.row.email_display || 'No CRM email'}. The company stays in Contacts.</p><form className="grid gap-3 sm:grid-cols-2" onSubmit={saveDeal}>
      {!!companyDetail?.deals?.length && <FormField label="Existing opportunity"><select className="field" value={dealForm.existing_deal_id} onChange={(e) => { const chosen = companyDetail.deals.find((d) => d.id === Number(e.target.value)); setDealForm((current) => chosen ? { ...current, existing_deal_id: String(chosen.id), create_another: false, contact_id: chosen.contact_id || '', stage_id: chosen.stage_id, title: chosen.title, service: chosen.service || '', project_scope: chosen.project_scope || '', estimated_value: chosen.value ?? '', agreed_value: chosen.agreed_value ?? '', currency: chosen.currency || 'INR', project_start: localDate(chosen.project_start), expected_delivery: localDate(chosen.expected_delivery), assigned_to: chosen.assigned_to || '', notes: chosen.notes || '', related_proposal: chosen.related_proposal || '', related_quotation: chosen.related_quotation || '', finalization_confirmed: false } : { ...current, existing_deal_id: '', create_another: false }); }}><option value="">Select existing deal or create another</option>{companyDetail.deals.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}</select></FormField>}
      {!!companyDetail?.deals?.length && !dealForm.existing_deal_id && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={dealForm.create_another} onChange={(e) => setDealForm({ ...dealForm, create_another: e.target.checked })} />Create another opportunity</label>}
      <FormField label="Associated contact"><select className="field" value={dealForm.contact_id} onChange={(e) => setDealForm({ ...dealForm, contact_id: e.target.value })}><option value="">Select contact</option>{companyDetail?.contacts?.map((c) => <option key={c.id} value={c.id}>{c.contact_type === 'business' ? 'Business contact' : `${c.first_name} ${c.last_name}`}</option>)}</select></FormField>
      <FormField label="Pipeline stage"><select className="field" required value={dealForm.stage_id} onChange={(e) => setDealForm({ ...dealForm, stage_id: e.target.value, finalization_confirmed: false })}>{stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></FormField>
      {dealField('title', 'Deal title')}{dealField('service', 'Service required')}{dealField('estimated_value', 'Estimated value', 'number')}{dealField('agreed_value', 'Agreed value', 'number')}{dealField('currency', 'Currency')}{dealField('project_start', 'Project start', 'datetime-local')}{dealField('expected_delivery', 'Expected delivery', 'datetime-local')}{dealField('assigned_to', 'Assigned team member')}{dealField('related_proposal', 'Related proposal reference')}{dealField('related_quotation', 'Related quotation reference')}
      <FormField label="Project scope"><textarea className="field h-24 py-2" value={dealForm.project_scope} onChange={(e) => setDealForm({ ...dealForm, project_scope: e.target.value })} /></FormField><FormField label="Notes"><textarea className="field h-24 py-2" value={dealForm.notes} onChange={(e) => setDealForm({ ...dealForm, notes: e.target.value })} /></FormField>
      {selectedStage?.kind === 'won' && <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" required checked={dealForm.finalization_confirmed} onChange={(e) => setDealForm({ ...dealForm, finalization_confirmed: e.target.checked })} />I confirm the client agreed and this project is finalized.</label>}
      <div className="flex gap-2 sm:col-span-2"><button className="btn btn-primary" disabled={busy || (!!companyDetail?.deals?.length && !dealForm.existing_deal_id && !dealForm.create_another)}>{busy ? 'Saving…' : selectedStage?.kind === 'won' ? 'Finalize project' : 'Save linked deal'}</button><button type="button" className="btn" onClick={() => setModal(null)}>Cancel</button></div>
    </form></Modal>}
  </section>;
}
