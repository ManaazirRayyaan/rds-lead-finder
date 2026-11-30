import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Download, Loader2 } from 'lucide-react';
import { downloadExport } from '../api';

/** scopes: [{ label, scope, count?, place_ids?, lead_ids?, company_ids?, contact_ids?, q?, labelHint? }] */
export default function ExportMenu({ scopes, notify, note = 'Only CRM-entered details and Google Place IDs are exportable. Live Google listing fields stay in the app.' }) {
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [menuShift, setMenuShift] = useState(0);
  const [dropUp, setDropUp] = useState(false);
  const [menuMaxHeight, setMenuMaxHeight] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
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

  const run = async (s, format) => {
    setBusy(true);
    setStatus('Preparing export…');
    try {
      const { count } = await downloadExport({ format, scope: s.scope, place_ids: s.place_ids || [], lead_ids: s.lead_ids || [], company_ids: s.company_ids || [], contact_ids: s.contact_ids || [], q: s.q || '', label: s.labelHint || s.label });
      const message = `Exported ${count} row${count === 1 ? '' : 's'} as ${format === 'csv' ? 'CSV' : 'Excel'}.`;
      setStatus(message);
      notify(message);
      setOpen(false);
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
                <button className="btn min-h-11 px-2.5 text-xs" disabled={!open || s.count === 0 || busy} onClick={() => run(s, 'csv')}>CSV</button>
                <button className="btn min-h-11 px-2.5 text-xs" disabled={!open || s.count === 0 || busy} onClick={() => run(s, 'xlsx')}>Excel</button>
              </div>
            </div>
          ))}
          <p className="border-t border-line px-3 pb-2 pt-2.5 text-xs leading-relaxed text-muted">
            {note}
          </p>
        </div>
      )}
      <span className="sr-only" role="status" aria-live="polite">{status}</span>
    </div>
  );
}
