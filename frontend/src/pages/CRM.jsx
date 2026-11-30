import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Check, Plus, RefreshCw } from 'lucide-react';
import { api, store } from '../api';
import PageHeader from '../components/PageHeader';
import QuickOutreach from '../components/QuickOutreach';
import ExportMenu from '../components/ExportMenu';

const TITLES = { companies: 'Companies', contacts: 'Contacts', pipeline: 'Deals & pipeline', tasks: 'Tasks', team: 'Team' };
const money = (value, currency = 'INR') => new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: 0 }).format(Number(value || 0));
const date = (value) => value ? new Date(value).toLocaleDateString() : '—';
const initialCompany = { name: '', website: '', industry: '', category: '', website_status: '', rating: '', reviews_count: '', operating_status: '', metrics_data_source: '', email: '', phone: '', contact_data_source: '', profile_data_source: '', address: '', city: '', state: '', country: '', notes: '', tags: '' };
const initialContact = { first_name: '', last_name: '', email: '', phone: '', whatsapp: '', data_source: '', job_title: '', company_id: '', consent: false, whatsapp_consent: false, whatsapp_consent_note: '', whatsapp_consent_at: '', whatsapp_consent_source: '', whatsapp_consent_scope: '', whatsapp_consent_evidence: '', whatsapp_opted_out: false };
const initialDeal = { title: '', company_id: '', stage_id: '', value: '', service: '', next_action: '' };
const initialTask = { title: '', company_id: '', due_at: '', priority: 'normal' };

function Field({ label, value, onChange, type = 'text', required = false, ...rest }) {
  return <label className="block"><span className="label">{label}</span><input className="field" value={value ?? ''} onChange={(e) => onChange(e.target.value)} type={type} required={required} {...rest} /></label>;
}

const BUSINESS_FIELDS = [
  ['name', 'Business name'], ['phone', 'Business phone'], ['website', 'Website'],
  ['website_status', 'Website status'], ['category', 'Business category'],
  ['rating', 'Rating'], ['reviews_count', 'Reviews count'], ['operating_status', 'Operating status'],
  ['address', 'Full address'], ['city', 'City'], ['state', 'State / region'], ['country', 'Country'],
  ['industry', 'Industry'], ['email', 'Business email'],
];
const statusLabel = { OPERATIONAL: 'Operational', CLOSED_TEMPORARILY: 'Temporarily closed', CLOSED_PERMANENTLY: 'Permanently closed', UNKNOWN: 'Unknown' };
function detailValue(key, value) {
  if (value == null || value === '') return 'Unknown';
  if (key === 'website_status') return ({ has_website: 'Website listed', no_website_reported: 'No website reported by Google', listed: 'Website listed', not_listed: 'No website listed', unknown: 'Unknown' })[value] || 'Unknown';
  if (key === 'operating_status') return statusLabel[value] || value;
  if (key === 'reviews_count') return Number(value).toLocaleString();
  if (key === 'rating') return `${Number(value).toFixed(1)} / 5`;
  return String(value);
}
function BusinessDetails({ details }) {
  if (!details) return null;
  return <section aria-label="Business details" className="mt-5">
    <h3 className="font-semibold">Business details</h3>
    <p className="mt-1 text-xs text-muted">CRM-held values appear first. Google Maps values are fetched for this view, shown in the same fields, and never saved or used in outreach automatically.</p>
    <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {BUSINESS_FIELDS.map(([key, label]) => {
        const item = details[key] || {};
        const value = detailValue(key, item.value);
        return <div key={key} className="min-w-0 rounded-xl border border-line bg-ink/[0.025] p-3">
          <dt className="text-xs font-medium text-muted">{label}</dt>
          <dd className="mt-1 break-words text-sm font-semibold">{key === 'website' && item.value ? <a href={item.value} target="_blank" rel="noopener noreferrer" className="text-accent underline">{value}</a> : value}</dd>
          <p className="mt-1 text-[11px] text-muted">{item.source || 'Unavailable'}{item.source === 'Google Maps live' ? ' · read-only' : ''}</p>
          {item.crm_value != null && item.crm_value !== '' && item.live_value != null && item.live_value !== '' && String(item.crm_value) !== String(item.live_value) && <p className="mt-1 break-words text-[11px] text-muted">Google Maps live: {detailValue(key, item.live_value)}</p>}
        </div>;
      })}
    </dl>
  </section>;
}

function IndependentDetailsFields({ form, setForm }) {
  const change = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));
  return <>
    <Field label="Business category (independent source)" value={form.category} onChange={(value) => setForm((current) => ({ ...current, category: value }))} />
    <label><span className="label">Website status (independent source)</span><select className="field" value={form.website_status || ''} onChange={change('website_status')}><option value="">Unknown</option><option value="listed">Website listed</option><option value="not_listed">No website listed</option></select></label>
    <Field label="Rating (independent source)" type="number" min="0" max="5" step="0.1" value={form.rating} onChange={(value) => setForm((current) => ({ ...current, rating: value }))} />
    <Field label="Reviews count (independent source)" type="number" min="0" step="1" value={form.reviews_count} onChange={(value) => setForm((current) => ({ ...current, reviews_count: value }))} />
    <label><span className="label">Operating status (independent source)</span><select className="field" value={form.operating_status || ''} onChange={change('operating_status')}><option value="">Unknown</option><option value="OPERATIONAL">Operational</option><option value="CLOSED_TEMPORARILY">Temporarily closed</option><option value="CLOSED_PERMANENTLY">Permanently closed</option></select></label>
    <Field label="Licensed source for rating, reviews, or status" value={form.metrics_data_source} onChange={(value) => setForm((current) => ({ ...current, metrics_data_source: value }))} required={(form.rating != null && form.rating !== '') || (form.reviews_count != null && form.reviews_count !== '') || !!form.operating_status} maxLength={500} />
  </>;
}

