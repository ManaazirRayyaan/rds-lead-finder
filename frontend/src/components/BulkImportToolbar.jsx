import { useEffect, useRef, useState } from 'react';
import { Loader2, UserRoundPlus, X } from 'lucide-react';
import { api, store } from '../api';

/** Shared selection/import workflow; the database decides whether each lead is already in CRM. */
export default function BulkImportToolbar({ payload, selectedCount, matchingCount, allMatching = false,
  onSelectAllMatching, onClear, onDone, notify, children }) {
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState(() => {
    const id = Number(store.get('rds_crm_import_job'));
    return id ? { id, status: 'queued', total: 0, pending: 0, created: 0, existing: 0, errors: 0 } : null;
  });
  const completed = useRef(new Set());
  const doneRef = useRef(onDone);
  doneRef.current = onDone;
  useEffect(() => {
    if (!job?.id || !['queued', 'running'].includes(job.status)) return;
    let alive = true;
    const poll = async () => {
      try {
        const next = await api(`/api/crm/leads/bulk-import/jobs/${job.id}`);
        if (!alive) return;
        if (next.status === 'completed' && !completed.current.has(job.id)) {
          completed.current.add(job.id);
          const result = await api(`/api/crm/leads/bulk-import/jobs/${job.id}/results`);
          if (alive) { doneRef.current(result); notify(`${result.created} added to CRM, ${result.existing} already there, ${result.errors} failed.`); }
        }
        if (alive) setJob(next);
      } catch (error) {
        if (alive) { notify(error.message, 'error'); setJob(null); store.set('rds_crm_import_job', ''); }
      }
    };
    void poll();
    const timer = setInterval(() => { void poll(); }, 2500);
    return () => { alive = false; clearInterval(timer); };
  }, [job?.id, job?.status, notify]);
  const count = allMatching ? matchingCount : selectedCount;
  const show = count > 0 || Boolean(onSelectAllMatching && matchingCount) || Boolean(job);
  if (!show) return null;

  const inspect = async () => {
    setBusy(true);
    try { setPreview(await api('/api/crm/leads/bulk-import/preview', { method: 'POST', body: payload })); }
    catch (error) { notify(error.message, 'error'); }
    finally { setBusy(false); }
  };
  const confirm = async () => {
    setBusy(true);
    try {
      if (preview.total > 100) {
        const queued = await api('/api/crm/leads/bulk-import/jobs', { method: 'POST', body: {
          ...payload, selection_digest: preview.selection_digest, idempotency_key: crypto.randomUUID(),
        } });
        setJob(queued);
        store.set('rds_crm_import_job', String(queued.id));
        notify(`Background import queued for ${queued.total} leads.`);
        setPreview(null);
      } else {
        const result = await api('/api/crm/leads/bulk-import', { method: 'POST', body: { ...payload, selection_digest: preview.selection_digest } });
        notify(`${result.created} added to CRM, ${result.existing} already there, ${result.errors} failed.`);
        setPreview(null);
        onDone(result);
      }
    } catch (error) { notify(error.message, 'error'); }
    finally { setBusy(false); }
  };

  return <>
    <div className="sticky top-2 z-20 my-4 flex flex-wrap items-center gap-2 rounded-xl border border-accent/40 bg-surface p-3 shadow-lg" role="toolbar" aria-label="Bulk lead actions">
      <strong className="mr-auto text-sm">{count} lead{count === 1 ? '' : 's'} selected</strong>
      {onSelectAllMatching && matchingCount > selectedCount && <button className="btn h-9" type="button" onClick={onSelectAllMatching}>{allMatching ? 'Use selected pages only' : `Select all ${matchingCount} matching`}</button>}
      {children}
      <button className="btn btn-primary h-9" type="button" disabled={!count || busy || count > 5000 || ['queued', 'running'].includes(job?.status)} onClick={inspect}>
        {busy ? <Loader2 size={16} className="animate-spin" /> : <UserRoundPlus size={16} />} Add Selected to CRM
      </button>
      <button className="btn h-9" type="button" onClick={onClear}><X size={15} /> Clear selection</button>
      {count > 5000 && <span className="w-full text-xs text-accent">Imports are limited to 5,000 per background job. Narrow this selection to continue.</span>}
      {job && <div className="w-full rounded-lg border border-line p-3 text-sm" role="status">
        <div className="flex flex-wrap items-center justify-between gap-2"><strong>Import job #{job.id} · {job.status}</strong><span>{job.total - job.pending}/{job.total} processed</span></div>
        <p className="mt-1 text-muted">{job.created} added · {job.existing} already in CRM · {job.pending} pending · {job.errors} failed</p>
        {job.error && <p className="mt-1 text-accent">{job.error}</p>}
        {['completed', 'failed'].includes(job.status) && <div className="mt-2 flex flex-wrap gap-2">{(job.errors || job.pending) > 0 && <button className="btn h-8" disabled={busy} onClick={async () => { setBusy(true); try { const retry = await api(`/api/crm/leads/bulk-import/jobs/${job.id}/retry`, { method: 'POST' }); setJob(retry); store.set('rds_crm_import_job', String(retry.id)); } catch (error) { notify(error.message, 'error'); } finally { setBusy(false); } }}>Retry failed</button>}<button className="btn h-8" onClick={() => { setJob(null); store.set('rds_crm_import_job', ''); }}>Dismiss</button></div>}
      </div>}
    </div>
    {preview && <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/50 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) setPreview(null); }}>
      <div role="dialog" aria-modal="true" aria-labelledby="bulk-import-title" className="panel w-full max-w-lg p-5 shadow-xl">
        <h2 id="bulk-import-title" className="text-lg font-semibold">Confirm CRM import</h2>
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
          {[['Selected', preview.total], ['New', preview.new], ['Already in CRM', preview.existing], ['Without stored contact', preview.without_contact], ['Source restrictions', preview.restricted]].map(([label, value]) => <div key={label}><dt className="text-muted">{label}</dt><dd className="font-semibold">{value}</dd></div>)}
        </dl>
        <p className="mt-4 text-sm text-muted">{preview.note}</p>
        <p className="mt-2 text-xs text-muted">{preview.total > 100 ? 'A durable background job will process this selection in 25-record checkpoints. You can close this page.' : 'This selection will be processed now.'} Repeated imports reuse CRM profiles.</p>
        <div className="mt-5 flex flex-wrap justify-end gap-2"><button className="btn" type="button" disabled={busy} onClick={() => setPreview(null)}>Cancel</button><button className="btn btn-primary" type="button" disabled={busy || !preview.total || preview.total > 5000} onClick={confirm}>{busy ? 'Importing…' : `Import ${preview.total} leads`}</button></div>
      </div>
    </div>}
  </>;
}
