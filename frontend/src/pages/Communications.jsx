import { useCallback, useEffect, useState } from 'react';
import { ExternalLink, Mail, Send } from 'lucide-react';
import { api, store } from '../api';
import PageHeader from '../components/PageHeader';

const emptyTemplate = { name: '', category: 'outreach', channel: 'email', subject: '', body: '' };

export default function Communications({ notify, role }) {
  const [status, setStatus] = useState(null);
  const [templates, setTemplates] = useState([]);
  const [contacts, setContacts] = useState([]);
  const [companies, setCompanies] = useState([]);
  const [deals, setDeals] = useState([]);
  const [history, setHistory] = useState([]);
  const [waHistory, setWaHistory] = useState([]);
  const [manualHistory, setManualHistory] = useState([]);
  const [contactId, setContactId] = useState(store.get('rds_compose_contact') || '');
  const [companyId, setCompanyId] = useState(store.get('rds_compose_company') || '');
  const [templateId, setTemplateId] = useState('');
  const [dealId, setDealId] = useState('');
  const [serviceName, setServiceName] = useState('');
  const [meetingDate, setMeetingDate] = useState('');
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [mobilePane, setMobilePane] = useState('compose');

  const load = useCallback(async () => {
    try {
      const [s, t, c, co, d, h, wh, manual] = await Promise.all([
        api('/api/crm/gmail/status'), api('/api/crm/templates'), api('/api/crm/contacts'), api('/api/crm/companies'), api('/api/crm/deals'), api('/api/crm/emails'), api('/api/crm/whatsapp/messages'), api('/api/crm/engagements?limit=200'),
      ]);
      setStatus(s); setTemplates(t); setContacts(c); setCompanies(co); setDeals(d); setHistory(h); setWaHistory(wh); setManualHistory(manual); setError('');
    } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const selected = contacts.find((c) => c.id === Number(contactId));
  const company = companies.find((c) => c.id === selected?.company_id);
  const relatedDeals = deals.filter((d) => d.company_id === selected?.company_id);
  const matches = (item) => contactId ? item.contact_id === Number(contactId) : !companyId || item.company_id === Number(companyId);
  const visibleHistory = history.filter(matches);
  const visibleWhatsApp = waHistory.filter(matches);
  const visibleManual = manualHistory.filter(matches);
  const classify = async (messageId, classification) => { try { await api(`/api/crm/whatsapp/messages/${messageId}/classification`, { method: 'PATCH', body: { classification } }); notify('Classification updated.'); load(); } catch (e) { notify(e.message, 'error'); } };
  const associate = async (messageId) => { const id = prompt('Enter the verified CRM contact ID for this WhatsApp number:'); if (!id) return; try { await api(`/api/crm/whatsapp/messages/${messageId}/associate`, { method: 'POST', body: { contact_id: Number(id) } }); notify('Conversation linked after phone match.'); load(); } catch (e) { notify(e.message, 'error'); } };

  const connect = async () => {
    try {
      const data = await api('/api/crm/gmail/start');
      window.location.assign(data.authorization_url);
    } catch (e) { notify(e.message, 'error'); }
  };
  const disconnect = async () => {
    if (!confirm('Disconnect Gmail? Already sent CRM history will remain.')) return;
    try { await api('/api/crm/gmail/disconnect', { method: 'POST' }); notify('Gmail disconnected.'); load(); }
    catch (e) { notify(e.message, 'error'); }
  };
  const preview = async () => {
    if (!contactId || !templateId) return;
    setBusy(true);
    try {
      const r = await api('/api/crm/templates/preview', { method: 'POST', body: { contact_id: Number(contactId), template_id: Number(templateId), deal_id: dealId ? Number(dealId) : null, service_name: serviceName, meeting_date: meetingDate } });
      setSubject(r.subject); setBody(r.body); notify('Template personalized. Review and edit before sending.');
    } catch (e) { notify(e.message, 'error'); }
    finally { setBusy(false); }
  };
  const send = async (e) => {
    e.preventDefault();
    if (!selected?.consent) return notify('Record contact outreach consent first.', 'error');
    if (!confirm(`Send this email from ${status?.email} to ${selected.email}?`)) return;
    setBusy(true);
    try {
      await api('/api/crm/emails/send', { method: 'POST', body: { contact_id: Number(contactId), template_id: templateId ? Number(templateId) : null, deal_id: dealId ? Number(dealId) : null, subject, body } });
      notify('Email sent through Gmail.'); setSubject(''); setBody(''); await load();
    } catch (err) { notify(err.message, 'error'); await load(); }
    finally { setBusy(false); }
  };

  return <>
    <PageHeader title="Communications">Compose one-to-one Gmail messages and review provider-synchronized and manually confirmed activity.</PageHeader>
    {error && <div role="alert" className="panel mb-5 border-accent/40 p-4 text-sm text-accent">{error}<button className="ml-3 underline" onClick={load}>Retry</button></div>}
    <div className="panel mb-7 flex flex-wrap items-center justify-between gap-4 p-5"><div><p className="font-semibold">Gmail connection</p><p className="mt-1 text-sm text-muted">{status?.connected ? `Authorization stored for ${status.email}` : status?.configured ? 'Not connected' : 'OAuth credentials not configured on the backend'}</p><p className="mt-1 text-xs text-muted">Send-only scope. Access is rechecked when sending; incoming replies and full mailbox synchronization are not enabled.</p></div>{role === 'owner' && <button className="btn" onClick={status?.connected ? disconnect : connect}>{status?.connected ? 'Disconnect' : 'Connect Gmail'}</button>}</div>
    <label className="mb-5 block max-w-md"><span className="label">View history for business</span><select className="field" value={companyId} onChange={(e) => { setCompanyId(e.target.value); setContactId(''); store.set('rds_compose_company', e.target.value); store.set('rds_compose_contact', ''); }}><option value="">All accessible businesses</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name || `Business #${c.id}`}</option>)}</select></label>
    <div className="mb-4 grid grid-cols-2 gap-2 lg:hidden" role="tablist" aria-label="Communications view">
      <button type="button" role="tab" aria-selected={mobilePane === 'compose'} className={`btn ${mobilePane === 'compose' ? 'btn-primary' : ''}`} onClick={() => setMobilePane('compose')}>Compose</button>
      <button type="button" role="tab" aria-selected={mobilePane === 'history'} className={`btn ${mobilePane === 'history' ? 'btn-primary' : ''}`} onClick={() => setMobilePane('history')}>History</button>
    </div>
    <div className="grid min-w-0 gap-7 lg:grid-cols-[minmax(0,1fr)_minmax(280px,360px)]">
      <section className={`panel min-w-0 p-4 sm:p-5 ${mobilePane === 'compose' ? '' : 'hidden lg:block'}`}><h2 className="mb-5 flex items-center gap-2 font-semibold"><Mail size={18} /> Compose email</h2>
        <div className="grid gap-4 sm:grid-cols-2"><label><span className="label">Contact</span><select className="field" value={contactId} onChange={(e) => { setContactId(e.target.value); store.set('rds_compose_contact', e.target.value); setCompanyId(''); store.set('rds_compose_company', ''); setDealId(''); }}><option value="">Select contact</option>{contacts.map((c) => <option key={c.id} value={c.id}>{c.first_name || 'Business contact'} {c.last_name} · {c.email || 'No email'}</option>)}</select></label><label><span className="label">Template</span><select className="field" value={templateId} onChange={(e) => setTemplateId(e.target.value)}><option value="">Write manually</option>{templates.filter((t) => t.channel === 'email').map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label></div>
        {selected && <div className="mt-3 text-sm text-muted">{company?.name || 'No company name'} · {selected.consent ? 'Outreach consent recorded' : 'No outreach consent recorded'} <a className="ml-3 inline-flex items-center gap-1 text-accent hover:underline" href={`#contacts/${selected.id}`}>Open personalized outreach <ExternalLink size={13} /></a></div>}
        <div className="mt-5 grid gap-4 sm:grid-cols-2"><label><span className="label">Related deal (optional)</span><select className="field" value={dealId} onChange={(e) => setDealId(e.target.value)}><option value="">No deal</option>{relatedDeals.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}</select></label><label><span className="label">Service name for templates</span><input className="field" value={serviceName} onChange={(e) => setServiceName(e.target.value)} placeholder="Website development" /></label><label><span className="label">Meeting date for templates</span><input className="field" value={meetingDate} onChange={(e) => setMeetingDate(e.target.value)} placeholder="Tuesday at 3:00 PM" /></label>{templateId && <button className="btn self-end" type="button" onClick={preview} disabled={!contactId || busy}>Preview personalized template</button>}</div>
        <form className="mt-5 space-y-4" onSubmit={send}><label className="block"><span className="label">Subject</span><input className="field" value={subject} onChange={(e) => setSubject(e.target.value)} required maxLength={255} /></label><label className="block"><span className="label">Message</span><textarea className="field h-64 resize-y py-3" value={body} onChange={(e) => setBody(e.target.value)} required maxLength={10000} /></label><button className="btn btn-primary" disabled={busy || !status?.connected || !selected?.email || !selected?.consent}><Send size={16} /> Send through Gmail</button><p className="text-xs text-muted">Review the message before sending. RDS CRM limits sending to 20 emails per hour. Sent status is recorded only after Gmail confirms the API request.</p></form>
      </section>
      <section className={`min-w-0 ${mobilePane === 'history' ? '' : 'hidden lg:block'}`}><h2 className="mb-3 font-semibold">CRM email history</h2>{visibleHistory.length ? <div className="panel divide-y divide-line">{visibleHistory.map((m) => <div key={m.id} className="p-4 text-sm"><div className="flex flex-wrap justify-between gap-2"><span className="min-w-0 break-words font-semibold">{m.subject}</span><span className="text-xs capitalize text-muted">{m.status}</span></div><p className="mt-1 break-all text-muted">To {m.recipient}</p><p className="mt-1 text-xs text-muted">{new Date(m.sent_at).toLocaleString()}</p></div>)}</div> : <div className="panel p-6 text-sm text-muted">No CRM emails recorded yet.</div>}</section>
    </div>
    <section className={`mt-7 min-w-0 ${mobilePane === 'history' ? '' : 'hidden lg:block'}`}><h2 className="mb-3 font-semibold">WhatsApp conversation history</h2><p className="mb-3 text-xs text-muted">Submitted is not delivered. Delivered and read appear only after Meta webhooks. Classifications are suggestions and can be corrected.</p>{visibleWhatsApp.length ? <div className="panel divide-y divide-line">{visibleWhatsApp.map((m) => <div key={m.id} className="flex min-w-0 flex-wrap items-start justify-between gap-3 p-4 text-sm"><div className="min-w-0 flex-1"><p className="break-all font-medium">{m.direction === 'inbound' ? 'Inbound' : 'Outbound'} · {m.phone} · {m.status}</p><p className="mt-1 whitespace-pre-line break-words text-muted">{m.body || m.template_name || m.message_type}</p><p className="mt-1 text-xs text-muted">{new Date(m.created_at).toLocaleString()} · {m.contact_id ? `Contact #${m.contact_id}` : 'Unmatched sender'}</p></div>{m.direction === 'inbound' && <div className="flex w-full flex-wrap gap-2 sm:w-auto"><select className="field sm:w-auto" aria-label="Reply classification" value={m.classification} onChange={(e) => classify(m.id, e.target.value)}>{[['unclear', 'Unclear'], ['interested', 'Interested'], ['not_interested', 'Not interested'], ['requesting_pricing', 'Pricing'], ['requesting_meeting', 'Meeting'], ['needs_information', 'Needs information'], ['opted_out', 'Opted out']].map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>{!m.contact_id && ['owner', 'sales_manager'].includes(role) && <button className="btn" onClick={() => associate(m.id)}>Match contact</button>}</div>}</div>)}</div> : <div className="panel p-6 text-sm text-muted">No WhatsApp provider messages recorded.</div>}</section>
    <section className={`mt-7 min-w-0 ${mobilePane === 'history' ? '' : 'hidden lg:block'}`}><h2 className="mb-3 font-semibold">Manual calls, proposals & conversations</h2><p className="mb-3 text-xs text-muted">These records were entered by a CRM user, not verified by Gmail, Meta, or a calling provider. Corrections retain the original event.</p>{visibleManual.length ? <div className="panel divide-y divide-line">{visibleManual.map((m) => <article key={m.id} className="p-4 text-sm"><div className="flex flex-wrap items-center justify-between gap-2"><p className="font-semibold">{m.action.replaceAll('_', ' ')} · {m.status === 'withdrawn' ? 'Corrected' : 'Manually confirmed'}</p><span className="text-xs text-muted">{new Date(m.occurred_at).toLocaleString()}</span></div><p className="mt-1 text-muted">{m.channel} · {companies.find((c) => c.id === m.company_id)?.name || `Business #${m.company_id}`} · {m.actor}</p>{m.summary && <p className="mt-2 whitespace-pre-line break-words">{m.summary}</p>}{m.outcome && <p className="mt-1">Outcome: {m.outcome}</p>}{m.notes && <p className="mt-1 whitespace-pre-line break-words text-muted">{m.notes}</p>}{m.message_text && <p className="mt-1 whitespace-pre-line break-words text-muted">Message/template: {m.message_text}</p>}{m.next_action && <p className="mt-1 text-muted">Next: {m.next_action}</p>}{m.follow_up_at && <p className="mt-1 text-muted">Follow-up: {new Date(m.follow_up_at).toLocaleString()}</p>}{m.reason && <p className="mt-1 text-muted">Correction reason: {m.reason}</p>}</article>)}</div> : <div className="panel p-6 text-sm text-muted">No manual engagements recorded.</div>}</section>
  </>;
}

export function TemplateLibrary({ notify, role }) {
  const [templates, setTemplates] = useState([]);
  const [contacts, setContacts] = useState([]);
  const [companies, setCompanies] = useState([]);
  const [form, setForm] = useState(emptyTemplate);
  const [editing, setEditing] = useState(null);
  const [previewTarget, setPreviewTarget] = useState('');
  const [previewResult, setPreviewResult] = useState(null);
  const [error, setError] = useState('');
  const load = useCallback(async () => { try { const [t, c, co] = await Promise.all([api('/api/crm/templates'), api('/api/crm/contacts'), api('/api/crm/companies')]); setTemplates(t); setContacts(c); setCompanies(co); setError(''); } catch (e) { setError(e.message); } }, []);
  useEffect(() => { void load(); }, [load]);
  const canManage = ['owner', 'sales_manager'].includes(role);
  const save = async (e) => { e.preventDefault(); try { await api(editing ? `/api/crm/templates/${editing}` : '/api/crm/templates', { method: editing ? 'PATCH' : 'POST', body: form }); notify(editing ? 'Template updated.' : 'Template created.'); setEditing(null); setForm(emptyTemplate); load(); } catch (err) { notify(err.message, 'error'); } };
  const duplicate = async (id) => { try { await api(`/api/crm/templates/${id}/duplicate`, { method: 'POST' }); notify('Template duplicated.'); load(); } catch (e) { notify(e.message, 'error'); } };
  const remove = async (id) => { if (!confirm('Delete this template? Sent email history remains.')) return; try { await api(`/api/crm/templates/${id}`, { method: 'DELETE' }); notify('Template deleted.'); load(); } catch (e) { notify(e.message, 'error'); } };
  const preview = async (template) => {
    if (!previewTarget) return notify('Select a real CRM contact or business to preview.', 'error');
    const [kind, id] = previewTarget.split(':');
    try { setPreviewResult(await api('/api/crm/templates/preview', { method: 'POST', body: { template_id: template.id, [kind === 'contact' ? 'contact_id' : 'company_id']: Number(id) } })); }
    catch (err) { notify(err.message, 'error'); }
  };
  return <><PageHeader title="Message templates">Persistent email and WhatsApp drafts. Preview uses a real CRM record and never sends a message.</PageHeader>{error && <div role="alert" className="panel mb-5 border-accent/40 p-4 text-sm text-accent">{error}</div>}
    {canManage && <form className="panel mb-7 grid gap-4 p-5 sm:grid-cols-2" onSubmit={save}>
      <h2 className="font-semibold sm:col-span-2">{editing ? 'Edit template' : 'New template'}</h2>
      <label><span className="label">Name</span><input className="field" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={150} /></label>
      <label><span className="label">Channel</span><select className="field" value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value, subject: e.target.value === 'whatsapp' ? '' : form.subject })}><option value="email">Email</option><option value="whatsapp">WhatsApp</option></select></label>
      <label><span className="label">Category</span><input className="field" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} maxLength={80} /></label>
      {form.channel === 'email' && <label><span className="label">Subject</span><input className="field" value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} required maxLength={255} /></label>}
      <label className="sm:col-span-2"><span className="label">Message body</span><textarea className="field h-40 py-3" value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} required maxLength={10000} /></label>
      <p className="text-xs text-muted sm:col-span-2">Available: {'{{contact.first_name}}'}, {'{{contact.last_name}}'}, {'{{contact.full_name}}'}, {'{{company.name}}'}, {'{{company.website}}'}, {'{{company.industry}}'}, {'{{company.city}}'}, {'{{service.name}}'}, {'{{deal.name}}'}, {'{{sender.name}}'}, {'{{sender.company}}'}, {'{{sender.email}}'}, {'{{sender.phone}}'}, {'{{sender.website}}'}, {'{{sender.signature}}'}, {'{{meeting.date}}'}</p>
      <div className="flex gap-2 sm:col-span-2"><button className="btn btn-primary">{editing ? 'Save changes' : 'Create template'}</button>{editing && <button type="button" className="btn" onClick={() => { setEditing(null); setForm(emptyTemplate); }}>Cancel</button>}</div>
    </form>}
    <label className="mb-5 block max-w-lg"><span className="label">Preview using a CRM record</span><select className="field" value={previewTarget} onChange={(e) => setPreviewTarget(e.target.value)}><option value="">Select a contact or business</option>{contacts.map((c) => <option key={`contact-${c.id}`} value={`contact:${c.id}`}>{c.first_name || 'Business contact'} {c.last_name} · {c.email || c.phone || 'No direct details'}</option>)}{companies.map((c) => <option key={`company-${c.id}`} value={`company:${c.id}`}>{c.name || `Linked business #${c.id}`} · company</option>)}</select></label>
    {previewResult && <div className="panel mb-5 p-5"><h2 className="font-semibold">Personalized preview</h2>{previewResult.subject && <p className="mt-2 text-sm font-medium">{previewResult.subject}</p>}<p className="mt-3 whitespace-pre-line text-sm">{previewResult.body}</p></div>}
    <div className="grid gap-4 md:grid-cols-2">{templates.map((t) => <article key={t.id} className="panel p-5"><div className="flex items-start justify-between gap-3"><h2 className="font-semibold">{t.name}</h2><span className="rounded-full bg-ink/5 px-2 py-1 text-xs text-muted">{t.channel} · {t.category}</span></div>{t.subject && <p className="mt-2 text-sm font-medium">{t.subject}</p>}<p className="mt-2 whitespace-pre-line text-sm text-muted line-clamp-4">{t.body}</p><div className="mt-4 flex flex-wrap gap-2"><button className="btn h-8" onClick={() => preview(t)}>Preview</button>{canManage && <><button className="btn h-8" onClick={() => { setEditing(t.id); setForm({ name: t.name, category: t.category, channel: t.channel, subject: t.subject, body: t.body }); window.scrollTo({ top: 0, behavior: 'smooth' }); }}>Edit</button><button className="btn h-8" onClick={() => duplicate(t.id)}>Duplicate</button><button className="btn h-8" onClick={() => remove(t.id)}>Delete</button></>}</div></article>)}</div>
  </>;
}
