import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, Bot, Building2, ChevronRight, Database, Eye, EyeOff, KeyRound, LogOut, Mail, MessageCircle, Monitor, Moon, Sun, UserRound } from 'lucide-react';
import { api, apiUrl, uploadImage } from '../api';
import PageHeader from '../components/PageHeader';

const SECTIONS = [
  { id: 'profile', label: 'My profile', description: 'Photo, name, and account details', icon: UserRound },
  { id: 'security', label: 'Account security', description: 'Password and sessions', icon: KeyRound },
  { id: 'gmail', label: 'Gmail integration', description: 'Connect and test Gmail', icon: Mail, ownerOnly: true },
  { id: 'whatsapp', label: 'WhatsApp integration', description: 'Cloud API and webhook setup', icon: MessageCircle, ownerOnly: true },
  { id: 'business', label: 'Business settings', description: 'RDS identity and defaults', icon: Building2, ownerOnly: true },
  { id: 'providers', label: 'Business Data Providers', description: 'Import capabilities, rights, and coverage', icon: Database, ownerOnly: true },
  { id: 'automation', label: 'Automation settings', description: 'Provider sending controls', icon: Bot, ownerOnly: true },
  { id: 'lead-scoring', label: 'Lead scoring', description: 'AutoPilot qualification weights', icon: Bot },
  { id: 'appearance', label: 'Appearance', description: 'Theme and service status', icon: Monitor },
];
const BUSINESS_FIELDS = [['name', 'Business name'], ['email', 'Business email'], ['phone', 'Phone'], ['website', 'Website'], ['address', 'Address'], ['country', 'Default country'], ['currency', 'Currency'], ['timezone', 'Time zone'], ['email_signature', 'Email signature'], ['quotation_branding', 'Quotation branding'], ['proposal_branding', 'Proposal branding']];
const WA_FIELDS = [['meta_business_id', 'Meta Business ID'], ['waba_id', 'WhatsApp Business Account ID'], ['phone_number_id', 'Phone Number ID'], ['access_token', 'API access token'], ['app_secret', 'Meta app secret'], ['graph_version', 'Graph API version']];

function Field({ label, value, onChange, type = 'text', ...rest }) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const isPassword = type === 'password';
  return <div className="min-w-0"><label className="label" htmlFor={id}>{label}</label><div className="relative"><input id={id} className={`field ${isPassword ? 'pr-12' : ''}`} type={isPassword && visible ? 'text' : type} value={value ?? ''} onChange={(e) => onChange(e.target.value)} {...rest} />{isPassword && <button type="button" className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-lg text-muted hover:text-ink" aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`} aria-pressed={visible} onClick={() => setVisible((shown) => !shown)}>{visible ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}</button>}</div></div>;
}
function Row({ label, value }) {
  return <div className="flex min-w-0 flex-col gap-1 border-b border-line py-3 text-sm sm:flex-row sm:items-start sm:justify-between sm:gap-4"><span className="shrink-0 text-muted">{label}</span><span className="min-w-0 break-words font-medium sm:text-right">{value || '—'}</span></div>;
}

