import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDownAZ, ArrowUpAZ, ArrowUpDown, ExternalLink, Search as SearchIcon, SearchX, Star } from 'lucide-react';

const FILTERS = [['all', 'All shown'], ['with', 'With website'], ['without', 'No website reported']];
const STATUS_LABELS = { OPERATIONAL: 'Operational', CLOSED_TEMPORARILY: 'Temporarily closed', CLOSED_PERMANENTLY: 'Permanently closed', FUTURE_OPENING: 'Future opening', UNKNOWN: 'Unknown' };

function Skeleton({ columns }) {
  return Array.from({ length: 6 }).map((_, i) => (
    <tr key={i} className="border-t border-line">
      {Array.from({ length: columns }).map((__, j) => (
        <td key={j} className="px-4 py-4"><div className="h-3.5 rounded bg-ink/10 motion-safe:animate-pulse" style={{ width: `${55 + ((i * 7 + j * 13) % 40)}%` }} /></td>
      ))}
    </tr>
  ));
}

const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; } };

function NotesInput({ row, onNotes }) {
  const [value, setValue] = useState(row.notes || '');
  const [saving, setSaving] = useState(false);
  useEffect(() => { setValue(row.notes || ''); }, [row.key, row.notes]);

  const save = async () => {
    if (saving || value === row.notes) return;
    setSaving(true);
    try {
      await onNotes(row, value);
    } catch {
      setValue(row.notes || '');
    } finally {
      setSaving(false);
    }
  };

  return (
    <input
      className="field h-9 min-w-0 w-full"
      value={value}
      placeholder="Add a note"
      aria-label={`Notes for ${row.name || row.key}`}
      maxLength={5000}
      disabled={saving}
      aria-busy={saving}
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => { void save(); }}
    />
  );
}

function detailTitle(row) {
  if (row.details_status === 'loading') return row.name || 'Loading details…';
  if (row.details_status === 'unavailable') return row.name || 'Details unavailable';
  if (row.details_status === 'failed') return row.name || 'Details request failed';
  if (row.stale) return 'Listing no longer found on Google';
  if (row.error) return `Couldn’t load: ${row.error}`;
  return row.name || 'Unnamed business';
}

function DetailsNote({ row, onRetryDetails, busy }) {
  if (!row.details_status || row.details_status === 'loaded') return null;
  return <span className={`mt-1 block text-xs ${row.details_status === 'failed' ? 'text-accent' : 'text-muted'}`}>
    {row.details_status === 'loading' ? 'Loading details' : row.details_status === 'unavailable'
      ? 'Details unavailable from Google' : `Request failed${row.error ? `: ${row.error}` : ''}`}
    {row.details_status === 'failed' && onRetryDetails && <button type="button" className="ml-2 underline disabled:opacity-50"
      disabled={busy} onClick={() => onRetryDetails(row)} aria-label={`Retry details for ${row.name || row.place_id}`}>Retry details</button>}
  </span>;
}

