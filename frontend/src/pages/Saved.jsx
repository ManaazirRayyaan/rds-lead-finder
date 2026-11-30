import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Bookmark, ChevronLeft, ChevronRight, Loader2, RefreshCw, Trash2 } from 'lucide-react';
import { api } from '../api';
import LeadTable from '../components/LeadTable';
import ExportMenu from '../components/ExportMenu';
import PageHeader from '../components/PageHeader';

export default function Saved({ notify, onChanged, onAddToCRM, canDelete = false }) {
  const [size, setSize] = useState(25);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [data, setData] = useState({ total: 0, items: [], offset: 0, size: 25 });
  const [state, setState] = useState({ loading: true, error: '' });
  const [selected, setSelected] = useState(new Set());
  const loadRequest = useRef(0);

  const load = useCallback(async () => {
    const requestId = ++loadRequest.current;
    setState({ loading: true, error: '' });
    try {
      const params = new URLSearchParams({ limit: String(size), offset: String(offset), q: query });
      const d = await api(`/api/leads?${params}`);
      if (requestId !== loadRequest.current) return;
      if (!d.items.length && offset > 0) { setOffset(Math.max(0, offset - size)); return; }
      setData({ ...d, offset, size });
      setState({ loading: false, error: '' });
    } catch (e) {
      if (requestId === loadRequest.current) setState({ loading: false, error: e.message });
    }
  }, [size, offset, query]);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => data.items.map((it) => ({
    key: it.place_id, id: it.id, company_id: it.company_id, notes: it.notes, stale: !!it.stale, error: it.error,
    place_id: it.place_id, name: it.place?.name || '', phone: it.place?.phone || '', phone_tel: it.place?.phone_tel || '',
    website: it.place?.website || '', website_availability: it.place?.website_availability || 'unknown',
    rating: it.place?.rating ?? null, review_count: it.place?.review_count ?? null, business_status: it.place?.business_status || 'UNKNOWN',
    address: it.place?.address || '',
    maps_url: it.place?.maps_url || `https://www.google.com/maps/search/?api=1&query=Google&query_place_id=${encodeURIComponent(it.place_id)}`,
  })), [data]);

  const saveNote = async (row, text) => {
    try {
      await api(`/api/leads/${row.id}`, { method: 'PATCH', body: { notes: text } });
      setData((d) => ({ ...d, items: d.items.map((i) => (i.id === row.id ? { ...i, notes: text } : i)) }));
    } catch (e) {
      notify(e.message, 'error');
      throw e;
    }
  };

  const openOrSaveCRM = async (row) => {
    const company = await onAddToCRM(row);
    if (company?.id && !row.company_id) {
      setData((current) => ({
        ...current,
        items: current.items.map((item) => item.place_id === row.place_id ? { ...item, company_id: company.id } : item),
      }));
    }
  };

  const removeSelected = async () => {
    const ids = rows.filter((r) => selected.has(r.key)).map((r) => r.id);
    if (!ids.length || !confirm(`Remove ${ids.length} saved lead${ids.length === 1 ? '' : 's'}? Your notes on them are deleted too.`)) return;
    try {
      await api('/api/leads/bulk-delete', { method: 'POST', body: { ids } });
      notify(`Removed ${ids.length} lead${ids.length === 1 ? '' : 's'}.`);
      setSelected(new Set());
      await load();
      onChanged();
    } catch (e) { notify(e.message, 'error'); }
  };

  const picked = rows.filter((r) => selected.has(r.key));
  const from = data.total ? data.offset + 1 : 0;
  const to = Math.min(data.offset + data.size, data.total);

  return (
    <>
      <PageHeader title="Saved leads">Your shortlist. Business details are fetched live from Google whenever this page loads.</PageHeader>

      <input className="field mb-5 max-w-sm" type="search" aria-label="Filter saved leads" placeholder="Filter by CRM details or Place ID" value={query} onChange={(e) => { setQuery(e.target.value); setOffset(0); setSelected(new Set()); }} />

      {state.error && (
        <div role="alert" className="mb-6 flex items-start gap-3 rounded-xl border border-accent/40 bg-accent/5 px-4 py-3.5 text-sm">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-accent" />
          <div className="flex-1">
            <p className="font-semibold">Couldn’t load saved leads</p>
            <p className="mt-0.5 text-muted">{state.error}</p>
          </div>
          <button className="btn h-8" onClick={load}>Try again</button>
        </div>
      )}

      {(data.total > 0 || state.loading) ? (
        <>
          <LeadTable
            rows={rows}
            loading={state.loading}
            selected={selected}
            setSelected={setSelected}
            onAddToCRM={openOrSaveCRM}
            onNotes={saveNote}
            footer={<>Business data provided by <span translate="no" className="whitespace-nowrap font-normal">Google Maps</span>. Search, filter and sort apply to the leads on this page.</>}
            empty={null}
            actions={(visibleRows) => <>
              <button className="btn" onClick={load} disabled={state.loading} aria-label="Refresh from Google">
                {state.loading ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />}
              </button>
              <ExportMenu notify={notify} scopes={[
                { label: 'All CRM-filtered saved leads', scope: 'saved', count: data.total, q: query, labelHint: query ? `Saved_${query}` : 'Saved' },
                { label: 'Shown page after live filters', scope: 'saved_selected', count: visibleRows.length, lead_ids: visibleRows.map((row) => row.id) },
                { label: 'Selected saved leads', scope: 'saved_selected', count: picked.length, lead_ids: picked.map((row) => row.id) },
                { label: 'All CRM contacts', scope: 'contacts' },
              ]} note="All CRM-filtered leads includes every matching database page. Website and name controls filter/sort only the current live Google page; use Shown page to export that view. Files omit live Google listing details." />
              {canDelete && <button className="btn" disabled={!picked.length} onClick={removeSelected}>
                <Trash2 size={16} /> Remove{picked.length ? ` ${picked.length}` : ''}
              </button>}
            </>}
          />
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
            <span>{from}–{to} of {data.total}</span>
            <div className="flex items-center gap-2">
              <label htmlFor="size" className="sr-only">Leads per page</label>
              <select id="size" className="field h-9 w-auto" value={size} disabled={state.loading} onChange={(e) => { setSize(Number(e.target.value)); setOffset(0); setSelected(new Set()); }}>
                {[25, 50, 100].map((n) => <option key={n} value={n}>{n} per page</option>)}
              </select>
              <button className="btn h-9 px-2.5" aria-label="Previous page" disabled={offset === 0 || state.loading} onClick={() => { setOffset(Math.max(0, offset - size)); setSelected(new Set()); }}><ChevronLeft size={16} /></button>
              <button className="btn h-9 px-2.5" aria-label="Next page" disabled={offset + size >= data.total || state.loading} onClick={() => { setOffset(offset + size); setSelected(new Set()); }}><ChevronRight size={16} /></button>
            </div>
          </div>
        </>
      ) : !state.error && (
        <div className="flex flex-col items-center px-6 py-20 text-center">
          <Bookmark size={30} className="text-muted" strokeWidth={1.5} />
          <p className="mt-4 font-semibold">No saved leads yet</p>
          <p className="mt-1 max-w-sm text-sm text-muted">Run a search, tick the businesses you want to contact, and choose Save selected.</p>
          <a href="#search" className="btn btn-primary mt-6">Find leads</a>
        </div>
      )}
    </>
  );
}
