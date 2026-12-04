import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import PageHeader from '../components/PageHeader';

const emptyTarget = { country: 'India', state: '', district: '', city: '', scope: 'state', category: '', keyword: '', website_status: 'all', business_status: 'all', has_phone: false, has_email: false, target_count: 100, max_tiles: 5 };
const initial = { name: '', targets: [{ ...emptyTarget }], frequency: 'daily', service_name: 'Website Development', minimum_score: 60, auto_import: 'disabled', daily_import_cap: 25, require_phone: false, require_email: false, excluded_industries: [], approved_budget: false };
const number = (value) => Number(value);

export default function AutoPilot({ role, notify }) {
  const canManage = ['owner', 'sales_manager'].includes(role);
  const [form, setForm] = useState(initial);
  const [settings, setSettings] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [runs, setRuns] = useState([]);
  const [queue, setQueue] = useState({ total: 0, items: [] });
  const [summary, setSummary] = useState(null);
  const [status, setStatus] = useState('review');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(null);

  const load = useCallback(async () => {
    try {
      const [a, b, c, d, e] = await Promise.all([
        api('/api/crm/autopilot/settings'), api('/api/crm/autopilot/campaigns'),
        api('/api/crm/autopilot/runs'), api(`/api/crm/autopilot/qualified?status=${status}`),
        api('/api/crm/autopilot/dashboard'),
      ]);
      setSettings(a); setCampaigns(b); setRuns(c); setQueue(d); setSummary(e); setError('');
    } catch (err) { setError(err.message); }
  }, [status]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!runs.some((run) => ['starting', 'discovering', 'qualifying'].includes(run.status))) return;
    const timer = setInterval(() => { void load(); }, 10000);
    return () => clearInterval(timer);
  }, [runs, load]);

  const act = async (fn, success) => {
    setBusy(true);
    try { await fn(); notify(success); await load(); }
    catch (err) { notify(err.message, 'error'); }
    finally { setBusy(false); }
  };
  const target = (index, key, value) => setForm((current) => ({ ...current, approved_budget: false,
    targets: current.targets.map((item, i) => i === index ? { ...item, [key]: value } : item) }));
  const create = (event) => {
    event.preventDefault();
    void act(() => api('/api/crm/autopilot/campaigns', { method: 'POST', body: {
      ...form, minimum_score: number(form.minimum_score), daily_import_cap: number(form.daily_import_cap),
      targets: form.targets.map((item) => ({ ...item, target_count: number(item.target_count), max_tiles: number(item.max_tiles) })),
    } }), 'AutoPilot campaign created paused. Enable it when ready.');
  };
  const updateWeights = (key, value) => setSettings((current) => ({ ...current, weights: { ...current.weights, [key]: value } }));
  const saveWeights = () => void act(() => api('/api/crm/autopilot/settings', { method: 'PUT', body: Object.fromEntries(Object.entries(settings.weights).map(([key, value]) => [key, number(value)])) }), 'Scoring weights saved.');
  const saveDraft = () => void act(() => api(`/api/crm/autopilot/qualified/${editing.id}`, { method: 'PATCH', body: {
    email_subject: editing.email_subject, email_body: editing.email_body, whatsapp_body: editing.whatsapp_body,
  } }), 'Draft updated for review.').then(() => setEditing(null));
  const send = (lead) => {
    if (!confirm(`Send the reviewed draft to ${lead.business.email}? Gmail connection and contact consent are required.`)) return;
    void act(() => api(`/api/crm/autopilot/qualified/${lead.id}/send-email`, { method: 'POST' }), 'Gmail confirmed the message was sent.');
  };

  return <>
    <PageHeader title="RDS AutoPilot">Scheduled Overture discovery, evidence-based qualification, and drafts for your review. No message is sent automatically.</PageHeader>
    {error && <div className="panel mb-5 border-accent/40 p-4 text-sm text-accent" role="alert">{error}<button className="ml-3 underline" onClick={load}>Retry</button></div>}
    <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
      {[['Discovered today', summary?.discovered_today], ['Duplicates removed', summary?.duplicates_removed], ['High priority', summary?.high_priority], ['Medium priority', summary?.medium_priority], ['Auto-imported', summary?.automatically_imported], ['Drafts prepared', summary?.proposals_prepared], ['Awaiting review', summary?.awaiting_review], ['Emails sent today', summary?.emails_sent], ['WhatsApp replies today', summary?.whatsapp_replies_received], ['Follow-ups due', summary?.follow_ups_due]].map(([label, value]) => <div className="panel p-4" key={label}><p className="text-xs text-muted">{label}</p><p className="mt-1 text-2xl font-semibold">{value ?? 0}</p></div>)}
    </div>

    {canManage && <section className="panel mb-7 p-4 sm:p-6"><h2 className="font-semibold">Create AutoPilot campaign</h2>
      <p className="mt-1 text-sm text-muted">Starts paused. Each scheduled run scans one configured target; multiple targets rotate across runs. Overture has no ratings or review counts and does not guarantee a target lead count.</p>
      <form className="mt-5 space-y-5" onSubmit={create}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <label><span className="label">Campaign name</span><input className="field" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label><span className="label">Proposed RDS service</span><input className="field" required value={form.service_name} onChange={(e) => setForm({ ...form, service_name: e.target.value })} /></label>
          <label><span className="label">Schedule</span><select className="field" value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}><option value="daily">Daily</option><option value="weekly">Weekly</option></select></label>
        </div>
        {form.targets.map((item, index) => <fieldset className="rounded-xl border border-line p-4" key={index}><legend className="px-2 text-sm font-semibold">Target {index + 1}</legend>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label><span className="label">Country</span><input className="field" required value={item.country} onChange={(e) => target(index, 'country', e.target.value)} /></label>
            <label><span className="label">Scope</span><select className="field" value={item.scope} onChange={(e) => target(index, 'scope', e.target.value)}>{['city', 'district', 'state', 'country'].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
            {item.scope !== 'country' && <label><span className="label">State / province</span><input className="field" required value={item.state} onChange={(e) => target(index, 'state', e.target.value)} /></label>}
            {item.scope === 'district' && <label><span className="label">District</span><input className="field" required value={item.district} onChange={(e) => target(index, 'district', e.target.value)} /></label>}
            {item.scope === 'city' && <label><span className="label">City</span><input className="field" required value={item.city} onChange={(e) => target(index, 'city', e.target.value)} /></label>}
            <label><span className="label">Business category</span><input className="field" required value={item.category} onChange={(e) => target(index, 'category', e.target.value)} placeholder="Dental clinic" /></label>
            <label><span className="label">Keyword</span><input className="field" value={item.keyword} onChange={(e) => target(index, 'keyword', e.target.value)} /></label>
            <label><span className="label">Website</span><select className="field" value={item.website_status} onChange={(e) => target(index, 'website_status', e.target.value)}><option value="all">Any</option><option value="listed">Listed</option><option value="not_listed">Not listed by source</option></select></label>
            <label><span className="label">Business status</span><select className="field" value={item.business_status} onChange={(e) => target(index, 'business_status', e.target.value)}><option value="all">All except known permanently closed</option><option value="operational_only">Verified operational only (often zero)</option></select></label>
            <label><span className="label">Lead target per run</span><input className="field" type="number" min="1" max="5000" value={item.target_count} onChange={(e) => target(index, 'target_count', e.target.value)} /></label>
            <label><span className="label">Maximum tiles / run</span><input className="field" type="number" min="1" max="100" value={item.max_tiles} onChange={(e) => target(index, 'max_tiles', e.target.value)} /></label>
            <label className="flex items-center gap-2 self-end text-sm"><input type="checkbox" checked={item.has_phone} onChange={(e) => target(index, 'has_phone', e.target.checked)} /> Require phone</label>
            <label className="flex items-center gap-2 self-end text-sm"><input type="checkbox" checked={item.has_email} onChange={(e) => target(index, 'has_email', e.target.checked)} /> Require email</label>
          </div>
          {form.targets.length > 1 && <button type="button" className="btn mt-3 h-9" onClick={() => setForm((current) => ({ ...current, targets: current.targets.filter((_, i) => i !== index), approved_budget: false }))}>Remove target</button>}
        </fieldset>)}
        <button type="button" className="btn" disabled={form.targets.length >= 12} onClick={() => setForm((current) => ({ ...current, targets: [...current.targets, { ...emptyTarget }], approved_budget: false }))}>Add another region/category target</button>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label><span className="label">Minimum score for review</span><input className="field" type="number" min="0" max="100" value={form.minimum_score} onChange={(e) => setForm({ ...form, minimum_score: e.target.value })} /></label>
          <label><span className="label">Automatic CRM import</span><select className="field" value={form.auto_import} onChange={(e) => setForm({ ...form, auto_import: e.target.value })}><option value="disabled">Disabled</option><option value="high">High priority only</option><option value="medium_high">Medium and high</option><option value="custom">Custom minimum score</option></select></label>
          <label><span className="label">Daily CRM import cap</span><input className="field" type="number" min="0" max="500" value={form.daily_import_cap} onChange={(e) => setForm({ ...form, daily_import_cap: e.target.value })} /></label>
          <label><span className="label">Excluded industries (comma separated)</span><input className="field" value={form.excluded_industries.join(', ')} onChange={(e) => setForm({ ...form, excluded_industries: e.target.value.split(',').map((s) => s.trim()).filter(Boolean) })} /></label>
        </div>
        <p className="text-xs text-muted">Free provider data does not mean free hosting. Functions, queue delivery, and transfer may consume Vercel usage. The daily scheduler works without your browser; 6/12-hour schedules require a paid Vercel plan and are intentionally unavailable here.</p>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" required checked={form.approved_budget} onChange={(e) => setForm({ ...form, approved_budget: e.target.checked })} /> I approve the maximum tiles, target count, and possible hosted usage for these scheduled searches.</label>
        <button className="btn btn-primary" disabled={busy}>Create paused campaign</button>
      </form>
    </section>}

    <section className="mb-7"><h2 className="mb-3 font-semibold">Campaigns</h2>{campaigns.length ? <div className="panel divide-y divide-line">{campaigns.map((campaign) => <div key={campaign.id} className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm"><div><p className="font-semibold">{campaign.name}</p><p className="text-muted">{campaign.config.targets.length} target(s) · every {campaign.frequency_days === 1 ? 'day' : 'week'} · {campaign.config.auto_import === 'disabled' ? 'review before CRM import' : 'qualified CRM auto-import enabled'}</p><p className="text-xs text-muted">{campaign.enabled ? `Next scheduler check ${new Date(campaign.next_run_at).toLocaleString()}` : 'Paused'} {campaign.error && `· ${campaign.error}`}</p></div>{canManage && <div className="flex flex-wrap gap-2"><button className="btn" disabled={busy} onClick={() => void act(() => api(`/api/crm/autopilot/campaigns/${campaign.id}/run`, { method: 'POST' }), 'Discovery queued for cloud processing.')}>Run now</button><button className="btn" disabled={busy} onClick={() => void act(() => api(`/api/crm/autopilot/campaigns/${campaign.id}/state`, { method: 'PATCH', body: { enabled: !campaign.enabled } }), campaign.enabled ? 'Schedule paused.' : 'Daily cloud schedule enabled.')}>{campaign.enabled ? 'Pause schedule' : 'Enable schedule'}</button></div>}</div>)}</div> : <div className="panel p-5 text-sm text-muted">No AutoPilot campaigns yet.</div>}</section>

    {canManage && settings && <section className="panel mb-7 p-5"><h2 className="font-semibold">Qualification scoring weights</h2><p className="mt-1 text-sm text-muted">Total must equal 100. Changes apply to newly scored leads; existing scores remain an audit of their original run.</p><div className="mt-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-5">{Object.entries(settings.weights).map(([key, value]) => <label key={key}><span className="label capitalize">{key}</span><input className="field" type="number" min="0" max="100" value={value} onChange={(e) => updateWeights(key, e.target.value)} /></label>)}</div><button className="btn mt-4" disabled={busy || Object.values(settings.weights).reduce((sum, value) => sum + number(value), 0) !== 100} onClick={saveWeights}>Save weights</button></section>}

    <section className="mb-7"><div className="mb-3 flex flex-wrap items-end justify-between gap-3"><h2 className="font-semibold">Qualified Leads — Ready for Outreach ({queue.total})</h2><select className="field w-auto" aria-label="Qualified lead status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="review">Awaiting review</option><option value="all">All qualifications</option><option value="below_threshold">Below threshold</option><option value="incomplete">Incomplete</option><option value="not_relevant">Not relevant</option></select></div>
      {queue.items.length ? <div className="grid gap-3 xl:grid-cols-2">{queue.items.map((lead) => <article className="panel min-w-0 p-4 sm:p-5" key={lead.id}>
        <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><h3 className="font-semibold">{lead.business.name}</h3><p className="text-sm text-muted">{lead.business.category || 'Category unknown'} · {lead.business.city || 'City unknown'}</p></div><span className="rounded-full bg-accent/10 px-3 py-1 text-sm font-semibold text-accent">{lead.score}/100 · {lead.priority}</span></div>
        <dl className="mt-3 grid grid-cols-2 gap-2 text-sm"><div><dt className="text-muted">Phone</dt><dd className="break-all">{lead.business.phone || '—'}</dd></div><div><dt className="text-muted">Email</dt><dd className="break-all">{lead.business.email || '—'}</dd></div><div><dt className="text-muted">Website</dt><dd>{lead.business.website_status === 'not_listed' ? 'Not listed; verify' : lead.business.website_status || 'Unknown'}</dd></div><div><dt className="text-muted">CRM</dt><dd>{lead.company_id ? <a href={`#companies/${lead.company_id}`} className="text-accent underline">Open CRM Profile</a> : 'Not saved'}</dd></div><div><dt className="text-muted">Suggested service</dt><dd>{lead.service_name}</dd></div><div><dt className="text-muted">Draft</dt><dd>Prepared for review</dd></div><div><dt className="text-muted">Last contacted</dt><dd>{lead.last_contacted ? new Date(lead.last_contacted).toLocaleString() : 'Never in CRM'}</dd></div><div><dt className="text-muted">Reply</dt><dd>{lead.reply_status || 'No linked WhatsApp reply'}</dd></div></dl>
        <details className="mt-3 text-sm"><summary className="cursor-pointer text-accent">Why this score?</summary><ul className="mt-2 space-y-1 text-muted">{lead.reasons.map((reason) => <li key={reason.factor}>{reason.factor}: +{reason.points}/{reason.maximum} — {reason.reason}</li>)}</ul></details>
        <div className="mt-4 flex flex-wrap gap-2"><button className="btn h-9" onClick={() => setEditing({ ...lead })}>Review and edit drafts</button>{!lead.company_id && <button className="btn h-9" disabled={busy} onClick={() => void act(() => api(`/api/crm/autopilot/qualified/${lead.id}/import`, { method: 'POST' }), 'Lead linked to CRM.')}>Add to CRM</button>}<button className="btn h-9" disabled={!lead.company_id || !lead.business.email || !lead.email_consent || busy} onClick={() => send(lead)}>Send email</button>{lead.business.phone && <a className="btn h-9" href={`https://wa.me/${lead.business.phone.replace(/\D/g, '')}?text=${encodeURIComponent(lead.whatsapp_body)}`} target="_blank" rel="noreferrer">Open WhatsApp</a>}<button className="btn h-9" disabled={busy} onClick={() => void act(() => api(`/api/crm/autopilot/qualified/${lead.id}`, { method: 'PATCH', body: { status: 'not_relevant' } }), 'Lead marked not relevant.')}>Not relevant</button></div>
        <p className="mt-2 text-xs text-muted">WhatsApp link opening is not recorded as sent. Business phone listings do not establish WhatsApp marketing consent. Gmail sending requires verified CRM outreach consent.</p>
      </article>)}</div> : <div className="panel p-5 text-sm text-muted">No leads in this queue yet. Run or schedule a campaign, then check the run status below.</div>}
    </section>

    <section><h2 className="mb-3 font-semibold">Recent AutoPilot runs</h2>{runs.length ? <div className="panel divide-y divide-line">{runs.slice(0, 20).map((run) => <div key={run.id} className="p-4 text-sm"><span className="font-medium capitalize">{run.status}</span> · {run.discovered} discovered · {run.scored} scored · {run.imported} imported · {run.drafts} drafts <span className="text-muted">· {new Date(run.started_at).toLocaleString()}</span>{run.error && <p className="text-accent">{run.error}</p>}</div>)}</div> : <div className="panel p-5 text-sm text-muted">No AutoPilot runs yet.</div>}</section>

    {editing && <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-ink/50 p-3" role="presentation"><div className="panel max-h-[95dvh] w-full max-w-2xl overflow-y-auto p-5" role="dialog" aria-modal="true" aria-labelledby="autopilot-draft-title"><h2 id="autopilot-draft-title" className="font-semibold">Review drafts for {editing.business.name}</h2><p className="mt-1 text-xs text-muted">Editing does not send either message.</p><div className="mt-4 space-y-3"><label className="block"><span className="label">Email subject</span><input className="field" value={editing.email_subject} onChange={(e) => setEditing({ ...editing, email_subject: e.target.value })} /></label><label className="block"><span className="label">Email body</span><textarea className="field min-h-44" value={editing.email_body} onChange={(e) => setEditing({ ...editing, email_body: e.target.value })} /></label><label className="block"><span className="label">WhatsApp draft</span><textarea className="field min-h-32" value={editing.whatsapp_body} onChange={(e) => setEditing({ ...editing, whatsapp_body: e.target.value })} /></label></div><div className="mt-4 flex justify-end gap-2"><button className="btn" onClick={() => setEditing(null)}>Cancel</button><button className="btn btn-primary" disabled={busy} onClick={saveDraft}>Save drafts</button></div></div></div>}
  </>;
}