function ConsentFields({ form, setForm }) {
  return <>
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!form.whatsapp_consent} onChange={(e) => setForm({ ...form, whatsapp_consent: e.target.checked, whatsapp_opted_out: e.target.checked ? false : form.whatsapp_opted_out })} /> WhatsApp opt-in recorded</label>
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!form.whatsapp_opted_out} onChange={(e) => setForm({ ...form, whatsapp_opted_out: e.target.checked, whatsapp_consent: e.target.checked ? false : form.whatsapp_consent })} /> Opted out / do not message</label>
    <Field label="How opt-in was obtained" value={form.whatsapp_consent_note} onChange={(v) => setForm({ ...form, whatsapp_consent_note: v })} maxLength={1000} required={!!form.whatsapp_consent} />
    <Field label="Consent date" type="date" value={(form.whatsapp_consent_at || '').slice(0, 10)} onChange={(v) => setForm({ ...form, whatsapp_consent_at: v })} />
    <Field label="Consent source" value={form.whatsapp_consent_source} onChange={(v) => setForm({ ...form, whatsapp_consent_source: v })} placeholder="First-party website form" />
    <Field label="Consent scope / Meta category" value={form.whatsapp_consent_scope} onChange={(v) => setForm({ ...form, whatsapp_consent_scope: v })} placeholder="marketing, utility" />
    <Field label="Consent evidence reference" value={form.whatsapp_consent_evidence} onChange={(v) => setForm({ ...form, whatsapp_consent_evidence: v })} placeholder="Form submission ID or signed record" />
    <p className="text-xs text-muted sm:col-span-2">Cloud API sending requires date, source, evidence and a scope matching the approved Meta template category: marketing, utility, or authentication. A Maps phone number is not opt-in.</p>
  </>;
}

const consentDate = (value) => value ? `${value.slice(0, 10)}T00:00:00Z` : null;

function Empty({ children }) { return <div className="panel px-5 py-12 text-center text-sm text-muted">{children}</div>; }

