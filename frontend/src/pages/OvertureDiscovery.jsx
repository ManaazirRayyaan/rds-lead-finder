import { useState } from 'react';
import { Globe2, Loader2 } from 'lucide-react';
import { api } from '../api';

const START = { name: 'Maharashtra dental clinics', country: 'India', state: 'Maharashtra', district: '', city: '',
  scope: 'state', category: 'Dental Clinics', keyword: '', website_status: 'all', business_status: 'all',
  has_phone: false, has_email: false, target_count: 1000, max_tiles: 20 };

export default function OvertureDiscovery({ onStarted, notify }) {
  const [form, setForm] = useState(START);
  const [estimate, setEstimate] = useState(null);
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const change = (key, value) => { setForm((old) => ({ ...old, [key]: value })); setEstimate(null); setApproved(false); };
  const field = (label, key, props = {}) => <label className="block min-w-0 text-sm"><span className="label">{label}</span><input className="field" value={form[key]} onChange={(e) => change(key, e.target.value)} {...props} /></label>;
  const payload = { ...form, target_count: Number(form.target_count), max_tiles: Number(form.max_tiles) };
  const run = async (fn) => { setBusy(true); setError(''); try { await fn(); } catch (e) { setError(e.message); notify(e.message, 'error'); } finally { setBusy(false); } };

  return <section className="panel space-y-4 p-5 md:p-6">
    <div className="flex items-center gap-2"><Globe2 size={20} /><h2 className="font-semibold">Discover businesses from Overture Places</h2></div>
    <p className="text-sm text-muted">Search Overture’s live Places release. No CSV upload is needed. Geographic boundary checks use geoBoundaries; source coverage and contact-field completeness vary.</p>
    {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => { event.preventDefault(); void run(async () => { setEstimate(await api('/api/bulk/overture/estimate', { method: 'POST', body: payload })); setApproved(false); }); }}>
      {field('Campaign name', 'name', { required: true, minLength: 2, maxLength: 150 })}
      <label className="block text-sm"><span className="label">Geographic scope</span><select className="field" value={form.scope} onChange={(e) => change('scope', e.target.value)}><option value="state">Entire state / province</option><option value="country">Entire country</option><option value="district">District</option><option value="city">City (source locality)</option></select></label>
      {field('Country', 'country', { required: true, placeholder: 'India or IN' })}
      {form.scope !== 'country' && field('State / province', 'state', { required: true, placeholder: 'Maharashtra' })}
      {form.scope === 'district' && field('District', 'district', { required: true })}
      {form.scope === 'city' && field('City', 'city', { required: true })}
      {field('Business category', 'category', { required: true, placeholder: 'Dental Clinics' })}
      {field('Business keyword (optional)', 'keyword', { placeholder: 'Name or category contains...' })}
      <label className="block text-sm"><span className="label">Website in Overture</span><select className="field" value={form.website_status} onChange={(e) => change('website_status', e.target.value)}><option value="all">Any</option><option value="listed">Listed</option><option value="not_listed">Not listed</option><option value="unknown" disabled>Unknown (not distinguishable)</option></select></label>
      <label className="block text-sm"><span className="label">Business status</span><select className="field" value={form.business_status} onChange={(e) => change('business_status', e.target.value)}><option value="all">Open, temporary or unknown</option><option value="operational_only">Open only</option><option value="include_temporary">Open and temporarily closed</option></select></label>
      {field('Target maximum (1–5,000)', 'target_count', { type: 'number', min: 1, max: 5000, required: true })}
      {field('Maximum tiles to scan (1–100)', 'max_tiles', { type: 'number', min: 1, max: 100, required: true })}
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.has_phone} onChange={(e) => change('has_phone', e.target.checked)} /> Has phone number</label>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.has_email} onChange={(e) => change('has_email', e.target.checked)} /> Has email address</label>
      <p className="text-xs text-muted sm:col-span-2">Overture does not provide ratings or review counts, so those filters are unavailable. Missing websites mean “not listed in Overture,” not proof the business has no website. City search uses source locality text within the state boundary.</p>
      <div className="sm:col-span-2"><button className="btn" disabled={busy}>{busy ? <Loader2 size={16} className="animate-spin" /> : null} Estimate search and usage</button></div>
    </form>
    {estimate && <div className="rounded-lg border border-line p-4 text-sm">
      <p className="font-medium">Overture release {estimate.release} · {estimate.tiles_budgeted} of {estimate.tiles_total} geographic tiles approved · target up to {estimate.target_count.toLocaleString()} businesses</p>
      <p className="mt-1 text-muted">Boundary: {estimate.boundary_source} ({estimate.boundary_license}). {estimate.note}</p>
      {estimate.tiles_budgeted < estimate.tiles_total && <p className="mt-1 text-amber-700">The tile budget is below full geographic coverage. Increase it if you want the whole area searched.</p>}
      <label className="mt-3 flex items-center gap-2"><input type="checkbox" checked={approved} onChange={(e) => setApproved(e.target.checked)} /> I approve this search and its potentially metered compute/transfer usage.</label>
      <button className="btn btn-primary mt-3" type="button" disabled={!approved || busy} onClick={() => { void run(async () => { const campaign = await api('/api/bulk/overture/campaigns', { method: 'POST', body: { ...payload, approve_estimate: true } }); onStarted(campaign); notify('Overture discovery queued. The browser can be closed.'); }); }}>Start Bulk Search</button>
    </div>}
    <p className="text-xs text-muted">Source: Overture Places (CDLA Permissive / Apache / CC0). Boundary attribution and record provenance are retained. Imported phone numbers do not imply WhatsApp or email marketing consent.</p>
  </section>;
}
