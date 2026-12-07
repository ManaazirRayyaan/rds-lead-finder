import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import ExportMenu from '../components/ExportMenu';
import { loadVisibleDetails, mergeDetailPatches } from '../savedDetails';

const OPTIONAL = [
  ['email', 'Email'], ['website', 'Website URL'], ['rating', 'Rating'],
  ['reviews_count', 'Reviews count'], ['operating_status', 'Operating status'],
  ['address', 'Full address'], ['source', 'Source'], ['created_at', 'Date added'],
];
const SALES = ['New', 'Not Contacted', 'Contacted', 'Follow-up Required', 'Responded', 'Interested',
  'Meeting Scheduled', 'Proposal Sent', 'Negotiation', 'Project Finalized', 'Not Interested'];
const STATUS = { OPERATIONAL: 'Operational', CLOSED_TEMPORARILY: 'Temporarily closed',
  CLOSED_PERMANENTLY: 'Permanently closed', FUTURE_OPENING: 'Future opening' };

function value(row, key) {
  const authorized = row.authorized_details?.[key];
  if (authorized !== undefined && authorized !== null && authorized !== '') return authorized;
  if (key === 'phone' && row.phone_display) return row.phone_display;
  if (key === 'email' && row.email_display) return row.email_display;
  const live = row.details_status === 'loaded' ? row.place : null;
  const liveKey = { reviews_count: 'review_count', operating_status: 'business_status',
    address: 'address' }[key] || key;
  return live?.[liveKey] ?? '';
}

function name(row) {
  return value(row, 'name') || (row.details_status === 'loading' ? 'Loading business details…' :
    row.details_status === 'failed' ? 'Business details request failed' : 'Business details unavailable');
}

function site(row) {
  const url = value(row, 'website');
  if (url) return 'Listed';
  const authorizedStatus = row.authorized_details?.website_status;
  if (authorizedStatus === 'not_listed') return 'Not listed';
  return row.details_status === 'loaded' && row.place?.website_availability === 'no_website_reported' ? 'Not listed' : 'Unknown';
}

function extra(row, key) {
  if (key === 'source') return row.authorized_sources?.name || (row.details_status === 'loaded' ? 'Google Maps live' : row.source || '—');
  if (key === 'created_at') return row.created_at ? new Date(row.created_at).toLocaleDateString() : '—';
  if (key === 'operating_status') return STATUS[String(value(row, key)).toUpperCase()] || 'Unknown';
  const result = value(row, key);
  return result === '' || result == null ? '—' : String(result);
}

