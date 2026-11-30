import { useEffect, useState } from 'react';
import { AlertCircle, ArrowRight, History } from 'lucide-react';
import { api } from '../api';
import PageHeader from '../components/PageHeader';

function Figure({ value, label, accent }) {
  return (
    <div className="interactive-panel panel h-full px-4 py-5 sm:px-5">
      <div className={`break-words text-3xl font-semibold tracking-tight sm:text-4xl ${accent ? 'text-accent' : ''}`}>{value}</div>
      <div className="mt-1.5 text-sm text-muted">{label}</div>
    </div>
  );
}

export default function Dashboard({ status, search, recent, onRerun, go }) {
  const [crm, setCrm] = useState(null);
  const [crmError, setCrmError] = useState('');
  useEffect(() => {
    let active = true;
    api('/api/crm/dashboard').then((data) => { if (active) { setCrm(data); setCrmError(''); } }).catch((e) => { if (active) setCrmError(e.message); });
    return () => { active = false; };
  }, []);
  const live = search.results;
  const without = live.filter((r) => r.website_availability === 'no_website_reported').length;
  const label = (p) => [p.category, [p.locality, p.location, p.state, p.country].filter(Boolean).join(', ')].join(' in ');

  return (
    <>
      <PageHeader title="RDS CRM Dashboard">Your live sales overview, follow-ups, and lead finder in one place.</PageHeader>

      {status.state === 'error' && (
        <div role="alert" className="mb-8 flex items-start gap-3 rounded-xl border border-accent/40 bg-accent/5 px-4 py-3.5 text-sm">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-accent" />
          <div>
            <p className="font-semibold">{status.status === 401 ? 'Your session expired' : 'The server isn’t responding'}</p>
            <p className="mt-0.5 text-muted">{status.message}</p>
          </div>
        </div>
      )}
      {status.state === 'ok' && !status.google_key_configured && (
        <div role="alert" className="mb-8 flex items-start gap-3 rounded-xl border border-accent/40 bg-accent/5 px-4 py-3.5 text-sm">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-accent" />
          <p><span className="font-semibold">Google API key missing.</span> <span className="text-muted">Set GOOGLE_MAPS_API_KEY on the backend and restart it before searching.</span></p>
        </div>
      )}

      {crmError && <div role="alert" className="mb-5 rounded-xl border border-accent/40 bg-accent/5 p-4 text-sm text-accent">CRM overview unavailable: {crmError}</div>}
      <div className="grid min-w-0 grid-cols-1 gap-3 min-[360px]:grid-cols-2 sm:gap-4 xl:grid-cols-4">
        <button onClick={() => go('saved')} className="min-w-0 text-left"><Figure value={crm?.saved_prospects ?? (status.state === 'ok' ? status.saved_count : '–')} label="Saved prospects" /></button>
        <button onClick={() => go('companies')} className="min-w-0 text-left"><Figure value={crm?.companies ?? '–'} label="Companies" /></button>
        <button onClick={() => go('pipeline')} className="min-w-0 text-left"><Figure value={crm?.open_deals ?? '–'} label="Open deals" /></button>
        <button onClick={() => go('tasks')} className="min-w-0 text-left"><Figure value={crm?.tasks_due ?? '–'} label="Tasks due" accent /></button>
        <button onClick={() => go('contacts')} className="min-w-0 text-left"><Figure value={crm?.contacts ?? '–'} label="Contacts" /></button>
        <button onClick={() => go('pipeline')} className="min-w-0 text-left"><Figure value={crm?.expected_value != null ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(crm.expected_value) : '–'} label="Weighted pipeline value" /></button>
        <button onClick={() => go('pipeline')} className="min-w-0 text-left"><Figure value={crm?.won_deals ?? '–'} label="Deals won" /></button>
        <button onClick={() => go('pipeline')} className="min-w-0 text-left"><Figure value={crm?.lost_deals ?? '–'} label="Deals lost" /></button>
      </div>

      <div className="mt-10 grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-3 flex items-center gap-2 text-base font-semibold"><History size={17} className="text-muted" /> Recent searches</h2>
          {recent.length ? (
            <ul className="panel divide-y divide-line overflow-hidden">
              {recent.map((p, i) => (
                <li key={i}>
                  <button onClick={() => onRerun(p)} className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left text-sm transition-colors hover:bg-ink/[0.04]">
                    <span className="min-w-0 break-words">{label(p)}{p.keyword && <span className="text-muted"> · {p.keyword}</span>}</span>
                    <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted">Run again <ArrowRight size={14} /></span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="panel px-5 py-10 text-center">
              <p className="font-semibold">No searches yet</p>
              <p className="mx-auto mt-1 max-w-xs text-sm text-muted">Your last few searches appear here so you can run them again in one click.</p>
              <button className="btn btn-primary mt-5" onClick={() => go('search')}>Start a search</button>
            </div>
          )}
        </section>
        <section>
          <h2 className="mb-3 text-base font-semibold">Recent CRM activity</h2>
          {crm?.recent_activity?.length ? <div className="panel divide-y divide-line">{crm.recent_activity.map((a) => <button key={a.id} className="block w-full px-4 py-3.5 text-left text-sm hover:bg-ink/[0.04]" onClick={() => go(a.deal_id ? 'pipeline' : a.contact_id ? 'contacts' : a.company_id ? 'companies' : 'tasks')}><span className="font-medium">{a.action.replace('.', ' ')}</span><span className="ml-2 text-muted">{a.detail}</span></button>)}</div> : <div className="panel px-5 py-10 text-center text-sm text-muted">No CRM activity yet. Create a company or add a Maps lead to CRM.</div>}
          <div className="mt-5 panel p-5"><h3 className="font-semibold">Lead finder snapshot</h3><p className="mt-2 text-sm text-muted">{search.done ? `${live.length} businesses in your last search, ${without} without a website.` : 'Run a search to see a live snapshot here.'}</p><button className="btn mt-4" onClick={() => go('search')}>Open lead finder <ArrowRight size={14} /></button></div>
        </section>
      </div>
    </>
  );
}
