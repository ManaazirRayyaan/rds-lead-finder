import { useEffect, useMemo, useState } from 'react';
import { ExternalLink, Mail, MessageCircle, Send } from 'lucide-react';
import { api } from '../api';
import { hasUnresolved, preferredTemplate, whatsappUrl } from '../outreach';

export default function QuickOutreach({ contact, company, livePlace, notify, canWrite }) {
  const [templates, setTemplates] = useState([]);
  const [gmail, setGmail] = useState(null);
  const [waStatus, setWaStatus] = useState(null);
  const [metaTemplates, setMetaTemplates] = useState([]);
  const [metaTemplate, setMetaTemplate] = useState('');
  const [metaParams, setMetaParams] = useState('');
  const [metaPurpose, setMetaPurpose] = useState('general');
  const [metaRequestId, setMetaRequestId] = useState(() => crypto.randomUUID());
  const [waHistory, setWaHistory] = useState([]);
  const [emailTemplateId, setEmailTemplateId] = useState('');
  const [waTemplateId, setWaTemplateId] = useState('');
  const [subject, setSubject] = useState('');
  const [emailBody, setEmailBody] = useState('');
  const [waBody, setWaBody] = useState('');
  const [serviceName, setServiceName] = useState('');
  const [meetingDate, setMeetingDate] = useState('');
  const [busy, setBusy] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const targetKey = `${contact ? 'contact' : 'company'}:${contact?.id || company?.id}`;
  const contactId = contact?.id;
  const companyId = company?.id;
  const target = useMemo(() => contactId ? { contact_id: contactId } : { company_id: companyId }, [contactId, companyId]);
  const emailTemplates = templates.filter((template) => template.channel === 'email');
  const waTemplates = templates.filter((template) => template.channel === 'whatsapp');
  const waLink = whatsappUrl(contact?.whatsapp || contact?.phone, waBody);
  const emailReady = !!(canWrite && contact?.email && contact?.consent && gmail?.connected && subject.trim() && emailBody.trim() && !hasUnresolved(subject + emailBody));
  const waReady = !!(canWrite && waLink && contact?.whatsapp_consent && contact?.whatsapp_consent_note);

  useEffect(() => {
    let active = true;
    Promise.all([api('/api/crm/templates'), api('/api/crm/gmail/status')])
      .then(([loaded, status]) => { if (active) { setTemplates(loaded); setGmail(status); } })
      .catch((error) => { if (active) setPreviewError(error.message); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    api('/api/crm/whatsapp/status').then(async (status) => {
      if (!active) return;
      setWaStatus(status);
      if (status.configured) {
        try { const rows = await api('/api/crm/whatsapp/templates'); if (active) setMetaTemplates(rows); }
        catch { /* Click-to-chat remains available if Meta is not connected. */ }
      }
    }).catch(() => {});
    if (contact?.id) api(`/api/crm/whatsapp/messages?contact_id=${contact.id}`).then((rows) => { if (active) setWaHistory(rows); }).catch(() => {});
    return () => { active = false; };
  }, [contact?.id]);

  const suggested = useMemo(() => ({
    email: preferredTemplate(templates, 'email', company, livePlace),
    whatsapp: preferredTemplate(templates, 'whatsapp', company, livePlace),
  }), [templates, company, livePlace]);
  const suggestedEmailId = suggested.email?.id;
  const suggestedWhatsAppId = suggested.whatsapp?.id;

  useEffect(() => {
    setEmailTemplateId(suggestedEmailId ? String(suggestedEmailId) : '');
    setWaTemplateId(suggestedWhatsAppId ? String(suggestedWhatsAppId) : '');
    setSubject(''); setEmailBody(''); setWaBody(''); setPreviewError('');
  }, [targetKey, suggestedEmailId, suggestedWhatsAppId]);

  useEffect(() => {
    if ((!companyId && !contactId) || !emailTemplateId) return;
    let active = true;
    api('/api/crm/templates/preview', { method: 'POST', body: { ...target, template_id: Number(emailTemplateId), service_name: serviceName, meeting_date: meetingDate } })
      .then((preview) => { if (active) { setSubject(preview.subject); setEmailBody(preview.body); setPreviewError(''); } })
      .catch((error) => { if (active) { setSubject(''); setEmailBody(''); setPreviewError(error.message); } });
    return () => { active = false; };
  }, [target, companyId, contactId, emailTemplateId, serviceName, meetingDate]);

  useEffect(() => {
    if ((!companyId && !contactId) || !waTemplateId) return;
    let active = true;
    api('/api/crm/templates/preview', { method: 'POST', body: { ...target, template_id: Number(waTemplateId), service_name: serviceName, meeting_date: meetingDate } })
      .then((preview) => { if (active) { setWaBody(preview.body); setPreviewError(''); } })
      .catch((error) => { if (active) { setWaBody(''); setPreviewError(error.message); } });
    return () => { active = false; };
  }, [target, companyId, contactId, waTemplateId, serviceName, meetingDate]);

  const sendEmail = async (event) => {
    event.preventDefault();
    if (!emailReady || !window.confirm(`Send this email to ${contact.email}?`)) return;
    setBusy(true);
    try {
      await api('/api/crm/emails/send', { method: 'POST', body: { contact_id: contact.id, template_id: Number(emailTemplateId), subject, body: emailBody } });
      notify('Gmail confirmed the email was sent.');
    } catch (error) { notify(error.message, 'error'); }
    finally { setBusy(false); }
  };

  const sendMeta = async () => {
    if (!contact?.id || !metaTemplate) return;
    const selected = metaTemplates.find((t) => `${t.name}:${t.language}` === metaTemplate);
    if (!selected || !window.confirm(`Submit approved Meta template ${selected.name} to ${contact.whatsapp || contact.phone}?`)) return;
    setBusy(true);
    try {
      await api('/api/crm/whatsapp/send-template', { method: 'POST', body: { client_request_id: metaRequestId, contact_id: contact.id, template_name: selected.name, language: selected.language, purpose: metaPurpose, body_parameters: metaParams.trim() ? metaParams.split('\n').map((line) => line.trim()) : [] } });
      setMetaRequestId(crypto.randomUUID());
      setWaHistory(await api(`/api/crm/whatsapp/messages?contact_id=${contact.id}`));
      notify('Meta accepted the template submission. Delivery is tracked by webhook.');
    } catch (error) { notify(error.message, 'error'); }
    finally { setBusy(false); }
  };

  return <section className="quick-outreach panel min-w-0 p-4 sm:p-5" aria-label="Quick Outreach">
    <h3 className="text-lg font-semibold">Quick Outreach</h3>
    <p className="mt-1 text-sm text-muted">A suggested draft is prepared automatically. Review and edit before taking either action; nothing sends when you open this profile. Outbound names come from independently entered CRM details, not the live Maps listing.</p>
    {company?.place_id && !company?.outreach_name && <p className="mt-2 text-xs text-muted">Personalization is unavailable until the business name has an independently sourced CRM record. Live Google listing names are display-only.</p>}
    {previewError && <p role="alert" className="mt-3 text-sm text-accent">{previewError}</p>}
    <details className="mt-4 text-sm"><summary className="cursor-pointer text-muted">Extra template values</summary><div className="mt-3 grid gap-3 sm:grid-cols-2"><label><span className="label">Service name</span><input className="field" value={serviceName} onChange={(event) => setServiceName(event.target.value)} placeholder="Digital services" /></label><label><span className="label">Meeting date</span><input className="field" value={meetingDate} onChange={(event) => setMeetingDate(event.target.value)} placeholder="Tuesday at 3 PM" /></label></div></details>
    <div className="mt-5 grid min-w-0 gap-5 xl:grid-cols-2">
      <form onSubmit={sendEmail} className="min-w-0 rounded-xl border border-line p-4">
        <h4 className="flex items-center gap-2 font-semibold"><Mail size={17} /> Gmail</h4>
        <label className="mt-3 block"><span className="label">Email template</span><select className="field" value={emailTemplateId} onChange={(event) => { setSubject(''); setEmailBody(''); setEmailTemplateId(event.target.value); }}>{emailTemplates.map((template) => <option key={template.id} value={template.id}>{template.name}</option>)}</select></label>
        <p className="mt-2 text-xs text-muted">To: {contact?.email || 'No independently sourced email on this contact'}</p>
        <label className="mt-3 block"><span className="label">Subject</span><input className="field" value={subject} onChange={(event) => setSubject(event.target.value)} maxLength={255} /></label>
        <label className="mt-3 block"><span className="label">Message preview and edit</span><textarea className="field h-56 resize-y py-3" value={emailBody} onChange={(event) => setEmailBody(event.target.value)} maxLength={10000} /></label>
        <button className="btn btn-primary mt-3" disabled={!emailReady || busy}><Send size={16} /> Send Email</button>
        {!gmail?.connected && <p className="mt-2 text-xs text-muted"><a className="text-accent underline" href="#communications">Connect Gmail in Communications</a> before sending.</p>}
        {contact && !contact.consent && <p className="mt-2 text-xs text-muted">Record outreach consent on this contact before sending.</p>}
      </form>
      <div className="min-w-0 rounded-xl border border-line p-4">
        <h4 className="flex items-center gap-2 font-semibold"><MessageCircle size={17} /> WhatsApp</h4>
        <label className="mt-3 block"><span className="label">WhatsApp template</span><select className="field" value={waTemplateId} onChange={(event) => { setWaBody(''); setWaTemplateId(event.target.value); }}>{waTemplates.map((template) => <option key={template.id} value={template.id}>{template.name}</option>)}</select></label>
        <p className="mt-2 text-xs text-muted">To: {contact?.whatsapp || contact?.phone || 'No independently sourced WhatsApp number on this contact'}</p>
        <label className="mt-3 block"><span className="label">Message preview and edit</span><textarea className="field h-56 resize-y py-3" value={waBody} onChange={(event) => setWaBody(event.target.value)} maxLength={10000} /></label>
        <a className={`btn mt-3 ${waReady ? '' : 'pointer-events-none opacity-50'}`} aria-disabled={!waReady} href={waReady ? waLink : undefined} target="_blank" rel="noopener noreferrer"><ExternalLink size={16} /> Open WhatsApp</a>
        <p className="mt-2 text-xs text-muted">Requires a permitted number and separately recorded WhatsApp opt-in. Opening click-to-chat is not proof of sending and is not logged as sent.</p>
        {waStatus?.configured && <label className="mt-4 block"><span className="label">Provider message purpose</span><select className="field" value={metaPurpose} onChange={(event) => setMetaPurpose(event.target.value)}><option value="general">General conversation</option><option value="proposal">WhatsApp proposal</option></select><span className="mt-1 block text-xs text-muted">Only proposal-purpose messages accepted by Meta appear as provider-confirmed proposals in Contacts.</span></label>}
        {waStatus?.configured && <div className="mt-5 border-t border-line pt-4"><h5 className="font-medium">Send approved Meta template</h5><p className="mt-1 text-xs text-muted">Cloud API sending requires the owner to enable it and this contact to have dated, sourced, scoped opt-in evidence. The editable draft above is for click-to-chat only.</p><label className="mt-3 block"><span className="label">Approved template</span><select className="field" value={metaTemplate} onChange={(e) => { const value = e.target.value; setMetaTemplate(value); const selected = metaTemplates.find((t) => `${t.name}:${t.language}` === value); const body = selected?.components?.find((c) => c.type === 'BODY')?.text || ''; const count = Math.max(0, ...[...body.matchAll(/{{(\d+)}}/g)].map((m) => Number(m[1]))); const safeName = company?.outreach_name || (company?.place_id ? '' : company?.name || ''); const suggestions = [contact?.first_name || safeName || 'there', safeName || 'your business', serviceName || 'digital services']; setMetaParams(Array.from({ length: count }, (_, i) => suggestions[i] || '').join('\n')); }}><option value="">Select from Meta</option>{metaTemplates.map((t) => <option key={`${t.name}:${t.language}`} value={`${t.name}:${t.language}`}>{t.name} · {t.language} · {t.category}</option>)}</select></label>{metaTemplate && <><p className="mt-2 whitespace-pre-line text-xs text-muted">{metaTemplates.find((t) => `${t.name}:${t.language}` === metaTemplate)?.components?.find((c) => c.type === 'BODY')?.text || 'Check the approved template in Meta.'}</p><label className="mt-3 block"><span className="label">Body variables, one value per line, in Meta placeholder order</span><textarea className="field h-24 py-2" value={metaParams} onChange={(e) => setMetaParams(e.target.value)} /></label></>}<button type="button" className="btn btn-primary mt-3" onClick={sendMeta} disabled={busy || !metaTemplate || !contact?.whatsapp_consent || contact?.whatsapp_opted_out || !contact?.whatsapp_consent_at || !contact?.whatsapp_consent_source || !contact?.whatsapp_consent_scope || !contact?.whatsapp_consent_evidence || waStatus.emergency_stop || !waStatus.production_sending_enabled}>Submit through Cloud API</button>{(waStatus.emergency_stop || !waStatus.production_sending_enabled) && <p className="mt-2 text-xs text-muted">Provider sending is disabled in Settings.</p>}</div>}
        {waHistory.length > 0 && <div className="mt-5 border-t border-line pt-4"><h5 className="font-medium">WhatsApp conversation</h5>{waHistory.slice(0, 10).map((m) => <p key={m.id} className="mt-2 text-xs"><span className="font-medium">{m.direction === 'inbound' ? 'Received' : 'Sent request'} · {m.status}{m.purpose === 'proposal' ? ' · proposal' : ''}</span> · {m.body || m.template_name || m.message_type}</p>)}</div>}
      </div>
    </div>
  </section>;
}