export default function CompaniesList({ notify, canExport = false, refreshKey = 0 }) {
  const [filters, setFilters] = useState({ q: '', category: '', city: '', sales_status: '', sort: 'newest' });
  const [limit, setLimit] = useState(25);
  const [page, setPage] = useState(0);
  const [data, setData] = useState({ total: 0, items: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(new Set());
  const [optional, setOptional] = useState([]);
  const [retrying, setRetrying] = useState(new Set());
  const [version, setVersion] = useState(0);
  const requestId = useRef(0);
  const controller = useRef(null);

  const refresh = useCallback(() => setVersion((current) => current + 1), []);
  const change = (key, incoming) => {
    setFilters((current) => ({ ...current, [key]: incoming }));
    setPage(0);
    setSelected(new Set());
  };

  useEffect(() => {
    const id = ++requestId.current;
    controller.current?.abort();
    const nextController = new AbortController();
    controller.current = nextController;
    setLoading(true);
    setError('');
    const params = new URLSearchParams({ limit: String(limit), offset: String(page * limit), ...filters });
    void api(`/api/crm/workspace?${params}`, { signal: nextController.signal }).then(async (result) => {
      if (id !== requestId.current) return;
      const items = result.items.map((row) => ({ ...row, details_status: row.place_id ? 'loading' : 'unavailable' }));
      setData({ ...result, items });
      setLoading(false);
      const linked = items.filter((row) => row.place_id);
      if (!linked.length) return;
      await loadVisibleDetails({ items: linked, signal: nextController.signal,
        isCurrent: () => id === requestId.current,
        requestBatch: (ids, signal) => api('/api/crm/workspace/live', {
          method: 'POST', body: { company_ids: ids }, signal,
        }),
        onProgress: (patches) => setData((current) => id === requestId.current ?
          { ...current, items: mergeDetailPatches(current.items, patches) } : current),
      });
    }).catch((reason) => {
      if (id === requestId.current && reason.name !== 'AbortError') {
        setError(reason.message);
        setLoading(false);
      }
    });
    return () => { if (requestId.current === id) requestId.current = id + 1; nextController.abort(); };
  }, [filters, page, limit, refreshKey, version]);

  const retry = async (row) => {
    if (retrying.has(row.id) || !['failed', 'unavailable'].includes(row.details_status)) return;
    const id = requestId.current;
    setRetrying((current) => new Set([...current, row.id]));
    setData((current) => ({ ...current, items: mergeDetailPatches(current.items, [{
      id: row.id, requested_place_id: row.place_id, details_status: 'loading', error: '',
    }]) }));
    try {
      await loadVisibleDetails({ items: [row], signal: controller.current?.signal,
        isCurrent: () => id === requestId.current,
        requestBatch: (ids, signal) => api('/api/crm/workspace/live', {
          method: 'POST', body: { company_ids: ids }, signal,
        }),
        onProgress: (patches) => setData((current) => id === requestId.current ?
          { ...current, items: mergeDetailPatches(current.items, patches) } : current),
      });
    } finally {
      setRetrying((current) => { const next = new Set(current); next.delete(row.id); return next; });
    }
  };

  const rows = data.items;
  const allSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const currentIds = useMemo(() => rows.map((row) => row.id), [rows]);
  const commonExport = { q: filters.q, category: filters.category, city: filters.city,
    sales_status: filters.sales_status };
  const scopes = [
    { label: 'All CRM-filtered companies', scope: 'companies', count: data.total, ...commonExport },
    { label: 'Current page', scope: 'companies_selected', count: rows.length, company_ids: currentIds },
    { label: 'Selected companies', scope: 'companies_selected', count: selected.size, company_ids: [...selected] },
  ];
  const check = (row) => <input type="checkbox" aria-label={`Select ${name(row)}`} checked={selected.has(row.id)}
    onChange={(event) => setSelected((current) => {
      const next = new Set(current);
      if (event.target.checked) next.add(row.id); else next.delete(row.id);
      return next;
    })} />;
  const detailState = (row) => row.place_id ? <span className="block text-xs text-muted">
    {row.authorized_details?.name ? `${row.authorized_sources?.name || 'Authorized CRM data'} · retained` :
      row.details_status === 'loading' ? 'Loading Google details…' :
        row.details_status === 'loaded' ? 'Google Maps live · display only' :
          row.details_status === 'failed' ? `Request failed${row.error ? `: ${row.error}` : ''}` : 'Listing unavailable'}
    {['failed', 'unavailable'].includes(row.details_status) && <button className="ml-2 underline"
      disabled={retrying.has(row.id)} onClick={() => retry(row)}>Retry details</button>}
  </span> : null;

  return <section className="min-w-0 space-y-4" aria-label="Companies list">
    <div className="panel grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
      <label><span className="label">Search CRM fields</span><input className="field" type="search" value={filters.q}
        onChange={(event) => change('q', event.target.value)} placeholder="Name, phone, Place ID…" /></label>
      <label><span className="label">Category</span><input className="field" value={filters.category}
        onChange={(event) => change('category', event.target.value)} /></label>
      <label><span className="label">City</span><input className="field" value={filters.city}
        onChange={(event) => change('city', event.target.value)} /></label>
      <label><span className="label">Sales status</span><select className="field" value={filters.sales_status}
        onChange={(event) => change('sales_status', event.target.value)}><option value="">All statuses</option>
        {SALES.map((status) => <option key={status}>{status}</option>)}</select></label>
      <label><span className="label">Sort stored CRM fields</span><select className="field" value={filters.sort}
        onChange={(event) => change('sort', event.target.value)}>{[
          ['newest', 'Newest'], ['oldest', 'Oldest'], ['name_asc', 'Name A–Z'], ['name_desc', 'Name Z–A'],
          ['status', 'Sales status'], ['city', 'City'],
        ].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label><span className="label">Rows per page</span><select className="field" value={limit}
        onChange={(event) => { setLimit(Number(event.target.value)); setPage(0); setSelected(new Set()); }}>
        {[10, 25, 50, 100].map((count) => <option key={count}>{count}</option>)}</select></label>
      <div className="flex flex-wrap items-end gap-2 sm:col-span-2"><button className="btn" onClick={refresh}>Refresh</button>
        <button className="btn" onClick={() => { setFilters({ q: '', category: '', city: '', sales_status: '', sort: 'newest' }); setPage(0); setSelected(new Set()); }}>Clear filters</button>
        {canExport && <ExportMenu notify={notify} scopes={scopes} note="Exports include CRM-owned or independently licensed fields only. Google Maps live listing details stay in the app; Place-ID-only records cannot become complete files without an authorized source." />}
      </div>
    </div>
    <details className="panel p-3 text-sm"><summary className="cursor-pointer">Optional columns</summary>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2">{OPTIONAL.map(([key, label]) => <label key={key} className="flex items-center gap-2">
        <input type="checkbox" checked={optional.includes(key)} onChange={(event) => setOptional((current) => event.target.checked ? [...current, key] : current.filter((item) => item !== key))} />{label}</label>)}</div>
    </details>
    {error && <p role="alert" className="panel p-4 text-sm text-accent">{error} <button className="underline" onClick={refresh}>Retry</button></p>}
    <p className="text-sm text-muted">{loading ? 'Loading companies…' : `${data.total} companies · ${rows.filter((row) => row.details_status === 'loaded').length} live details loaded on this page`}</p>
    {!loading && !error && !rows.length && <p className="panel p-8 text-sm text-muted">No companies match these CRM filters.</p>}
    {rows.length > 0 && <><div className="hidden max-w-full overflow-x-auto rounded-xl border border-line lg:block">
      <table className="w-full min-w-max text-left text-sm"><thead className="bg-surface"><tr className="border-b border-line text-xs text-muted">
        <th className="p-3"><input type="checkbox" aria-label="Select visible companies" checked={allSelected}
          onChange={(event) => setSelected(event.target.checked ? new Set(currentIds) : new Set())} /></th>
        {['Business name', 'Category', 'Phone number', 'City', 'Website status', 'CRM sales status',
          ...OPTIONAL.filter(([key]) => optional.includes(key)).map(([, label]) => label), 'Actions'].map((label) => <th key={label} className="p-3 font-semibold">{label}</th>)}
      </tr></thead><tbody>{rows.map((row) => <tr key={row.id} className="border-b border-line/70 align-top">
        <td className="p-3">{check(row)}</td>
        <td className="max-w-64 p-3"><a className="break-words font-semibold text-accent hover:underline" href={`#companies/${row.id}`}>{name(row)}</a>{detailState(row)}</td>
        <td className="max-w-40 break-words p-3">{value(row, 'category') || '—'}</td>
        <td className="p-3">{value(row, 'phone') || '—'}</td>
        <td className="p-3">{value(row, 'city') || '—'}</td>
        <td className="p-3">{site(row)}</td><td className="p-3">{row.sales_status || 'New'}</td>
        {OPTIONAL.filter(([key]) => optional.includes(key)).map(([key]) => <td key={key} className="max-w-48 break-words p-3">{extra(row, key)}</td>)}
        <td className="p-3"><a className="text-accent underline" href={`#companies/${row.id}`}>Open CRM profile</a></td>
      </tr>)}</tbody></table></div>
      <div className="space-y-3 lg:hidden">{rows.map((row) => <article key={row.id} className="panel min-w-0 space-y-2 p-4">
        <div className="flex items-start gap-3">{check(row)}<div className="min-w-0"><a className="break-words font-semibold text-accent" href={`#companies/${row.id}`}>{name(row)}</a>{detailState(row)}</div></div>
        <p className="text-sm">{value(row, 'category') || 'Category unavailable'} · {value(row, 'city') || 'City unavailable'}</p>
        <p className="break-all text-sm">Phone: {value(row, 'phone') || '—'} · Website: {site(row)}</p>
        <p className="text-sm">Sales status: {row.sales_status || 'New'}</p>
        {OPTIONAL.filter(([key]) => optional.includes(key)).map(([key, label]) => <p key={key} className="break-words text-sm">{label}: {extra(row, key)}</p>)}
        <a className="text-sm text-accent underline" href={`#companies/${row.id}`}>Open CRM profile</a>
      </article>)}</div></>}
    <div className="flex flex-wrap items-center justify-between gap-3 text-sm"><span className="text-muted">Showing {data.total ? page * limit + 1 : 0}–{Math.min((page + 1) * limit, data.total)} of {data.total}</span>
      <div className="flex gap-2"><button className="btn" disabled={page === 0 || loading} onClick={() => { setPage((current) => current - 1); setSelected(new Set()); }}>Previous</button>
        <button className="btn" disabled={(page + 1) * limit >= data.total || loading} onClick={() => { setPage((current) => current + 1); setSelected(new Set()); }}>Next</button></div></div>
    <p className="text-xs text-muted">Live Google Maps fields are display-only and cannot be exported or used to personalize outreach. Search and sort operate on stored CRM fields; live listing names are resolved for the visible page.</p>
  </section>;
}