export default function CRM({ section, recordId, notify, role, username }) {
  const [companies, setCompanies] = useState([]);
  const [contacts, setContacts] = useState([]);
  const [prospects, setProspects] = useState({ total: 0, items: [] });
  const [prospectsLiveLoading, setProspectsLiveLoading] = useState(false);
  const [prospectsLiveError, setProspectsLiveError] = useState('');
  const loadRequest = useRef(0);
  const [deals, setDeals] = useState([]);
  const [stages, setStages] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [team, setTeam] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [selectedCompanyIds, setSelectedCompanyIds] = useState(new Set());
  const [selectedContactIds, setSelectedContactIds] = useState(new Set());
  const [showForm, setShowForm] = useState(false);
  const [companyForm, setCompanyForm] = useState(initialCompany);
  const [contactForm, setContactForm] = useState(initialContact);
  const [dealForm, setDealForm] = useState(initialDeal);
  const [taskForm, setTaskForm] = useState(initialTask);
  const [userForm, setUserForm] = useState({ username: '', password: '', role: 'sales_executive' });
  const [dragId, setDragId] = useState(null);
  const [note, setNote] = useState('');
  const [newStage, setNewStage] = useState('');
  const [stageEdit, setStageEdit] = useState(null);

  const load = useCallback(async () => {
    const requestId = ++loadRequest.current;
    setLoading(true); setError('');
    setProspectsLiveError('');
    setProspectsLiveLoading(false);
    try {
      const needsCompanies = ['companies', 'contacts', 'pipeline', 'tasks'].includes(section);
      const [c, p, d, s, t, prospectsPage, users] = await Promise.all([
        needsCompanies ? api('/api/crm/companies') : null,
        section === 'contacts' ? api('/api/crm/contacts') : null,
        section === 'pipeline' ? api('/api/crm/deals') : null,
        section === 'pipeline' ? api('/api/crm/stages') : null,
        section === 'tasks' ? api('/api/crm/tasks') : null,
        section === 'contacts' ? api('/api/crm/prospects?limit=25') : null,
        section === 'team' && ['owner', 'sales_manager'].includes(role) ? api('/api/crm/users') : null,
      ]);
      if (requestId !== loadRequest.current) return;
      if (c) setCompanies(c);
      if (p) setContacts(p);
      if (d) setDeals(d);
      if (s) setStages(s);
      if (t) setTasks(t);
      if (prospectsPage) {
        setProspects(prospectsPage);
        const firstBatch = Math.min(10, prospectsPage.items.length);
        if (firstBatch && prospectsPage.items.some((item) => item.live_loaded === false)) {
          setProspectsLiveLoading(true);
          void api(`/api/crm/prospects?limit=${firstBatch}&include_live=true`).then((livePage) => {
            if (requestId !== loadRequest.current) return;
            const byId = new Map(livePage.items.map((item) => [item.id, item]));
            setProspects((current) => ({ ...current, items: current.items.map((item) => byId.get(item.id) || item) }));
          }).catch((error) => {
            if (requestId === loadRequest.current) setProspectsLiveError(error.message);
          }).finally(() => {
            if (requestId === loadRequest.current) setProspectsLiveLoading(false);
          });
        }
      }
      if (users) setTeam(users);
    } catch (e) { if (requestId === loadRequest.current) setError(e.message); }
    finally { if (requestId === loadRequest.current) setLoading(false); }
  }, [section, role]);
  useEffect(() => {
    const request = loadRequest;
    void load();
    return () => { ++request.current; };
  }, [load]);
  const loadMoreProspectDetails = async () => {
    const nextOffset = prospects.items.findIndex((item) => item.live_loaded === false);
    if (nextOffset < 0 || prospectsLiveLoading) return;
    const requestId = loadRequest.current;
    setProspectsLiveLoading(true);
    setProspectsLiveError('');
    try {
      const next = await api(`/api/crm/prospects?limit=${Math.min(10, prospects.items.length - nextOffset)}&offset=${nextOffset}&include_live=true`);
      if (requestId !== loadRequest.current) return;
      const byId = new Map(next.items.map((item) => [item.id, item]));
      setProspects((current) => ({ ...current, items: current.items.map((item) => byId.get(item.id) || item) }));
    } catch (error) { if (requestId === loadRequest.current) setProspectsLiveError(error.message); }
    finally { if (requestId === loadRequest.current) setProspectsLiveLoading(false); }
  };
  useEffect(() => { setSelected(null); setShowForm(false); setQuery(''); setSelectedCompanyIds(new Set()); setSelectedContactIds(new Set()); }, [section]);
  useEffect(() => {
    if (!recordId || !['companies', 'contacts'].includes(section)) return;
    let active = true;
    api(`/api/crm/${section}/${Number(recordId)}`).then((row) => {
      if (!active) return;
      setSelected(row);
      if (section === 'companies') setCompanyForm({ ...initialCompany, ...row });
      else setContactForm({ ...initialContact, ...row, company_id: row.company_id || '' });
    }).catch((err) => { if (active) notify(err.message, 'error'); });
    return () => { active = false; };
  }, [section, recordId, notify]);
  useEffect(() => {
    if (section !== 'contacts') return;
    const pendingCompany = store.get('rds_new_contact_company');
    if (pendingCompany) {
      setContactForm({ ...initialContact, company_id: pendingCompany });
      setShowForm(true);
      store.set('rds_new_contact_company', '');
    }
  }, [section]);

  const act = async (action, success) => {
    try { await action(); notify(success); await load(); return true; }
    catch (e) { notify(e.message, 'error'); return false; }
  };
  const selectCompany = async (id) => {
    if (location.hash !== `#companies/${id}`) { location.hash = `companies/${id}`; return; }
    try { const row = await api(`/api/crm/companies/${id}`); setSelected(row); setCompanyForm({ ...initialCompany, ...row }); location.hash = `companies/${id}`; }
    catch (e) { notify(e.message, 'error'); }
  };
  const selectContact = async (id) => {
    if (location.hash !== `#contacts/${id}`) { location.hash = `contacts/${id}`; return; }
    try { const row = await api(`/api/crm/contacts/${id}`); setSelected(row); setContactForm({ ...initialContact, ...row, company_id: row.company_id || '' }); location.hash = `contacts/${id}`; }
    catch (e) { notify(e.message, 'error'); }
  };
  const addNote = async (e, target) => {
    e.preventDefault();
    const ok = await act(() => api('/api/crm/activities', { method: 'POST', body: { detail: note, ...target } }), 'Note added.');
    if (ok) { setNote(''); if (target.contact_id) selectContact(target.contact_id); else selectCompany(target.company_id); }
  };
  const updateCompany = async (e) => {
    e.preventDefault();
    const payload = Object.fromEntries(['name', 'website', 'industry', 'category', 'website_status', 'operating_status', 'metrics_data_source', 'email', 'phone', 'contact_data_source', 'profile_data_source', 'address', 'city', 'state', 'country', 'tags', 'notes'].map((key) => [key, companyForm[key] ?? '']));
    payload.rating = companyForm.rating === '' || companyForm.rating == null ? null : Number(companyForm.rating);
    payload.reviews_count = companyForm.reviews_count === '' || companyForm.reviews_count == null ? null : Number(companyForm.reviews_count);
    if (selected.place_id && !payload.name) delete payload.name;
    const changes = Object.fromEntries(Object.entries(payload).filter(([key, value]) => String(value ?? '') !== String(selected[key] ?? '')));
    if (!Object.keys(changes).length) { notify('No CRM changes to save.'); return; }
    const ok = await act(() => api(`/api/crm/companies/${selected.id}`, { method: 'PATCH', body: changes }), 'Company updated.');
    if (ok) selectCompany(selected.id);
  };
  const createCompany = async (e) => {
    e.preventDefault();
    const payload = { ...companyForm, rating: companyForm.rating === '' ? null : Number(companyForm.rating), reviews_count: companyForm.reviews_count === '' ? null : Number(companyForm.reviews_count) };
    const ok = await act(() => api('/api/crm/companies', { method: 'POST', body: payload }), 'Company created.');
    if (ok) { setCompanyForm(initialCompany); setShowForm(false); }
  };
  const createContact = async (e) => {
    e.preventDefault();
    const payload = { ...contactForm, company_id: contactForm.company_id ? Number(contactForm.company_id) : null, whatsapp_consent_at: consentDate(contactForm.whatsapp_consent_at) };
    const ok = await act(() => api('/api/crm/contacts', { method: 'POST', body: payload }), 'Contact created.');
    if (ok) { setContactForm(initialContact); setShowForm(false); }
  };
  const updateContact = async (e) => {
    e.preventDefault();
    const payload = Object.fromEntries(['first_name', 'last_name', 'job_title', 'email', 'phone', 'whatsapp', 'data_source', 'timezone', 'notes', 'consent', 'whatsapp_consent', 'whatsapp_consent_note', 'whatsapp_consent_source', 'whatsapp_consent_scope', 'whatsapp_consent_evidence', 'whatsapp_opted_out'].map((key) => [key, contactForm[key] ?? '']));
    payload.whatsapp_consent_at = consentDate(contactForm.whatsapp_consent_at);
    if (selected.contact_type === 'business' && !payload.first_name) delete payload.first_name;
    const ok = await act(() => api(`/api/crm/contacts/${selected.id}`, { method: 'PATCH', body: payload }), 'Contact updated.');
    if (ok) selectContact(selected.id);
  };
  const createDeal = async (e) => {
    e.preventDefault();
    const payload = { ...dealForm, company_id: Number(dealForm.company_id), stage_id: Number(dealForm.stage_id), value: Number(dealForm.value || 0) };
    const ok = await act(() => api('/api/crm/deals', { method: 'POST', body: payload }), 'Deal created.');
    if (ok) { setDealForm(initialDeal); setShowForm(false); }
  };
  const createTask = async (e) => {
    e.preventDefault();
    const payload = { ...taskForm, company_id: taskForm.company_id ? Number(taskForm.company_id) : null, due_at: taskForm.due_at ? new Date(taskForm.due_at).toISOString() : null };
    const ok = await act(() => api('/api/crm/tasks', { method: 'POST', body: payload }), 'Task created.');
    if (ok) { setTaskForm(initialTask); setShowForm(false); }
  };
  const createUser = async (e) => {
    e.preventDefault();
    const ok = await act(() => api('/api/crm/users', { method: 'POST', body: userForm }), 'Team member created.');
    if (ok) { setUserForm({ username: '', password: '', role: 'sales_executive' }); setShowForm(false); }
  };
  const moveDeal = async (dealId, stageId) => {
    await act(() => api(`/api/crm/deals/${dealId}/move`, { method: 'POST', body: { stage_id: Number(stageId) } }), 'Deal moved.');
  };

  const canSalesWrite = ['owner', 'sales_manager', 'sales_executive'].includes(role);
  const companyName = (id) => companies.find((c) => c.id === id)?.name || prospects.items.find((p) => p.id === id)?.live_place?.name || `Company #${id}`;
  const filteredCompanies = useMemo(() => companies.filter((c) => [c.name, c.city, c.email, c.tags, c.place_id].some((v) => (v || '').toLowerCase().includes(query.toLowerCase()))), [companies, query]);
  const filteredContacts = useMemo(() => contacts.filter((c) => [c.first_name, c.last_name, c.email, c.phone, companies.find((company) => company.id === c.company_id)?.name].some((v) => (v || '').toLowerCase().includes(query.toLowerCase()))), [contacts, companies, query]);
  const filteredProspects = useMemo(() => prospects.items.filter((p) => !p.contact_id && [p.name, p.live_place?.name, p.live_place?.phone, p.place_id].some((v) => (v || '').toLowerCase().includes(query.toLowerCase()))), [prospects, query]);

  return <>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <PageHeader title={TITLES[section]}>{section === 'companies' ? 'RDS-owned client records. Linked Google listings are identified by Place ID only.' : section === 'pipeline' ? 'Move opportunities across your sales stages.' : section === 'tasks' ? 'Keep follow-ups and next actions on track.' : section === 'team' ? 'Manage internal access and roles.' : 'People connected to your prospects and clients.'}</PageHeader>
      <div className="flex w-full flex-wrap gap-2 sm:w-auto"><button className="btn" onClick={load} disabled={loading} aria-label="Refresh"><RefreshCw size={16} /></button>
        {['companies', 'contacts'].includes(section) && canSalesWrite && <ExportMenu notify={notify} scopes={section === 'companies' ? [
          { label: 'All filtered companies', scope: 'companies', q: query },
          { label: 'Selected companies', scope: 'companies_selected', count: selectedCompanyIds.size, company_ids: [...selectedCompanyIds] },
          { label: 'All CRM contacts', scope: 'contacts' },
        ] : [
          { label: 'All filtered contacts', scope: 'contacts', q: query },
          { label: 'Selected contacts', scope: 'contacts_selected', count: selectedContactIds.size, contact_ids: [...selectedContactIds] },
        ]} />}
        {((section === 'team' && role === 'owner') || (section === 'tasks' && role === 'project_manager') || (section !== 'team' && canSalesWrite)) && <button className="btn btn-primary" onClick={() => { setSelected(null); setShowForm(!showForm); }}><Plus size={16} /> New {({ companies: 'company', contacts: 'contact', pipeline: 'deal', tasks: 'task', team: 'member' })[section]}</button>}
      </div>
    </div>
    {error && <div role="alert" className="panel mb-5 border-accent/40 p-4 text-sm text-accent">{error} <button className="ml-3 underline" onClick={load}>Retry</button></div>}
    {loading && <p className="text-sm text-muted">Loading CRM records…</p>}

    {section === 'companies' && !loading && <>
      {showForm && <form className="panel mb-6 grid gap-4 p-5 sm:grid-cols-2" onSubmit={createCompany}>
        <Field label="Business name (RDS-entered)" value={companyForm.name} onChange={(v) => setCompanyForm({ ...companyForm, name: v })} required />
        <Field label="Website" value={companyForm.website} onChange={(v) => setCompanyForm({ ...companyForm, website: v })} type="url" />
        <Field label="Industry" value={companyForm.industry} onChange={(v) => setCompanyForm({ ...companyForm, industry: v })} />
        <IndependentDetailsFields form={companyForm} setForm={setCompanyForm} />
        <Field label="Email" value={companyForm.email} onChange={(v) => setCompanyForm({ ...companyForm, email: v })} type="email" />
        <Field label="Phone" value={companyForm.phone} onChange={(v) => setCompanyForm({ ...companyForm, phone: v })} />
        <Field label="Independent source and permission basis for contact details" value={companyForm.contact_data_source} onChange={(v) => setCompanyForm({ ...companyForm, contact_data_source: v })} required={!!(companyForm.email || companyForm.phone)} maxLength={500} />
        <Field label="Source of business profile details (not Google Maps)" value={companyForm.profile_data_source} onChange={(v) => setCompanyForm({ ...companyForm, profile_data_source: v })} required={!!(companyForm.category || companyForm.website_status)} maxLength={500} />
        <Field label="City" value={companyForm.city} onChange={(v) => setCompanyForm({ ...companyForm, city: v })} />
        <Field label="State / region" value={companyForm.state} onChange={(v) => setCompanyForm({ ...companyForm, state: v })} />
        <Field label="Country" value={companyForm.country} onChange={(v) => setCompanyForm({ ...companyForm, country: v })} />
        <Field label="Street address" value={companyForm.address} onChange={(v) => setCompanyForm({ ...companyForm, address: v })} />
        <Field label="Tags (comma separated)" value={companyForm.tags} onChange={(v) => setCompanyForm({ ...companyForm, tags: v })} />
        <Field label="Notes" value={companyForm.notes} onChange={(v) => setCompanyForm({ ...companyForm, notes: v })} />
        <button className="btn btn-primary sm:col-span-2">Create company</button>
      </form>}
      {selected ? <div className="space-y-5">
        <button className="text-sm text-accent hover:underline" onClick={() => { setSelected(null); location.hash = 'companies'; }}>← All companies</button>
        <div className="panel p-5"><h2 className="break-words text-xl font-semibold">{selected.name || selected.live_place?.name || 'Unnamed Maps prospect'}</h2><p className="mt-1 break-all text-sm text-muted">{selected.place_id ? `Google Place ID: ${selected.place_id} · ` : ''}Assigned to {selected.assigned_to || 'unassigned'}</p>
          <BusinessDetails details={selected.resolved_details} />
          {selected.place_id && !selected.name && selected.live_place?.name && <p className="mt-3 text-sm text-muted">To personalize outbound messages with this name, add it from an independent source to the CRM profile and record that source.</p>}
          {selected.live_error && <p className="mt-3 text-sm text-muted">Live listing details could not be loaded: {selected.live_error}</p>}
          {canSalesWrite && <details className="mt-5 rounded-xl border border-line p-4"><summary className="cursor-pointer font-medium">Edit independently sourced CRM details</summary><form className="mt-4 grid gap-4 sm:grid-cols-2" onSubmit={updateCompany}>
            {['name', 'website', 'industry', 'email', 'phone', 'address', 'city', 'state', 'country', 'tags', 'notes'].map((key) => <Field key={key} label={key.replace('_', ' ')} value={companyForm[key]} onChange={(v) => setCompanyForm({ ...companyForm, [key]: v })} required={key === 'name' && !selected.place_id} />)}
            <IndependentDetailsFields form={companyForm} setForm={setCompanyForm} />
            <Field label="Independent source and permission basis for contact details" value={companyForm.contact_data_source} onChange={(v) => setCompanyForm({ ...companyForm, contact_data_source: v })} required={!!(companyForm.email || companyForm.phone)} maxLength={500} />
            <Field label="Source of business profile details (not Google Maps)" value={companyForm.profile_data_source} onChange={(v) => setCompanyForm({ ...companyForm, profile_data_source: v })} required={!!(companyForm.category || companyForm.website_status)} maxLength={500} />
            <p className="text-xs text-muted sm:col-span-2">Only enter details obtained independently with permission to retain them. The field cards above already show live Google values; they are read-only and are not copied here. Adding an independently sourced email or phone creates a linked business contact.</p>
            <button className="btn btn-primary sm:col-span-2">Save profile</button>
          </form></details>}
        </div>
        {canSalesWrite && <button className="btn" onClick={() => { store.set('rds_new_contact_company', String(selected.id)); location.hash = 'contacts'; }}>Add a person or contact detail</button>}
        {canSalesWrite && <QuickOutreach key={`company-${selected.id}-${selected.updated_at}`} company={selected} contact={selected.contacts.find((contact) => contact.contact_type === 'business') || (selected.contacts.length === 1 ? selected.contacts[0] : null)} livePlace={selected.live_place} notify={notify} canWrite={canSalesWrite} />}
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="panel p-5"><h3 className="font-semibold">Contacts ({selected.contacts.length})</h3>{selected.contacts.map((c) => <button className="mt-3 block text-left text-sm text-accent hover:underline" key={c.id} onClick={() => { location.hash = `contacts/${c.id}`; }}>{c.contact_type === 'business' ? 'Business contact' : `${c.first_name} ${c.last_name}`} <span className="text-muted">{c.email || c.phone}</span></button>)}</div>
          <div className="panel p-5"><h3 className="font-semibold">Deals ({selected.deals.length})</h3>{selected.deals.map((d) => <p className="mt-3 text-sm" key={d.id}>{d.title} · {money(d.value, d.currency)}</p>)}</div>
          <div className="panel p-5"><h3 className="font-semibold">Tasks ({selected.tasks.length})</h3>{selected.tasks.map((t) => <p className="mt-3 text-sm" key={t.id}>{t.completed ? '✓ ' : ''}{t.title} <span className="text-muted">{date(t.due_at)}</span></p>)}</div>
          <div className="panel p-5"><h3 className="font-semibold">Activity</h3>{selected.activities.map((a) => <p className="mt-3 text-sm" key={a.id}>{a.action.replace('.', ' ')} · {a.detail} <span className="text-xs text-muted">{date(a.created_at)}</span></p>)}{canSalesWrite && <form className="mt-4 flex gap-2" onSubmit={(e) => addNote(e, { company_id: selected.id })}><input className="field" placeholder="Add an internal note" value={note} onChange={(e) => setNote(e.target.value)} required maxLength={5000} /><button className="btn btn-primary">Add</button></form>}</div>
        </div>
      </div> : <>
        <input className="field mb-4 max-w-sm" placeholder="Search companies" aria-label="Search companies" value={query} onChange={(e) => setQuery(e.target.value)} />
        {filteredCompanies.length ? <div className="panel divide-y divide-line overflow-hidden">{filteredCompanies.map((c) => <div key={c.id} className="flex items-center gap-2 px-4 hover:bg-ink/[0.04]"><input type="checkbox" className="h-5 w-5 shrink-0" aria-label={`Select ${c.name || `company ${c.id}`}`} checked={selectedCompanyIds.has(c.id)} onChange={(e) => setSelectedCompanyIds((current) => { const next = new Set(current); if (e.target.checked) next.add(c.id); else next.delete(c.id); return next; })} /><button className="flex min-w-0 flex-1 items-center justify-between gap-3 py-4 text-left text-sm" onClick={() => { setCompanyForm({ ...initialCompany, ...c, name: c.name || '' }); selectCompany(c.id); }}><span><span className="font-semibold">{c.name || 'Unnamed Maps prospect'}</span><span className="ml-2 text-muted">{c.city || c.place_id || 'Manual record'}</span></span><ArrowRight size={16} /></button></div>)}</div> : <Empty>No companies yet. Add one manually or send a Maps lead to CRM.</Empty>}
      </>}
    </>}

    {section === 'contacts' && !loading && <>
      {showForm && <form className="panel mb-6 grid gap-4 p-5 sm:grid-cols-2" onSubmit={createContact}>
        {['first_name', 'last_name', 'job_title', 'email', 'phone', 'whatsapp'].map((key) => <Field key={key} label={key.replace('_', ' ')} value={contactForm[key]} onChange={(v) => setContactForm({ ...contactForm, [key]: v })} type={key === 'email' ? 'email' : 'text'} required={key === 'first_name'} />)}
        <Field label="Independent source of contact details" value={contactForm.data_source} onChange={(v) => setContactForm({ ...contactForm, data_source: v })} maxLength={500} />
        <label><span className="label">Company</span><select className="field" value={contactForm.company_id} onChange={(e) => setContactForm({ ...contactForm, company_id: e.target.value })}><option value="">No company</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name || `Prospect #${c.id}`}</option>)}</select></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={contactForm.consent} onChange={(e) => setContactForm({ ...contactForm, consent: e.target.checked })} /> Email outreach consent recorded</label>
        <ConsentFields form={contactForm} setForm={setContactForm} />
        <button className="btn btn-primary sm:col-span-2">Create contact</button>
      </form>}
      {selected ? <div className="space-y-5"><button className="text-sm text-accent hover:underline" onClick={() => { setSelected(null); location.hash = 'contacts'; }}>← All contacts</button>
        <div className="panel p-5"><h2 className="text-xl font-semibold">{selected.contact_type === 'business' ? (selected.company?.name || selected.live_place?.name || 'Business contact') : `${selected.first_name} ${selected.last_name}`}</h2><p className="mt-1 text-sm text-muted">{selected.contact_type === 'business' ? 'Business-level contact' : selected.job_title || 'Person'}{selected.company ? ` · ${selected.company.name || selected.live_place?.name || 'Linked company'}` : ''}</p><div className="mt-3 flex flex-wrap gap-4 text-sm">{selected.email && <a href={`mailto:${selected.email}`} className="text-accent hover:underline">{selected.email}</a>}{selected.phone && <a href={`tel:${selected.phone}`} className="text-accent hover:underline">{selected.phone}</a>}<span className="text-muted">Outreach consent: {selected.consent ? 'yes' : 'not recorded'}</span></div><p className="mt-2 text-xs text-muted">{selected.company?.website || selected.live_place?.website || 'No website recorded'} · {selected.company?.city || selected.live_place?.address || 'Location unavailable'} · {selected.company?.source || 'Manual source'} · {selected.company?.stage || 'New Lead'}</p>{selected.live_place && <p className="mt-1 text-xs text-muted">Live listing details provided by Google Maps.</p>}
          {canSalesWrite && <form className="mt-5 grid gap-4 sm:grid-cols-2" onSubmit={updateContact}>{['first_name', 'last_name', 'job_title', 'email', 'phone', 'whatsapp', 'data_source', 'timezone', 'notes'].map((key) => <Field key={key} label={key === 'data_source' ? 'Independent source of contact details' : key.replace('_', ' ')} value={contactForm[key] || ''} onChange={(v) => setContactForm({ ...contactForm, [key]: v })} required={key === 'first_name' && selected.contact_type !== 'business'} />)}<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!contactForm.consent} onChange={(e) => setContactForm({ ...contactForm, consent: e.target.checked })} /> Email outreach consent recorded</label><ConsentFields form={contactForm} setForm={setContactForm} /><button className="btn btn-primary sm:col-span-2">Save contact</button></form>}
        </div>
        {canSalesWrite && <QuickOutreach key={`contact-${selected.id}`} contact={selected} company={selected.company} livePlace={selected.live_place} notify={notify} canWrite={canSalesWrite} />}
        <div className="grid gap-5 lg:grid-cols-2"><div className="panel p-5"><h3 className="font-semibold">Opportunities</h3>{selected.deals.map((d) => <p className="mt-3 text-sm" key={d.id}>{d.title} · {money(d.value, d.currency)}</p>)}</div><div className="panel p-5"><h3 className="font-semibold">Activity & notes</h3>{selected.activities.map((a) => <p className="mt-3 text-sm" key={a.id}>{a.action.replace('.', ' ')} · {a.detail}</p>)}{canSalesWrite && <form className="mt-4 flex gap-2" onSubmit={(e) => addNote(e, { contact_id: selected.id })}><input className="field" placeholder="Add an internal note" value={note} onChange={(e) => setNote(e.target.value)} required maxLength={5000} /><button className="btn btn-primary">Add</button></form>}</div></div>
      </div> : <><input className="field mb-4 max-w-sm" placeholder="Search contacts and businesses" aria-label="Search contacts and businesses" value={query} onChange={(e) => setQuery(e.target.value)} />
      {(filteredContacts.length || filteredProspects.length) ? <div className="panel divide-y divide-line">
        {filteredContacts.map((c) => <div key={`contact-${c.id}`} className="flex items-center gap-2 px-4 hover:bg-ink/[0.04]"><input type="checkbox" className="h-5 w-5 shrink-0" aria-label={`Select contact ${c.first_name || c.email || c.id}`} checked={selectedContactIds.has(c.id)} onChange={(e) => setSelectedContactIds((current) => { const next = new Set(current); if (e.target.checked) next.add(c.id); else next.delete(c.id); return next; })} /><button className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-3 py-4 text-left text-sm" onClick={() => selectContact(c.id)}><div><p className="font-semibold">{c.contact_type === 'business' ? companyName(c.company_id) : `${c.first_name} ${c.last_name}`}</p><p className="text-muted">{c.contact_type === 'business' ? 'Business contact' : 'Person'} · {c.email || c.phone || 'No direct contact details'} {c.company_id ? `· ${companyName(c.company_id)}` : ''}</p><p className="mt-1 text-xs text-muted">{companies.find((company) => company.id === c.company_id)?.website || 'No website'} · {companies.find((company) => company.id === c.company_id)?.city || 'Location unavailable'} · Last contacted {date(c.last_contacted_at)}</p></div><span className="text-accent">Quick Gmail / WhatsApp →</span></button></div>)}
        {filteredProspects.map((p) => <button key={`prospect-${p.id}`} className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-4 text-left text-sm hover:bg-ink/[0.04]" onClick={() => { location.hash = `companies/${p.id}`; }}><div><p className="font-semibold">{p.name || p.live_place?.name || `Google prospect #${p.id}`}</p><p className="text-muted">Company / saved lead · {p.live_place?.phone || 'No phone listed'} · {p.live_place?.website || 'No website listed'}</p><p className="mt-1 text-xs text-muted">{p.live_place?.address || 'Location unavailable'} · {p.source} · {p.stage}</p></div><span className="text-accent">Open profile / add contact →</span></button>)}
      </div> : <Empty>No contacts or saved business prospects yet.</Empty>}
      {prospects.items.length > 0 && <p className="mt-3 text-xs text-muted">Live business listing details provided by Google Maps. Only Place IDs and independently entered CRM details are stored.</p>}
      {prospects.items.some((item) => item.live_loaded === false) && <button className="btn mt-3" disabled={prospectsLiveLoading} onClick={loadMoreProspectDetails}>{prospectsLiveLoading ? 'Loading live details…' : 'Load more live prospect details'}</button>}
      {prospectsLiveError && <p role="alert" className="mt-2 text-sm text-accent">Live details unavailable: {prospectsLiveError}</p>}
      {prospects.items.length < prospects.total && <button className="btn mt-4" onClick={async () => { try { const next = await api(`/api/crm/prospects?limit=25&offset=${prospects.items.length}`); setProspects((current) => ({ total: next.total, items: [...current.items, ...next.items] })); } catch (err) { notify(err.message, 'error'); } }}>Load more saved businesses</button>}</>}
    </>}

    {section === 'pipeline' && !loading && <>
      {role === 'owner' && <div className="panel mb-6 p-4"><details><summary className="cursor-pointer text-sm font-semibold">Manage pipeline stages</summary><div className="mt-4 flex flex-wrap gap-3"><form className="flex w-full flex-wrap gap-2 sm:w-auto" onSubmit={async (e) => { e.preventDefault(); const ok = await act(() => api('/api/crm/stages', { method: 'POST', body: { name: newStage, position: stages.length } }), 'Stage added.'); if (ok) setNewStage(''); }}><input className="field min-w-0 flex-1 sm:w-44" placeholder="New stage name" value={newStage} onChange={(e) => setNewStage(e.target.value)} required maxLength={80} /><button className="btn btn-primary">Add stage</button></form><select className="field w-full sm:max-w-44" value={stageEdit?.id || ''} onChange={(e) => { const row = stages.find((s) => s.id === Number(e.target.value)); setStageEdit(row ? { ...row } : null); }}><option value="">Edit a stage</option>{stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>{stageEdit && <form className="flex w-full flex-wrap gap-2 sm:w-auto" onSubmit={async (e) => { e.preventDefault(); const ok = await act(() => api(`/api/crm/stages/${stageEdit.id}`, { method: 'PATCH', body: { name: stageEdit.name, position: Number(stageEdit.position) } }), 'Stage updated.'); if (ok) setStageEdit(null); }}><input className="field min-w-0 flex-1 sm:w-40" aria-label="Stage name" value={stageEdit.name} onChange={(e) => setStageEdit({ ...stageEdit, name: e.target.value })} required /><input className="field w-20" aria-label="Stage position" type="number" min="0" value={stageEdit.position} onChange={(e) => setStageEdit({ ...stageEdit, position: e.target.value })} required /><button className="btn">Save stage</button></form>}</div></details></div>}
      {showForm && <form className="panel mb-6 grid gap-4 p-5 sm:grid-cols-2" onSubmit={createDeal}>
        <Field label="Opportunity title" value={dealForm.title} onChange={(v) => setDealForm({ ...dealForm, title: v })} required />
        <label><span className="label">Company</span><select className="field" required value={dealForm.company_id} onChange={(e) => setDealForm({ ...dealForm, company_id: e.target.value })}><option value="">Select company</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name || `Prospect #${c.id}`}</option>)}</select></label>
        <label><span className="label">Stage</span><select className="field" required value={dealForm.stage_id} onChange={(e) => setDealForm({ ...dealForm, stage_id: e.target.value })}><option value="">Select stage</option>{stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <Field label="Expected value (INR)" value={dealForm.value} onChange={(v) => setDealForm({ ...dealForm, value: v })} type="number" min="0" />
        <Field label="Service" value={dealForm.service} onChange={(v) => setDealForm({ ...dealForm, service: v })} />
        <Field label="Next action" value={dealForm.next_action} onChange={(v) => setDealForm({ ...dealForm, next_action: v })} />
        <button className="btn btn-primary sm:col-span-2">Create deal</button>
      </form>}
      <div className="overflow-x-auto pb-4"><div className="flex min-w-max gap-3">{stages.map((s) => <section key={s.id} className="w-64 shrink-0 rounded-xl border border-line bg-ink/[0.025] p-3" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (dragId) moveDeal(dragId, s.id); setDragId(null); }}>
        <div className="mb-3 flex items-center justify-between text-sm font-semibold"><span>{s.name}</span><span className="rounded-full bg-surface px-2 py-0.5 text-xs text-muted">{deals.filter((d) => d.stage_id === s.id).length}</span></div>
        <div className="space-y-2">{deals.filter((d) => d.stage_id === s.id).map((d) => <article key={d.id} draggable={canSalesWrite} onDragStart={() => setDragId(d.id)} className="panel p-3 text-sm shadow-sm"><p className="font-semibold">{d.title}</p><p className="mt-1 text-muted">{companyName(d.company_id)}</p><p className="mt-2 font-medium text-accent">{money(d.value, d.currency)}</p><p className="mt-1 text-xs text-muted">{d.next_action || d.service || 'No next action'}</p>{canSalesWrite && <select className="field mt-3 h-8 text-xs" aria-label={`Move ${d.title} to stage`} value={d.stage_id} onChange={(e) => moveDeal(d.id, e.target.value)}>{stages.map((stage) => <option key={stage.id} value={stage.id}>{stage.name}</option>)}</select>}</article>)}</div>
      </section>)}</div></div>
    </>}

    {section === 'tasks' && !loading && <>
      {showForm && <form className="panel mb-6 grid gap-4 p-5 sm:grid-cols-2" onSubmit={createTask}>
        <Field label="Task title" value={taskForm.title} onChange={(v) => setTaskForm({ ...taskForm, title: v })} required />
        <label><span className="label">Company</span><select className="field" value={taskForm.company_id} onChange={(e) => setTaskForm({ ...taskForm, company_id: e.target.value })}><option value="">No company</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name || `Prospect #${c.id}`}</option>)}</select></label>
        <Field label="Due date and time" value={taskForm.due_at} onChange={(v) => setTaskForm({ ...taskForm, due_at: v })} type="datetime-local" />
        <label><span className="label">Priority</span><select className="field" value={taskForm.priority} onChange={(e) => setTaskForm({ ...taskForm, priority: e.target.value })}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option></select></label>
        <button className="btn btn-primary sm:col-span-2">Create task</button>
      </form>}
      {tasks.length ? <div className="panel divide-y divide-line">{tasks.map((t) => <div key={t.id} className="flex items-center gap-3 px-5 py-4 text-sm"><button className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border ${t.completed ? 'border-accent bg-accent text-on-accent' : 'border-line'}`} aria-label={`${t.completed ? 'Reopen' : 'Complete'} ${t.title}`} onClick={() => act(() => api(`/api/crm/tasks/${t.id}`, { method: 'PATCH', body: { completed: !t.completed } }), t.completed ? 'Task reopened.' : 'Task completed.')}><Check size={16} /></button><div className="min-w-0 flex-1"><p className={t.completed ? 'text-muted line-through' : 'font-semibold'}>{t.title}</p><p className="text-xs text-muted">{t.company_id ? `${companyName(t.company_id)} · ` : ''}{t.assigned_to || username} · Due {date(t.due_at)}</p></div><span className="text-xs capitalize text-muted">{t.priority}</span></div>)}</div> : <Empty>No tasks yet. Create a follow-up to get started.</Empty>}
    </>}

    {section === 'team' && !loading && <>
      {role === 'owner' && showForm && <form className="panel mb-6 grid gap-4 p-5 sm:grid-cols-3" onSubmit={createUser}>
        <Field label="Username" value={userForm.username} onChange={(v) => setUserForm({ ...userForm, username: v })} required minLength={3} />
        <Field label="Temporary password" value={userForm.password} onChange={(v) => setUserForm({ ...userForm, password: v })} type="password" required minLength={12} />
        <label><span className="label">Role</span><select className="field" value={userForm.role} onChange={(e) => setUserForm({ ...userForm, role: e.target.value })}><option value="sales_manager">Sales manager</option><option value="sales_executive">Sales executive</option><option value="project_manager">Project manager</option><option value="finance">Finance</option></select></label>
        <button className="btn btn-primary sm:col-span-3">Create team member</button>
      </form>}
      {['owner', 'sales_manager'].includes(role) ? <div className="panel divide-y divide-line">{team.map((u) => <div key={u.username} className="flex items-center justify-between gap-3 px-5 py-4 text-sm"><span className="font-semibold">{u.username}</span><span className="text-muted">{u.role.replace('_', ' ')} · {u.active ? 'Active' : 'Disabled'}</span>{role === 'owner' && u.role !== 'owner' && <button className="btn h-8" onClick={() => act(() => api(`/api/crm/users/${u.id}`, { method: 'PATCH', body: { active: !u.active } }), u.active ? 'User disabled.' : 'User enabled.')}>{u.active ? 'Disable' : 'Enable'}</button>}</div>)}</div> : <Empty>Team management is limited to managers and the owner.</Empty>}
    </>}
  </>;
}