export default function LeadTable({ rows, selected, setSelected, savedIds, loading, onNotes, onAddToCRM, onRetryDetails, retryDetailsBusy = false, empty, actions, footer }) {
  const [q, setQ] = useState('');
  const [site, setSite] = useState('all');
  const [sort, setSort] = useState('none');
  const [savingCRM, setSavingCRM] = useState(new Set());
  const savingRef = useRef(new Set());
  const allRef = useRef(null);

  const live = rows.filter((r) => !r.stale && !r.error && !r.details_pending);
  const withSite = live.filter((r) => r.website_availability === 'has_website').length;
  const noSite = live.filter((r) => r.website_availability === 'no_website_reported').length;

  const visible = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let out = rows.filter((r) => {
      if (site === 'with' && r.website_availability !== 'has_website') return false;
      if (site === 'without' && r.website_availability !== 'no_website_reported') return false;
      if (!needle) return true;
      return [r.name, r.address, r.phone, r.website, r.notes, STATUS_LABELS[r.business_status]].some((v) => (v || '').toLowerCase().includes(needle));
    });
    if (sort !== 'none') {
      out = [...out].sort((a, b) => a.name.localeCompare(b.name) * (sort === 'asc' ? 1 : -1));
    }
    return out;
  }, [rows, q, site, sort]);

  const selectedVisible = visible.filter((r) => selected.has(r.key)).length;
  useEffect(() => {
    if (allRef.current) allRef.current.indeterminate = selectedVisible > 0 && selectedVisible < visible.length;
  }, [selectedVisible, visible.length]);

  const toggle = (key) => setSelected((s) => { const n = new Set(s); n.has(key) ? n.delete(key) : n.add(key); return n; });
  const toggleAll = () => setSelected((s) => {
    const n = new Set(s);
    if (selectedVisible === visible.length) visible.forEach((r) => n.delete(r.key));
    else visible.forEach((r) => n.add(r.key));
    return n;
  });
  const handleCRM = async (row) => {
    if (savingRef.current.has(row.key)) return;
    savingRef.current.add(row.key);
    setSavingCRM((current) => new Set([...current, row.key]));
    try { await onAddToCRM(row); }
    catch { /* Parent displays the error notification. */ }
    finally { savingRef.current.delete(row.key); setSavingCRM((current) => { const next = new Set(current); next.delete(row.key); return next; }); }
  };
  const SortIcon = sort === 'asc' ? ArrowDownAZ : sort === 'desc' ? ArrowUpAZ : ArrowUpDown;
  const nextSort = { none: 'asc', asc: 'desc', desc: 'none' }[sort];

  return (
    <section aria-label="Leads">
      <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-1 text-sm">
        <span><b className="font-semibold">{live.length}</b> <span className="text-muted">businesses</span></span>
        <span><b className="font-semibold">{withSite}</b> <span className="text-muted">with a website</span></span>
        <span><b className="font-semibold text-accent">{noSite}</b> <span className="text-muted">with no website reported</span></span>
        {live.length - withSite - noSite > 0 && <span><b className="font-semibold">{live.length - withSite - noSite}</b> <span className="text-muted">website status unknown</span></span>}
      </div>

      <div className="mb-3 grid min-w-0 gap-2.5 sm:flex sm:flex-wrap sm:items-center">
        <div className="relative min-w-0 flex-1 sm:min-w-[200px] sm:max-w-xs">
          <SearchIcon size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input className="field pl-9" placeholder="Search these results" aria-label="Search within results" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="grid grid-cols-3 rounded-lg border border-line bg-surface p-0.5 sm:flex" role="group" aria-label="Website filter">
          {FILTERS.map(([id, label]) => (
            <button key={id} onClick={() => setSite(id)} aria-pressed={site === id}
              className={`min-h-11 rounded-md px-2 py-1 text-[13px] font-medium leading-tight transition-colors sm:px-3 ${site === id ? 'bg-ink text-bg' : 'text-muted hover:text-ink'}`}>{label}</button>
          ))}
        </div>
        <button className="btn w-full md:hidden" onClick={toggleAll} disabled={!visible.length}>{selectedVisible === visible.length && visible.length ? 'Deselect all shown' : 'Select all shown'}</button>
        <button className="btn w-full sm:w-auto" onClick={() => setSort(nextSort)} aria-label={`Sort by business name: ${sort === 'none' ? 'not sorted' : sort === 'asc' ? 'ascending' : 'descending'}`}>
          <SortIcon size={16} /> Name
        </button>
        <div className="flex min-w-0 flex-wrap items-center gap-2.5 sm:ml-auto">{typeof actions === 'function' ? actions(visible) : actions}</div>
      </div>

      <div className="panel overflow-hidden">
        <div className="divide-y divide-line md:hidden">
          {loading && !rows.length && Array.from({ length: 3 }, (_, i) => <div key={i} className="h-32 animate-pulse bg-ink/[0.03]" />)}
          {visible.map((r) => (
            <article key={r.key} className={`min-w-0 p-4 ${selected.has(r.key) ? 'bg-accent/[0.06]' : ''}`}>
              <div className="flex min-w-0 items-start gap-2">
                <label className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg" aria-label={`Select ${r.name || r.key}`}>
                  <input type="checkbox" className="h-5 w-5 accent-[rgb(var(--accent))]" aria-label={`Select ${r.name || r.key}`} checked={selected.has(r.key)} onChange={() => toggle(r.key)} />
                </label>
                <div className="min-w-0 flex-1 pt-2">
                  <p className="break-words font-semibold">{detailTitle(r)}</p>
                  <DetailsNote row={r} onRetryDetails={onRetryDetails} busy={retryDetailsBusy} />
                  {savedIds?.has(r.key) && <span className="mt-1 inline-block rounded-full bg-accent/10 px-2 py-0.5 text-xs font-medium text-accent">Saved</span>}
                </div>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
                <div className="min-w-0"><dt className="text-muted">Phone</dt><dd className="break-words">{r.phone ? <a className="text-accent underline" href={`tel:${r.phone_tel || r.phone}`}>{r.phone}</a> : '—'}</dd></div>
                <div className="min-w-0"><dt className="text-muted">Website</dt><dd className="break-normal">{r.website_availability === 'has_website' ? <a className="break-all text-accent underline" href={r.website} target="_blank" rel="noopener noreferrer">{host(r.website)}</a> : r.website_availability === 'no_website_reported' ? 'No website reported' : 'Unknown'}</dd></div>
                <div><dt className="text-muted">Rating</dt><dd>{typeof r.rating === 'number' ? `${r.rating.toFixed(1)} / 5` : '—'}</dd></div>
                <div><dt className="text-muted">Reviews</dt><dd>{typeof r.review_count === 'number' ? r.review_count.toLocaleString() : '—'}</dd></div>
                <div className="col-span-2"><dt className="text-muted">Status</dt><dd>{STATUS_LABELS[r.business_status] || 'Unknown'}</dd></div>
                <div className="col-span-2"><dt className="text-muted">Address</dt><dd className="break-words">{r.address || '—'}</dd></div>
              </dl>
              <div className="mt-4 flex flex-wrap gap-2">
                <a className="btn" href={r.maps_url} target="_blank" rel="noopener noreferrer">Google Maps <ExternalLink size={15} /></a>
                {onAddToCRM && <button className={`btn min-w-[145px] justify-center ${r.company_id ? '' : 'btn-primary'}`} disabled={savingCRM.has(r.key)} onClick={() => handleCRM(r)}>{savingCRM.has(r.key) ? 'Saving…' : r.company_id ? 'Open CRM Profile' : '+ Save to CRM'}</button>}
              </div>
              {onNotes && <div className="mt-3"><NotesInput row={r} onNotes={onNotes} /></div>}
            </article>
          ))}
        </div>
        <div className="hidden overflow-x-auto md:block" tabIndex={0} aria-label="Scrollable leads table">
          <table className="w-full min-w-[1500px] border-collapse text-left text-sm">
            <thead>
              <tr className="text-xs text-muted">
                <th className="w-12 px-4 py-3"><input ref={allRef} type="checkbox" className="h-4 w-4 accent-[rgb(var(--accent))]" aria-label="Select all visible"
                  checked={visible.length > 0 && selectedVisible === visible.length} onChange={toggleAll} disabled={!visible.length} /></th>
                <th className="px-4 py-3 font-medium" aria-sort={sort === 'asc' ? 'ascending' : sort === 'desc' ? 'descending' : 'none'}>Business name</th>
                <th className="px-4 py-3 font-medium">Phone</th>
                <th className="px-4 py-3 font-medium">Website</th>
                <th className="px-4 py-3 font-medium">Rating</th>
                <th className="px-4 py-3 font-medium">Reviews</th>
                <th className="px-4 py-3 font-medium">Business status</th>
                <th className="px-4 py-3 font-medium">Address</th>
                <th className="px-4 py-3 font-medium">Google Maps</th>
                {onAddToCRM && <th className="px-4 py-3 font-medium">CRM</th>}
                {onNotes && <th className="px-4 py-3 font-medium">Notes</th>}
              </tr>
            </thead>
            <tbody>
              {loading && !rows.length && <Skeleton columns={9 + (onNotes ? 1 : 0) + (onAddToCRM ? 1 : 0)} />}
              {visible.map((r) => (
                <tr key={r.key} className={`border-t border-line transition-colors hover:bg-ink/[0.03] ${selected.has(r.key) ? 'bg-accent/[0.06]' : ''}`}>
                  <td className="px-4 py-3.5"><input type="checkbox" className="h-4 w-4 accent-[rgb(var(--accent))]" aria-label={`Select ${r.name || r.key}`} checked={selected.has(r.key)} onChange={() => toggle(r.key)} /></td>
                  <td className="min-w-[210px] max-w-[260px] break-words px-4 py-3.5">
                    <span className={r.details_status === 'failed' || r.details_status === 'unavailable' || r.stale || r.error ? 'text-muted' : 'font-semibold'}>{detailTitle(r)}</span>
                    <DetailsNote row={r} onRetryDetails={onRetryDetails} busy={retryDetailsBusy} />
                    {savedIds?.has(r.key) && <span className="ml-2 rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-medium text-accent">Saved</span>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    {r.phone ? <a className="hover:text-accent hover:underline" href={`tel:${r.phone_tel || r.phone}`}>{r.phone}</a> : <span className="text-muted">—</span>}
                  </td>
                  <td className="min-w-[170px] max-w-[220px] px-4 py-3.5">
                    {r.website_availability === 'has_website' ? <a className="block truncate text-accent hover:underline" href={r.website} target="_blank" rel="noopener noreferrer" title={r.website}>{host(r.website)}</a>
                      : r.stale || r.error ? <span className="text-muted">—</span>
                      : r.website_availability === 'no_website_reported' ? <span className="inline-flex min-w-max whitespace-nowrap rounded-full bg-accent/10 px-2.5 py-1 text-xs font-medium text-accent">No website reported</span>
                      : <span className="text-muted">Unknown</span>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    {typeof r.rating === 'number' ? (
                      <span className="inline-flex items-center gap-1.5" aria-label={`Rated ${r.rating.toFixed(1)} out of 5`}>
                        <Star size={14} className="fill-amber-500 text-amber-500" aria-hidden="true" />
                        {r.rating.toFixed(1)}
                      </span>
                    ) : <span className="text-muted">—</span>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    {typeof r.review_count === 'number' ? r.review_count.toLocaleString() : <span className="text-muted">—</span>}
                  </td>
                  <td className="min-w-[150px] whitespace-nowrap px-4 py-3.5 text-muted">{STATUS_LABELS[r.business_status] || 'Unknown'}</td>
                  <td className="max-w-[300px] px-4 py-3.5 text-muted"><span className="line-clamp-2" title={r.address}>{r.address || '—'}</span></td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <a className="inline-flex items-center gap-1.5 hover:text-accent hover:underline" href={r.maps_url} target="_blank" rel="noopener noreferrer">
                      Open <ExternalLink size={13} />
                    </a>
                  </td>
                  {onAddToCRM && <td className="min-w-[165px] whitespace-nowrap px-4 py-3.5"><button className="btn h-9 min-w-[145px] justify-center" disabled={savingCRM.has(r.key)} onClick={() => handleCRM(r)}>{savingCRM.has(r.key) ? 'Saving…' : r.company_id ? 'Open CRM Profile' : '+ Save to CRM'}</button></td>}
                  {onNotes && (
                    <td className="min-w-[220px] max-w-[260px] px-4 py-2.5">
                      <NotesInput row={r} onNotes={onNotes} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!loading && !visible.length && (
          <div className="flex flex-col items-center px-6 py-16 text-center">
            <SearchX size={28} className="text-muted" strokeWidth={1.5} />
            {rows.length ? (
              <>
                <p className="mt-4 font-semibold">No matches</p>
                <p className="mt-1 text-sm text-muted">Clear the search or website filter to see all {rows.length} results.</p>
              </>
            ) : empty}
          </div>
        )}
        <div className="border-t border-line px-4 py-3 text-xs text-muted">
          {footer || <>Business data provided by <span translate="no" className="whitespace-nowrap font-normal">Google Maps</span>.</>}
        </div>
      </div>
    </section>
  );
}
