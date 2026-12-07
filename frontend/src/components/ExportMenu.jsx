import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Download, Loader2 } from 'lucide-react';
import { api, downloadExport } from '../api';

/** scopes: [{ label, scope, count?, place_ids?, lead_ids?, company_ids?, contact_ids?, q?, labelHint? }] */
export default function ExportMenu({ scopes, notify, note = 'Only CRM-entered details and Google Place IDs are exportable. Live Google listing fields stay in the app.' }) {
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [menuShift, setMenuShift] = useState(0);
  const [dropUp, setDropUp] = useState(false);
  const [menuMaxHeight, setMenuMaxHeight] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [pending, setPending] = useState(null);
  const ref = useRef(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);

  const positionMenu = () => {
    const trigger = triggerRef.current?.getBoundingClientRect();
    if (!trigger) return;
    const width = Math.min(288, window.innerWidth - 32);
    setMenuShift(window.innerWidth < 640 ? Math.max(0, trigger.left + width - window.innerWidth + 16) : 0);
    const below = window.innerHeight - trigger.bottom - 16;
    const above = trigger.top - 16;
    const up = below < (menuRef.current?.scrollHeight || 240) && above > below;
    setDropUp(up);
    setMenuMaxHeight(Math.max(0, Math.floor((up ? above : below) - 8)));
  };

  useEffect(() => {
    if (!open || !mounted) return;
    positionMenu();
    addEventListener('resize', positionMenu);
    return () => removeEventListener('resize', positionMenu);
  }, [open, mounted]);

  useEffect(() => {
    if (open) { setMounted(true); return; }
    if (!mounted) return;
    const timer = setTimeout(() => setMounted(false), 150);
    return () => clearTimeout(timer);
  }, [open, mounted]);

  useEffect(() => {
    if (!open) return;
    const close = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => {
      if (e.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    addEventListener('pointerdown', close);
    addEventListener('keydown', esc);
    return () => { removeEventListener('pointerdown', close); removeEventListener('keydown', esc); };
  }, [open]);

  const payload = (s, format) => ({ format, scope: s.scope, place_ids: s.place_ids || [], lead_ids: s.lead_ids || [], company_ids: s.company_ids || [], contact_ids: s.contact_ids || [], business_ids: s.business_ids || [], campaign_id: s.campaign_id || 0, q: s.q || '', category: s.category || '', city: s.city || '', sales_status: s.sales_status || '', website_status: s.website_status || 'all', label: s.labelHint || s.label });
  const prepare = async (s, format) => {
    setBusy(true);
    setStatus('Checking exportable fields…');
    try {
      const stats = await api('/api/export/preview', { method: 'POST', body: payload(s, format) });
      setPending({ s, format, stats });
      setStatus('Review the export summary before downloading.');
    } catch (e) { setStatus(e.message); notify(e.message, 'error'); }
    finally { setBusy(false); }
  };
  const run = async (s, format) => {
    setBusy(true);
    setStatus('Preparing export…');
    try {
      const { count } = await downloadExport(payload(s, format));
      const message = `Exported ${count} row${count === 1 ? '' : 's'} as ${format === 'csv' ? 'CSV' : 'Excel'}.`;
      setStatus(message);
      notify(message);
      setOpen(false);
      setPending(null);
      requestAnimationFrame(() => triggerRef.current?.focus());
    } catch (e) { setStatus(e.message); notify(e.message, 'error'); }
    setBusy(false);
  };

  return (
    <div ref={ref} className="relative min-w-0">
      <button ref={triggerRef} className="btn" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="export-options" aria-haspopup="true" disabled={busy}>
        {busy ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
        {busy ? 'Exporting…' : 'Export'}
        <ChevronDown size={14} className="text-muted" />
      </button>
      {mounted && (
        <div ref={menuRef} id="export-options" aria-hidden={!open} style={{ left: menuShift ? -menuShift : undefined, maxHeight: menuMaxHeight == null ? undefined : `${menuMaxHeight}px` }} className={`absolute left-0 z-30 w-[min(18rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-line bg-surface p-1.5 shadow-xl sm:left-auto sm:right-0 ${dropUp ? 'bottom-full mb-2' : 'mt-2'} ${open ? 'menu-enter' : 'menu-exit pointer-events-none'}`}>
          {scopes.map((s) => (
            <div key={`${s.scope}-${s.label}`} className="flex items-center justify-between gap-2 rounded-lg px-3 py-2">
              <div className={`text-sm ${s.count ? '' : 'text-muted'}`}>
                {s.label} {Number.isFinite(s.count) && <span className="text-muted">({s.count})</span>}
              </div>
              <div className="flex gap-1.5">
                <button className="btn min-h-11 px-2.5 text-xs" disabled={!open || s.count === 0 || busy} onClick={() => prepare(s, 'csv')}>CSV</button>
                <button className="btn min-h-11 px-2.5 text-xs" disabled={!open || s.count === 0 || busy} onClick={() => prepare(s, 'xlsx')}>Excel</button>
              </div>
            </div>
          ))}
          <p className="border-t border-line px-3 pb-2 pt-2.5 text-xs leading-relaxed text-muted">
            {note}
          </p>
        </div>
      )}
      {pending && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setPending(null); }}>
        <section role="dialog" aria-modal="true" aria-label="Review export" className="panel w-full max-w-md space-y-4 p-5 shadow-2xl">
          <h2 className="text-lg font-semibold">Review {pending.format === 'csv' ? 'CSV' : 'Excel'} export</h2>
          <p className="text-sm text-muted">{pending.s.label}: {pending.stats.total} record{pending.stats.total === 1 ? '' : 's'}</p>
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-2 text-sm">
            {[["With business name", pending.stats.with_business_name], ["With phone number", pending.stats.with_phone], ["With website", pending.stats.with_website], ["With full address", pending.stats.with_address], ["With exportable rating", pending.stats.with_exportable_rating], ["Missing core fields", pending.stats.with_missing_core_fields], ["Place ID only / source restricted", pending.stats.identifier_only]].map(([label, value]) => <div className="contents" key={label}><dt className="text-muted">{label}</dt><dd className="text-right font-medium">{value}</dd></div>)}
          </dl>
          <p className="text-xs leading-relaxed text-muted">{pending.stats.note}</p>
          <div className="flex flex-wrap justify-end gap-2"><button type="button" className="btn" onClick={() => setPending(null)}>Cancel</button><button type="button" className="btn btn-primary" disabled={busy || !pending.stats.total} onClick={() => run(pending.s, pending.format)}>{busy ? 'Downloading…' : 'Download file'}</button></div>
        </section>
      </div>}
      <span className="sr-only" role="status" aria-live="polite">{status}</span>
    </div>
  );
}
