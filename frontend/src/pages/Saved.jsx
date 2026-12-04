import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Bookmark, ChevronLeft, ChevronRight, Loader2, RefreshCw, Trash2 } from 'lucide-react';
import { api } from '../api';
import LeadTable from '../components/LeadTable';
import ExportMenu from '../components/ExportMenu';
import PageHeader from '../components/PageHeader';
import BulkImportToolbar from '../components/BulkImportToolbar';

export default function Saved({ notify, onChanged, onAddToCRM, canDelete = false }) {
  const [size, setSize] = useState(25);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [data, setData] = useState({ total: 0, items: [], offset: 0, size: 25 });
  const [state, setState] = useState({ loading: true, error: '' });
  const [enriching, setEnriching] = useState(false);
  const [detailsError, setDetailsError] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [selected, setSelected] = useState(new Set());
  const [allMatching, setAllMatching] = useState(false);
  const loadRequest = useRef(0);
  const controllerRef = useRef(null);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const enrich = useCallback(async (items, requestId, signal) => {
    if (!items.length) return;
    setEnriching(true);
    setDetailsError('');
    try {
      for (let start = 0; start < items.length; start += 10) {
        const batch = items.slice(start, start + 10);
        const result = await api('/api/leads/details', { method: 'POST', body: { lead_ids: batch.map((item) => item.id) }, signal });
        if (requestId !== loadRequest.current) return;
        const byId = new Map(result.items.map((item) => [item.id, item]));
        setData((current) => ({ ...current, items: current.items.map((item) => byId.has(item.id) ? { ...item, ...byId.get(item.id) } : item) }));
      }
    } catch (error) {
      if (error.name !== 'AbortError' && requestId === loadRequest.current) setDetailsError(error.message);
    } finally {
      if (requestId === loadRequest.current) setEnriching(false);
    }
  }, []);

  const load = useCallback(async () => {
    const requestId = ++loadRequest.current;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setState({ loading: true, error: '' });
    setEnriching(false);
    setDetailsError('');
    try {
      const params = new URLSearchParams({ limit: String(size), offset: String(offset), q: debouncedQuery });
      const d = await api(`/api/leads?${params}`, { signal: controller.signal });
      if (requestId !== loadRequest.current) return;
      if (!d.items.length && offset > 0) { setOffset(Math.max(0, offset - size)); return; }
      setData({ ...d, offset, size });
      setState({ loading: false, error: '' });
      void enrich(d.items.filter((item) => !Object.hasOwn(item, 'place')).slice(0, 10), requestId, controller.signal);
    } catch (e) {
      if (e.name !== 'AbortError' && requestId === loadRequest.current) setState({ loading: false, error: e.message });
    }
  }, [size, offset, debouncedQuery, enrich]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => () => { ++loadRequest.current; controllerRef.current?.abort(); }, []);

  const remaining = data.items.filter((item) => !Object.hasOwn(item, 'place'));
  const loadRemaining = () => {
    if (!enriching && remaining.length && controllerRef.current) {
      void enrich(remaining, loadRequest.current, controllerRef.current.signal);
    }
  };

  const rows = useMemo(() => data.items.map((it) => ({
    key: it.place_id, id: it.id, company_id: it.company_id, notes: it.notes, stale: !!it.stale, error: it.error,
    place_id: it.place_id, details_pending: !Object.hasOwn(it, 'place'), name: it.place?.name || it.company_name || '', phone: it.place?.phone || '', phone_tel: it.place?.phone_tel || '',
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
      <PageHeader title="Saved leads">Your shortlist appears immediately. Live Google details load for the first 10 listings; load more when you need them.</PageHeader>

      <input className="field mb-5 max-w-sm" type="search" aria-label="Filter saved leads" placeholder="Filter by CRM details or Place ID" value={query} onChange={(e) => { setQuery(e.target.value); setOffset(0); setSelected(new Set()); setAllMatching(false); }} />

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

      {!state.loading && data.items.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-3 text-sm text-muted" role="status">
          {enriching ? <><Loader2 size={16} className="animate-spin" /> Loading live business details…</> : remaining.length ? <>{remaining.length} listing{remaining.length === 1 ? '' : 's'} awaiting live details.</> : 'Live details loaded for this page.'}
          {!enriching && remaining.length > 0 && <button className="btn h-9" onClick={loadRemaining}>Load remaining live details</button>}
          {detailsError && <span className="text-accent">{detailsError} Try loading the remaining details again.</span>}
        </div>
      )}

      <BulkImportToolbar payload={{ source: 'saved', place_ids: [...selected], all_matching: allMatching, q: debouncedQuery }}
            selectedCount={selected.size} matchingCount={data.total} allMatching={allMatching}
            onSelectAllMatching={() => setAllMatching((value) => !value)}
            onClear={() => { setSelected(new Set()); setAllMatching(false); }} notify={notify}
            onDone={(result) => {
              const companies = new Map(result.items.filter((item) => item.company_id).map((item) => [item.id, item.company_id]));
              setData((current) => ({ ...current, items: current.items.map((item) => companies.has(item.place_id) ? { ...item, company_id: companies.get(item.place_id) } : item) }));
              setSelected(new Set()); setAllMatching(false);
            }} />
      {(data.total > 0 || state.loading) ? (
        <>
          <LeadTable
            rows={rows}
            loading={state.loading}
            selected={selected}
            setSelected={(next) => { setAllMatching(false); setSelected(next); }}
            onAddToCRM={openOrSaveCRM}
            onNotes={saveNote}
            footer={<>Business data provided by <span translate="no" className="whitespace-nowrap font-normal">Google Maps</span>. Search, filter and sort apply to the leads on this page.</>}
            empty={null}
            actions={(visibleRows) => <>
              <button className="btn" onClick={load} disabled={state.loading} aria-label="Refresh saved leads">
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
              <select id="size" className="field h-9 w-auto" value={size} disabled={state.loading} onChange={(e) => { setSize(Number(e.target.value)); setOffset(0); }}>
                {[25, 50, 100].map((n) => <option key={n} value={n}>{n} per page</option>)}
              </select>
              <button className="btn h-9 px-2.5" aria-label="Previous page" disabled={offset === 0 || state.loading} onClick={() => setOffset(Math.max(0, offset - size))}><ChevronLeft size={16} /></button>
              <button className="btn h-9 px-2.5" aria-label="Next page" disabled={offset + size >= data.total || state.loading} onClick={() => setOffset(offset + size)}><ChevronRight size={16} /></button>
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