export default function Settings({ section, status, theme, setTheme, username, role, onLogout, onProfileChanged }) {
  const openedFromMobileList = useRef(false);
  const mobileHeadingRef = useRef(null);
  const [profile, setProfile] = useState(null);
  const [business, setBusiness] = useState(null);
  const [gmail, setGmail] = useState(null);
  const [whatsapp, setWhatsapp] = useState(null);
  const [providers, setProviders] = useState([]);
  const [datasets, setDatasets] = useState([]);
  const [autoPilotSettings, setAutoPilotSettings] = useState(null);
  const [password, setPassword] = useState({ current_password: '', new_password: '', confirm_password: '' });
  const [waForm, setWaForm] = useState({ meta_business_id: '', waba_id: '', phone_number_id: '', access_token: '', app_secret: '', graph_version: 'v27.0' });
  const [verificationToken, setVerificationToken] = useState('');
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);
  const owner = role === 'owner';
  const sections = SECTIONS.filter((item) => owner || !item.ownerOnly);
  const activeSection = sections.find((item) => item.id === section);
  const tab = activeSection?.label || sections[0].label;
  const mobileDetail = Boolean(activeSection);

  useEffect(() => {
    if (window.matchMedia('(max-width: 767px)').matches) {
      requestAnimationFrame(() => mobileHeadingRef.current?.focus({ preventScroll: true }));
    }
  }, [section]);

  const load = useCallback(async () => {
    try {
      const [p, b, g, w, providerList, datasetList, scoring] = await Promise.all([
        tab === 'My profile' ? api('/api/crm/settings/profile') : null,
        tab === 'Business settings' ? api('/api/crm/settings/business') : null,
        tab === 'Gmail integration' ? api('/api/crm/gmail/status') : null,
        ['WhatsApp integration', 'Automation settings'].includes(tab) ? api('/api/crm/whatsapp/status') : null,
        tab === 'Business Data Providers' ? api('/api/bulk/providers') : null,
        tab === 'Business Data Providers' ? api('/api/bulk/datasets') : null,
        tab === 'Lead scoring' ? api('/api/crm/autopilot/settings') : null,
      ]);
      if (p) { setProfile(p); onProfileChanged(p.display_name || username); }
      if (b) setBusiness(b);
      if (g) setGmail(g);
      if (w) {
        setWhatsapp(w);
        setWaForm((old) => ({ ...old, meta_business_id: w.meta_business_id, waba_id: w.waba_id, phone_number_id: w.phone_number_id, graph_version: w.graph_version }));
      }
      if (providerList) setProviders(providerList);
      if (datasetList) setDatasets(datasetList);
      if (scoring) setAutoPilotSettings(scoring);
    } catch (e) { setFeedback(e.message); }
  }, [onProfileChanged, tab, username]);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn, message) => {
    setBusy(true); setFeedback('');
    try { await fn(); setFeedback(message); await load(); return true; }
    catch (e) { setFeedback(e.message); return false; }
    finally { setBusy(false); }
  };
  const imageAction = (path, file) => {
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 1_000_000) return setFeedback('Choose a PNG, JPEG, or WebP image under 1 MB.');
    return act(() => uploadImage(path, file), 'Image saved.');
  };
  const connectGmail = () => act(async () => { const r = await api('/api/crm/gmail/start'); location.assign(r.authorization_url); }, 'Opening Google authorization…');
  const chooseMobileSection = () => { openedFromMobileList.current = true; setFeedback(''); };
  const backToSettings = () => {
    setFeedback('');
    if (openedFromMobileList.current) { openedFromMobileList.current = false; history.back(); }
    else location.hash = 'settings';
  };

  return <>
    <div className={mobileDetail ? 'hidden md:block' : ''}><PageHeader title="Settings">Your account, business identity, and connected services. Provider credentials stay on the server.</PageHeader></div>
    {!mobileDetail && <nav className="panel divide-y divide-line overflow-hidden md:hidden" aria-label="Settings sections">
      {sections.map((item) => { const Icon = item.icon; return <a key={item.id} href={`#settings/${item.id}`} onClick={chooseMobileSection} className="flex min-h-[72px] min-w-0 items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-ink/[0.04]"><span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-ink/5 text-accent"><Icon size={20} aria-hidden="true" /></span><span className="min-w-0 flex-1"><span className="block truncate font-medium">{item.label}</span><span className="block truncate text-xs text-muted">{item.description}</span></span><ChevronRight size={18} className="shrink-0 text-muted" aria-hidden="true" /></a>; })}
    </nav>}
    <div className="grid min-w-0 gap-5 min-[1200px]:grid-cols-[220px_minmax(0,1fr)]">
      <nav aria-label="Settings sections" className="panel hidden h-fit flex-col gap-1 p-2 min-[1200px]:flex">{sections.map((item) => { const Icon = item.icon; return <a key={item.id} href={`#settings/${item.id}`} aria-current={tab === item.label ? 'page' : undefined} className={`flex min-h-11 min-w-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm ${tab === item.label ? 'bg-ink text-bg' : 'text-muted hover:bg-ink/5 hover:text-ink'}`}><Icon size={17} className="shrink-0" aria-hidden="true" /><span className="min-w-0 truncate whitespace-nowrap">{item.label}</span></a>; })}</nav>
      <nav aria-label="Settings sections" className="settings-tablet-nav hidden min-w-0 gap-2 overflow-x-auto pb-2 md:flex min-[1200px]:hidden">{sections.map((item) => <a key={item.id} href={`#settings/${item.id}`} aria-current={tab === item.label ? 'page' : undefined} className={`inline-flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-lg border px-4 text-sm font-medium ${tab === item.label ? 'border-ink bg-ink text-bg' : 'border-line bg-surface text-muted hover:text-ink'}`}>{item.label}</a>)}</nav>
      <div className={`settings-content min-w-0 max-w-3xl space-y-5 ${mobileDetail ? '' : 'hidden md:block'}`}>
        {mobileDetail && <div className="md:hidden"><button type="button" onClick={backToSettings} className="inline-flex min-h-11 items-center gap-2 rounded-lg text-sm font-medium text-accent"><ArrowLeft size={19} aria-hidden="true" /> All settings</button><h1 ref={mobileHeadingRef} tabIndex={-1} className="sr-only">{tab}</h1></div>}
        {feedback && <div role="status" className="panel border-accent/40 p-4 text-sm">{feedback}</div>}
        {tab === 'My profile' && profile && <section className="panel space-y-5 p-5 md:p-6">
          <h2 className="font-semibold">My profile</h2>
          <div className="flex flex-wrap items-center gap-4">{profile.has_avatar ? <img src={apiUrl('/api/crm/settings/profile/avatar')} alt="Your profile" className="h-16 w-16 rounded-full object-cover" /> : <div className="flex h-16 w-16 items-center justify-center rounded-full bg-ink/10 text-xl">{(profile.display_name || username)[0]?.toUpperCase()}</div>}<div><label className="btn cursor-pointer">Upload picture<input className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => imageAction('/api/crm/settings/profile/avatar', e.target.files?.[0])} /></label>{profile.has_avatar && <button className="btn ml-2" onClick={() => act(() => api('/api/crm/settings/profile/avatar', { method: 'DELETE' }), 'Picture removed.')}>Remove</button>}<p className="mt-2 text-xs text-muted">Private image, PNG/JPEG/WebP, maximum 1 MB.</p></div></div>
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act(() => api('/api/crm/settings/profile', { method: 'PATCH', body: { display_name: profile.display_name, first_name: profile.first_name, last_name: profile.last_name } }), 'Profile saved.'); }}>
            <Field label="Display name" value={profile.display_name} onChange={(v) => setProfile({ ...profile, display_name: v })} maxLength={150} /><Field label="Username" value={username} onChange={() => {}} disabled /><Field label="First name" value={profile.first_name} onChange={(v) => setProfile({ ...profile, first_name: v })} /><Field label="Last name" value={profile.last_name} onChange={(v) => setProfile({ ...profile, last_name: v })} /><Field label="Role" value={profile.role} onChange={() => {}} disabled /><Field label="Profile email" value={profile.email} onChange={() => {}} disabled placeholder="Connect Gmail to verify" /><p className="text-xs text-muted sm:col-span-2">{profile.email_verified ? 'Email verified through the connected Google account.' : 'Connect Gmail to set and verify this profile email. Arbitrary email changes are disabled.'}</p><button className="btn btn-primary w-fit" disabled={busy}>Save profile</button>
          </form>
        </section>}
        {tab === 'Account security' && <section className="panel space-y-5 p-5 md:p-6"><h2 className="font-semibold">Change password</h2><p className="text-sm text-muted">Use 12+ characters with letters and numbers. This invalidates other sessions.</p><form className="grid max-w-md gap-4" onSubmit={async (e) => { e.preventDefault(); const changed = await act(() => api('/api/crm/settings/password', { method: 'POST', body: password }), 'Password changed; other sessions invalidated.'); if (changed) setPassword({ current_password: '', new_password: '', confirm_password: '' }); }}><Field label="Current password" type="password" autoComplete="current-password" value={password.current_password} onChange={(v) => setPassword({ ...password, current_password: v })} required /><Field label="New password" type="password" autoComplete="new-password" value={password.new_password} onChange={(v) => setPassword({ ...password, new_password: v })} required minLength={12} /><Field label="Confirm new password" type="password" autoComplete="new-password" value={password.confirm_password} onChange={(v) => setPassword({ ...password, confirm_password: v })} required /><button className="btn btn-primary w-fit" disabled={busy}>Change password</button></form><button className="btn" onClick={onLogout}><LogOut size={16} /> Sign out</button></section>}
        {tab === 'Business settings' && business && <section className="panel space-y-5 p-5 md:p-6"><h2 className="font-semibold">Rayyaan Digital Studio</h2><div className="flex flex-wrap items-center gap-3">{business.has_logo && <img src={apiUrl('/api/crm/settings/business/logo')} alt="Business logo" className="h-14 w-14 object-contain" />}<label className="btn cursor-pointer">Upload logo<input className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => imageAction('/api/crm/settings/business/logo', e.target.files?.[0])} /></label>{business.has_logo && <button className="btn" onClick={() => act(() => api('/api/crm/settings/business/logo', { method: 'DELETE' }), 'Logo removed.')}>Remove</button>}</div><form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act(() => api('/api/crm/settings/business', { method: 'PATCH', body: Object.fromEntries(Object.entries(business).filter(([k]) => k !== 'has_logo')) }), 'Business settings saved.'); }}>{BUSINESS_FIELDS.map(([key, label]) => <Field key={key} label={label} value={business[key]} onChange={(v) => setBusiness({ ...business, [key]: v })} required={key === 'name'} />)}<button className="btn btn-primary w-fit" disabled={busy}>Save business settings</button></form></section>}
        {tab === 'Business Data Providers' && <section className="panel space-y-5 p-5 md:p-6">
          <h2 className="font-semibold">Business Data Providers</h2>
          <p className="text-sm text-muted">Overture Places supports automatic discovery from the public release. geoBoundaries supplies the geographic shapes. CSV/XLSX import remains a separate option. Overture needs no API key, but queue, compute and transfer usage may be metered.</p>
          {providers.map((provider) => <div key={provider.id} className="rounded-lg border border-line p-4 text-sm"><div className="flex flex-wrap justify-between gap-2"><h3 className="font-medium">{provider.name}</h3><span>{provider.configured ? 'Available' : 'Not configured'}</span></div><p className="mt-1 text-muted">{provider.coverage}</p><p className="mt-1 text-xs text-muted">CRM storage: {provider.storage ? 'permitted' : 'not permitted'} · spreadsheet export: {provider.export ? 'permitted' : 'not permitted'} · ratings/reviews: {provider.id === 'overture' ? 'not supplied' : 'source dependent'}</p></div>)}
          <h3 className="font-medium">Datasets and source releases</h3>
          {datasets.length ? datasets.map((dataset) => <div key={dataset.id} className="rounded-lg border border-line p-4 text-sm"><p className="font-medium">{dataset.name} · {dataset.records_count} rows</p><p className="text-muted">Source: {dataset.source_label} · {dataset.provider === 'overture' ? `release ${dataset.provider_release}` : `imported by ${dataset.imported_by}`}</p><p className="mt-1 text-xs text-muted">Storage: {dataset.storage_permitted ? 'permitted' : 'not permitted'} · export: {dataset.export_permitted ? 'permitted' : 'not permitted'} · outreach consent: not established by source data</p></div>) : <p className="text-sm text-muted">No datasets or source releases saved yet.</p>}
          <a href="#bulk" className="btn btn-primary inline-flex">Open Bulk Lead Discovery</a>
        </section>}
        {tab === 'Gmail integration' && gmail && <section className="panel space-y-5 p-5 md:p-6"><h2 className="font-semibold">Gmail integration</h2><Row label="OAuth configuration" value={gmail.configured ? 'Ready' : 'Missing backend credentials'} /><Row label="Connection" value={gmail.connected ? gmail.email : 'Not connected'} /><Row label="Last success" value={gmail.last_success_at ? new Date(gmail.last_success_at).toLocaleString() : 'Never'} /><Row label="Last error" value={gmail.last_error || 'None'} /><div className="flex flex-wrap gap-2"><button className="btn btn-primary" onClick={connectGmail} disabled={!gmail.configured || busy}>{gmail.connected ? 'Reconnect Gmail' : 'Connect Gmail'}</button>{gmail.connected && <><button className="btn" onClick={() => act(() => api('/api/crm/gmail/test', { method: 'POST' }), 'Gmail confirmed a test email to your own account.')}>Send test email</button><button className="btn" onClick={() => { if (confirm('Disconnect Gmail?')) act(() => api('/api/crm/gmail/disconnect', { method: 'POST' }), 'Gmail disconnected.'); }}>Disconnect</button></>}</div><div className="rounded-lg bg-ink/5 p-4 text-sm text-muted"><p>Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, and INTEGRATION_ENCRYPTION_KEY on the backend. Register this redirect URI in Google Cloud:</p><code className="mt-2 block break-all text-ink">{gmail.redirect_uri}</code><p className="mt-2">Send-only scope. Inbox reply sync is not enabled.</p></div></section>}
        {tab === 'WhatsApp integration' && whatsapp && <section className="panel space-y-5 p-5 md:p-6"><h2 className="font-semibold">WhatsApp Cloud API</h2><Row label="Connection" value={whatsapp.configured ? 'Configured; test to verify' : 'Not configured'} /><Row label="Phone Number ID" value={whatsapp.phone_number_id} /><Row label="Access token" value={whatsapp.access_token_masked} /><Row label="App secret" value={whatsapp.app_secret_masked} /><Row label="Last success" value={whatsapp.last_success_at ? new Date(whatsapp.last_success_at).toLocaleString() : 'Never'} /><Row label="Last error" value={whatsapp.last_error || 'None'} /><p className="text-sm text-muted">Create a Meta app and WhatsApp Business Account, grant Cloud API permissions, and subscribe to message webhooks. Credentials are encrypted and never read back into this form.</p><form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act(async () => { const r = await api('/api/crm/whatsapp/configure', { method: 'POST', body: waForm }); setVerificationToken(r.webhook_verify_token); setWaForm({ ...waForm, access_token: '', app_secret: '' }); }, 'Credentials saved. Copy the webhook token now.'); }}>{WA_FIELDS.map(([key, label]) => <Field key={key} label={label} value={waForm[key]} onChange={(v) => setWaForm({ ...waForm, [key]: v })} type={['access_token', 'app_secret'].includes(key) ? 'password' : 'text'} required={key !== 'meta_business_id'} />)}<button className="btn btn-primary w-fit" disabled={busy}>Save configuration</button></form><div className="rounded-lg bg-ink/5 p-4 text-sm"><p className="text-muted">Meta webhook callback URL</p><code className="break-all">{whatsapp.webhook_url}</code>{verificationToken && <><p className="mt-3 text-muted">Verification token (shown once; copy to Meta)</p><code className="break-all">{verificationToken}</code></>}</div><div className="flex flex-wrap gap-2"><button className="btn" disabled={!whatsapp.configured || busy} onClick={() => act(() => api('/api/crm/whatsapp/test', { method: 'POST' }), 'Meta connection test succeeded.')}>Test connection</button><button className="btn" disabled={!whatsapp.configured || busy} onClick={() => act(async () => { const r = await api('/api/crm/whatsapp/rotate-verification-token', { method: 'POST' }); setVerificationToken(r.webhook_verify_token); }, 'Verification token rotated. Update Meta.')}>Rotate webhook token</button><button className="btn" disabled={!whatsapp.configured || busy} onClick={() => { if (confirm('Disconnect WhatsApp and disable sending?')) act(() => api('/api/crm/whatsapp/disconnect', { method: 'POST' }), 'WhatsApp disconnected.'); }}>Disconnect</button></div><p className="text-xs text-muted">Only approved Meta templates and contacts with documented WhatsApp opt-in may be sent to. A Maps phone number is not consent.</p></section>}
        {tab === 'Automation settings' && whatsapp && <section className="panel space-y-5 p-5 md:p-6"><h2 className="font-semibold">Sending controls</h2><p className="text-sm text-muted">New deployments start with provider sending disabled and the emergency stop engaged.</p><label className="flex items-center gap-3 text-sm"><input type="checkbox" checked={!!whatsapp.emergency_stop} onChange={(e) => setWhatsapp({ ...whatsapp, emergency_stop: e.target.checked })} /> Global emergency stop</label><label className="flex items-center gap-3 text-sm"><input type="checkbox" checked={!!whatsapp.production_sending_enabled} onChange={(e) => setWhatsapp({ ...whatsapp, production_sending_enabled: e.target.checked })} /> Enable provider sending after verified setup</label><button className="btn btn-primary" disabled={busy} onClick={() => { if (whatsapp.production_sending_enabled && !confirm('Enable live WhatsApp sending for explicitly initiated, consent-checked messages?')) return; act(() => api('/api/crm/whatsapp/sending-controls', { method: 'PATCH', body: { emergency_stop: whatsapp.emergency_stop, production_sending_enabled: whatsapp.production_sending_enabled } }), 'Sending controls saved.'); }}>Save sending controls</button><p className="text-xs text-muted">Scheduled discovery never sends messages. Automated outreach is not enabled in this stage.</p></section>}
        {tab === 'Lead scoring' && autoPilotSettings && <section className="panel space-y-4 p-5 md:p-6"><h2 className="font-semibold">AutoPilot lead scoring</h2><p className="text-sm text-muted">Set the relative weight of website opportunity, usable contact data, category fit, geography, and source quality. Weights must add up to 100; changes apply to future qualifications only.</p><div className="grid gap-3 sm:grid-cols-2">{Object.entries(autoPilotSettings.weights).map(([key, value]) => <Field key={key} label={`${key[0].toUpperCase()}${key.slice(1)} points`} type="number" min="0" max="100" value={value} onChange={(next) => setAutoPilotSettings((current) => ({ ...current, weights: { ...current.weights, [key]: next } }))} />)}</div><p className="text-sm text-muted">Total: {Object.values(autoPilotSettings.weights).reduce((sum, value) => sum + Number(value), 0)}/100</p>{['owner', 'sales_manager'].includes(role) && <button className="btn btn-primary" disabled={busy || Object.values(autoPilotSettings.weights).reduce((sum, value) => sum + Number(value), 0) !== 100} onClick={() => act(() => api('/api/crm/autopilot/settings', { method: 'PUT', body: Object.fromEntries(Object.entries(autoPilotSettings.weights).map(([key, value]) => [key, Number(value)])) }), 'AutoPilot weights saved.')}>Save scoring weights</button>}<a className="btn w-fit" href="#automation">Open RDS AutoPilot</a><p className="text-xs text-muted">Overture has no ratings or review counts. A missing website listing is not proof that the business has no website.</p></section>}
        {tab === 'Appearance' && <><section className="panel p-5 md:p-6"><h2 className="font-semibold">Appearance</h2><div className="mt-4 flex w-full flex-wrap rounded-lg border border-line p-0.5 sm:inline-flex sm:w-auto" role="group" aria-label="Theme">{[['light', 'Light', Sun], ['dark', 'Dark', Moon], ['system', 'System', Monitor]].map(([id, label, Icon]) => <button key={id} onClick={() => setTheme(id)} aria-pressed={theme === id} className={`flex min-h-11 flex-1 items-center justify-center gap-2 rounded-md px-3 text-sm font-medium sm:flex-none sm:px-4 ${theme === id ? 'bg-ink text-bg' : 'text-muted hover:text-ink'}`}><Icon size={15} /> {label}</button>)}</div></section><section className="panel p-5"><Row label="Server" value={status.state === 'ok' ? 'Connected' : 'Not connected'} /><Row label="Google Places key" value={status.google_key_configured ? 'Configured' : 'Missing'} /><p className="mt-3 text-xs text-muted">Saved Places leads retain Place IDs and your notes. Listing details are retrieved live.</p></section></>}
      </div>
    </div>
  </>;
}
