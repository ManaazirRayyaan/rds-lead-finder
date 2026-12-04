import { useCallback, useEffect, useMemo, useState } from 'react';
import { Database, Loader2, Search, UploadCloud } from 'lucide-react';
import { api, uploadDataset } from '../api';
import ExportMenu from '../components/ExportMenu';
import PageHeader from '../components/PageHeader';
import BulkImportToolbar from '../components/BulkImportToolbar';
import OvertureDiscovery from './OvertureDiscovery';

const INITIAL = { name: '', dataset_id: '', target_count: 500, keyword: '', categories: '', country: '', state: '', district: '', cities: '', excluded_cities: '', website_status: 'all', business_status: 'operational_only', min_rating: '', max_rating: '', min_reviews: '', max_reviews: '' };
const field = (label, value, onChange, props = {}) => <label className="block min-w-0 text-sm"><span className="label">{label}</span><input className="field" value={value} onChange={(e) => onChange(e.target.value)} {...props} /></label>;
const list = (text) => text.split(',').map((part) => part.trim()).filter(Boolean);
const number = (text) => text === '' ? null : Number(text);

export default function BulkDiscovery({ notify }) {
  const [datasets, setDatasets] = useState([]);
  const [tab, setTab] = useState('discover');
  const [campaigns, setCampaigns] = useState([]);
  const [providers, setProviders] = useState([]);
  const [geography, setGeography] = useState([]);
  const [file, setFile] = useState(null);
  const [importForm, setImportForm] = useState({ name: '', source: '', rights_statement: '', storage_permitted: false, export_permitted: false });
  const [form, setForm] = useState(INITIAL);
  const [estimate, setEstimate] = useState(null);
  const [approved, setApproved] = useState(false);
  const [currentId, setCurrentId] = useState(null);
  const [current, setCurrent] = useState(null);
  const [results, setResults] = useState({ items: [], total: 0 });
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('name');
  const [websiteFilter, setWebsiteFilter] = useState('all');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [allMatching, setAllMatching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const importedDatasets = datasets.filter((dataset) => dataset.provider !== 'overture');
  const selectedDataset = importedDatasets.find((dataset) => dataset.id === Number(form.dataset_id));
  const update = (key) => (value) => { setForm((old) => ({ ...old, [key]: value })); setEstimate(null); setApproved(false); };

  const reload = useCallback(async () => {
    const [d, c, p] = await Promise.all([api('/api/bulk/datasets'), api('/api/bulk/campaigns'), api('/api/bulk/providers')]);
    setDatasets(d); setCampaigns(c); setProviders(p);
  }, []);
  useEffect(() => { void reload().catch((e) => setError(e.message)); }, [reload]);
  useEffect(() => {
    if (!form.dataset_id) { setGeography([]); return; }
    void api(`/api/bulk/datasets/${form.dataset_id}/geography`).then(setGeography).catch((e) => setError(e.message));
  }, [form.dataset_id]);

  const loadCurrent = useCallback(async () => {
    if (!currentId) return;
    const [campaign, page] = await Promise.all([
      api(`/api/bulk/campaigns/${currentId}`),
      api(`/api/bulk/campaigns/${currentId}/results?${new URLSearchParams({ q: query, sort, website_status: websiteFilter, limit: '25', offset: String(offset) })}`),
    ]);
    setCurrent(campaign); setResults(page);
    setCampaigns((old) => old.map((item) => item.id === campaign.id ? campaign : item));
  }, [currentId, offset, query, sort, websiteFilter]);
  useEffect(() => { void loadCurrent().catch((e) => setError(e.message)); }, [loadCurrent]);
  useEffect(() => {
    if (!currentId || !['queued', 'running'].includes(current?.status)) return;
    const timer = setInterval(() => { void loadCurrent().catch((e) => setError(e.message)); }, 3000);
    return () => clearInterval(timer);
  }, [current?.status, currentId, loadCurrent]);

  const geos = useMemo(() => ({
    countries: [...new Set(geography.map((row) => row.country).filter(Boolean))],
    states: [...new Set(geography.filter((row) => !form.country || row.country === form.country).map((row) => row.state).filter(Boolean))],
    districts: [...new Set(geography.filter((row) => row.country === form.country && row.state === form.state).map((row) => row.district).filter(Boolean))],
    cities: [...new Set(geography.filter((row) => (!form.country || row.country === form.country) && (!form.state || row.state === form.state)).map((row) => row.city).filter(Boolean))],
  }), [geography, form.country, form.state]);
  const payload = () => ({ name: form.name || `${form.country || 'Dataset'} business search`, dataset_id: Number(form.dataset_id), target_count: Number(form.target_count), max_api_budget: 0,
    filters: { keyword: form.keyword.trim(), categories: list(form.categories), country: form.country.trim(), state: form.state.trim(), district: form.district.trim(), cities: list(form.cities), excluded_cities: list(form.excluded_cities), website_status: form.website_status, business_status: form.business_status, min_rating: number(form.min_rating), max_rating: number(form.max_rating), min_reviews: number(form.min_reviews), max_reviews: number(form.max_reviews) } });
  const act = async (fn) => { setBusy(true); setError(''); try { await fn(); } catch (e) { setError(e.message); notify(e.message, 'error'); } finally { setBusy(false); } };
  const importFile = (event) => { event.preventDefault(); void act(async () => {
    if (!file || file.size > 4_000_000) throw new Error('Choose a CSV/XLSX file below 4 MB.');
    if (!importForm.storage_permitted || !importForm.export_permitted) throw new Error('Confirm that you have rights to store and export these independent business details.');
    const result = await uploadDataset(file, importForm);
    notify(`Imported ${result.records_count} businesses; ${result.duplicates_skipped} duplicates skipped.`);
    setFile(null); setImportForm({ name: '', source: '', rights_statement: '', storage_permitted: false, export_permitted: false });
    await reload(); setForm((old) => ({ ...old, dataset_id: String(result.id) }));
  }); };
  const estimateJob = (event) => { event.preventDefault(); void act(async () => { const result = await api('/api/bulk/campaigns/estimate', { method: 'POST', body: payload() }); setEstimate(result); setApproved(false); }); };
  const start = () => { void act(async () => { const result = await api('/api/bulk/campaigns', { method: 'POST', body: { ...payload(), approve_estimate: approved } }); await reload(); setCurrentId(result.id); setCurrent(result); setSelected(new Set()); notify('Bulk discovery queued. You can leave this page.'); }); };
  const action = (kind) => { void act(async () => { const result = await api(`/api/bulk/campaigns/${currentId}/action`, { method: 'POST', body: { action: kind } }); setCurrent(result); await reload(); notify(`Campaign ${result.status}.`); }); };
  const allPageIds = results.items.map((row) => row.id);
  const allPageSelected = allPageIds.length > 0 && allPageIds.every((id) => selected.has(id));
  const togglePage = () => setSelected((old) => { const next = new Set(old); allPageIds.forEach((id) => allPageSelected ? next.delete(id) : next.add(id)); return next; });
  const toggle = (id) => setSelected((old) => { const next = new Set(old); next.has(id) ? next.delete(id) : next.add(id); return next; });

  return <>
    <PageHeader title="Bulk Lead Discovery">Discover businesses from Overture Places or search your own licensed dataset.</PageHeader>
    {error && <div className="panel mb-5 border-red-500/40 p-4 text-sm text-red-700" role="alert">{error}</div>}
    <div className="mb-5 flex flex-wrap gap-2" role="tablist" aria-label="Bulk discovery mode"><button role="tab" aria-selected={tab === 'discover'} className={`btn ${tab === 'discover' ? 'btn-primary' : ''}`} onClick={() => setTab('discover')}>Discover Businesses</button><button role="tab" aria-selected={tab === 'import'} className={`btn ${tab === 'import' ? 'btn-primary' : ''}`} onClick={() => setTab('import')}>Import Existing Dataset</button></div>
    {tab === 'discover' ? <OvertureDiscovery notify={notify} onStarted={(result) => { void reload().catch((e) => setError(e.message)); setCurrentId(result.id); setCurrent(result); setSelected(new Set()); setOffset(0); }} /> : <div className="grid gap-5 xl:grid-cols-2">
      <section className="panel space-y-4 p-5 md:p-6">
        <div className="flex items-center gap-2"><UploadCloud size={20} /><h2 className="font-semibold">Import your business data</h2></div>
        <p className="text-sm text-muted">CSV or XLSX, up to 4 MB and 20,000 rows. Required: Business Name and Country. Optional: Contact Number, Email, WhatsApp Number, WhatsApp Verified, Website URL, Website Status, Business Category, City, State, District, Full Address, Rating, Reviews Count, Business Status, Google Place ID.</p>
        <form onSubmit={importFile} className="space-y-3">
          {field('Dataset name', importForm.name, (v) => setImportForm({ ...importForm, name: v }), { required: true, maxLength: 150 })}
          {field('Independent data source / licence', importForm.source, (v) => setImportForm({ ...importForm, source: v }), { required: true, maxLength: 255, placeholder: 'RDS customer research or licensed directory' })}
          {field('Your rights statement', importForm.rights_statement, (v) => setImportForm({ ...importForm, rights_statement: v }), { required: true, minLength: 12, maxLength: 1000, placeholder: 'I own this data and may store and export it for CRM use.' })}
          <label className="block text-sm"><span className="label">CSV/XLSX file</span><input type="file" accept=".csv,.xlsx" className="field" onChange={(e) => setFile(e.target.files?.[0] || null)} required /></label>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={importForm.storage_permitted} onChange={(e) => setImportForm({ ...importForm, storage_permitted: e.target.checked })} /> I have the right to store these independent records in RDS CRM.</label>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={importForm.export_permitted} onChange={(e) => setImportForm({ ...importForm, export_permitted: e.target.checked })} /> I have the right to export these fields to CSV/Excel.</label>
          <p className="text-xs text-muted">Do not upload a Google Maps/Places download. The app records your declaration but cannot verify an external licence. Importing a phone number is not WhatsApp or email marketing consent.</p>
          <button className="btn btn-primary" disabled={busy}>{busy ? <Loader2 size={16} className="animate-spin" /> : <UploadCloud size={16} />} Import dataset</button>
        </form>
      </section>
      <section className="panel space-y-4 p-5 md:p-6">
        <div className="flex items-center gap-2"><Search size={20} /><h2 className="font-semibold">Configure a discovery campaign</h2></div>
        <p className="text-sm text-muted">Searches are limited to an imported dataset. Country/state/district/city matching uses the source’s exact values, not external boundary coverage.</p>
        <form onSubmit={estimateJob} className="grid gap-3 sm:grid-cols-2">
          {field('Campaign name', form.name, update('name'), { maxLength: 150, placeholder: 'Maharashtra dental clinics' })}
          <label className="block text-sm"><span className="label">Dataset</span><select className="field" required value={form.dataset_id} onChange={(e) => update('dataset_id')(e.target.value)}><option value="">Choose dataset</option>{importedDatasets.map((row) => <option value={row.id} key={row.id}>{row.name} ({row.records_count})</option>)}</select></label>
          {field('Keyword', form.keyword, update('keyword'), { placeholder: 'Dental clinic' })}
          {field('Categories (comma-separated exact values)', form.categories, update('categories'), { placeholder: 'Dental clinic, Dentist' })}
          <label className="block text-sm"><span className="label">Country</span><select className="field" value={form.country} onChange={(e) => { update('country')(e.target.value); setForm((old) => ({ ...old, country: e.target.value, state: '', district: '', cities: '' })); }}><option value="">All dataset countries</option>{geos.countries.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label className="block text-sm"><span className="label">State / province</span><select className="field" value={form.state} onChange={(e) => { update('state')(e.target.value); setForm((old) => ({ ...old, state: e.target.value, district: '', cities: '' })); }} disabled={!form.country}><option value="">All dataset states</option>{geos.states.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label className="block text-sm"><span className="label">District / county</span><select className="field" value={form.district} onChange={(e) => update('district')(e.target.value)} disabled={!form.state}><option value="">All dataset districts</option>{geos.districts.map((value) => <option key={value}>{value}</option>)}</select></label>
          {field('Cities (comma-separated)', form.cities, update('cities'), { placeholder: geos.cities.slice(0, 3).join(', ') })}
          {field('Exclude cities', form.excluded_cities, update('excluded_cities'))}
          <label className="block text-sm"><span className="label">Website</span><select className="field" value={form.website_status} onChange={(e) => update('website_status')(e.target.value)}><option value="all">All</option><option value="listed">Website listed</option><option value="not_listed">No website listed</option><option value="unknown">Unknown</option></select></label>
          <label className="block text-sm"><span className="label">Business status</span><select className="field" value={form.business_status} onChange={(e) => update('business_status')(e.target.value)}><option value="operational_only">Operational only</option><option value="include_temporary">Include temporarily closed</option><option value="all">All except permanently closed</option></select></label>
          {field('Target maximum (1–5,000)', form.target_count, update('target_count'), { type: 'number', min: 1, max: 5000 })}
          {field('Minimum rating', form.min_rating, update('min_rating'), { type: 'number', min: 0, max: 5, step: 0.1 })}
          {field('Maximum rating', form.max_rating, update('max_rating'), { type: 'number', min: 0, max: 5, step: 0.1 })}
          {field('Minimum reviews', form.min_reviews, update('min_reviews'), { type: 'number', min: 0 })}
          {field('Maximum reviews', form.max_reviews, update('max_reviews'), { type: 'number', min: 0 })}
          <div className="sm:col-span-2"><button className="btn" disabled={!selectedDataset || busy}>Estimate results and cost</button></div>
        </form>
        {estimate && <div className="rounded-lg border border-line p-4 text-sm"><p className="font-medium">{estimate.matching_records} matching records in {selectedDataset?.name}; up to {estimate.available_up_to_target} within your target.</p><p className="mt-1 text-muted">External data API requests: 0 · estimated data API cost: 0. Vercel queue and function usage may be metered. No complete state/country coverage is promised.</p><p className="mt-1 text-xs text-muted">{estimate.geography}</p><label className="mt-3 flex items-center gap-2"><input type="checkbox" checked={approved} onChange={(e) => setApproved(e.target.checked)} /> I approve this zero-data-API-budget search.</label><button className="btn btn-primary mt-3" type="button" disabled={!approved || busy} onClick={start}>Start bulk discovery</button></div>}
      </section>
    </div>}

    <section className="panel mt-5 p-5 md:p-6">
      <div className="mb-4 flex flex-wrap items-center gap-2"><Database size={20} /><h2 className="font-semibold">Campaigns</h2></div>
      {!campaigns.length ? <p className="text-sm text-muted">No campaigns yet. Estimate an Overture search or import a dataset to begin.</p> : <div className="flex flex-wrap gap-2">{campaigns.map((item) => <button key={item.id} type="button" className={`btn ${currentId === item.id ? 'btn-primary' : ''}`} onClick={() => { setCurrentId(item.id); setCurrent(item); setOffset(0); setSelected(new Set()); setAllMatching(false); }}>{item.name} · {item.status} · {item.qualified}</button>)}</div>}
      {current && <div className="mt-5 border-t border-line pt-5">
        <div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold">{current.name}</h3><div className="flex flex-wrap gap-2">{['queued', 'running'].includes(current.status) && <button className="btn" onClick={() => action('pause')}>Pause</button>}{current.status === 'paused' && <button className="btn" onClick={() => action('resume')}>Resume</button>}{current.status === 'failed' && <button className="btn" onClick={() => action('retry')}>Retry</button>}{!['completed', 'cancelled'].includes(current.status) && <button className="btn" onClick={() => action('cancel')}>Cancel</button>}</div></div>
        <p className="mt-2 text-sm text-muted" role="status">Status: {current.status} · {current.provider === 'overture' ? `tiles completed ${current.tile_cursor}/${current.max_tiles} · category candidates examined ${current.examined}` : `examined ${current.examined}/${current.total_source}`} · qualified {current.qualified} · duplicate exclusions {current.duplicates} · target {current.target_count}</p>
        {current.error && <p className="mt-2 text-sm text-red-700">{current.error}</p>}
        <p className="mt-2 text-xs text-muted">Progress is saved in the database. {current.provider === 'overture' ? `Source: Overture Places ${current.provider_release}. Results may be below the target when coverage or the tile budget is exhausted.` : 'Imported searches include only records in the selected file.'}</p>
        <div className="mt-5 flex flex-wrap items-end gap-2">{field('Search results', query, (value) => { setQuery(value); setOffset(0); setSelected(new Set()); setAllMatching(false); }, { type: 'search', placeholder: 'Business, category, city, state' })}<label className="text-sm"><span className="label">Sort</span><select className="field" value={sort} onChange={(e) => { setSort(e.target.value); setOffset(0); }}><option value="name">Name</option><option value="city">City</option><option value="rating">Rating</option><option value="reviews">Reviews</option></select></label><label className="text-sm"><span className="label">Website</span><select className="field" value={websiteFilter} onChange={(e) => { setWebsiteFilter(e.target.value); setOffset(0); setSelected(new Set()); setAllMatching(false); }}><option value="all">All</option><option value="listed">Listed</option><option value="not_listed">Not listed</option><option value="unknown">Unknown</option></select></label></div>
        <BulkImportToolbar payload={{ source: 'bulk', campaign_id: currentId, business_ids: [...selected], all_matching: allMatching, q: query, website_status: websiteFilter }} selectedCount={selected.size} matchingCount={results.total} allMatching={allMatching} onSelectAllMatching={() => setAllMatching((value) => !value)} onClear={() => { setSelected(new Set()); setAllMatching(false); }} notify={notify} onDone={(result) => {
          const companies = new Map(result.items.filter((item) => item.company_id).map((item) => [item.id, item.company_id]));
          setResults((currentResults) => ({ ...currentResults, items: currentResults.items.map((item) => companies.has(item.id) ? { ...item, company_id: companies.get(item.id) } : item) }));
          setSelected(new Set()); setAllMatching(false);
        }}>
          <ExportMenu notify={notify} scopes={[allMatching ? { label: 'All filtered businesses', scope: 'bulk_filtered', count: results.total, campaign_id: currentId, q: query, website_status: websiteFilter } : { label: 'Selected businesses', scope: 'bulk_selected', count: selected.size, campaign_id: currentId, business_ids: [...selected] }]} />
        </BulkImportToolbar>
        <p className="mt-2 text-sm text-muted">{results.total} filtered records. {allMatching && 'All matching records selected; switch to selected pages only to edit individual choices.'}</p>
        <div className="mt-4 overflow-x-auto">
          <table className="min-w-[1400px] w-full text-left text-sm">
            <thead><tr className="border-b border-line text-muted"><th className="p-2"><input type="checkbox" aria-label="Select page" checked={allMatching || allPageSelected} disabled={allMatching} onChange={togglePage} /></th>{['Business', 'Phone', 'Email', 'Website URL', 'Website status', 'Category', 'City', 'State', 'Country', 'Full address', 'Rating', 'Reviews', 'Business status', 'Source', 'CRM'].map((label) => <th key={label} className="p-2 font-medium">{label}</th>)}</tr></thead>
            <tbody>{results.items.map((row) => <tr key={row.id} className="border-b border-line/70">
              <td className="p-2"><input type="checkbox" aria-label={`Select ${row.name}`} checked={allMatching || selected.has(row.id)} disabled={allMatching} onChange={() => toggle(row.id)} /></td>
              <td className="p-2 font-medium">{row.name}</td><td className="p-2 whitespace-nowrap">{row.phone || '—'}</td><td className="p-2">{row.email || '—'}</td>
              <td className="p-2">{row.website && /^https?:\/\//i.test(row.website) ? <a href={row.website} target="_blank" rel="noreferrer" className="text-accent underline">{row.website}</a> : row.website || '—'}</td>
              <td className="p-2">{row.website_status === 'listed' ? 'Listed' : row.website_status === 'not_listed' ? 'Not listed' : 'Unknown'}</td>
              <td className="p-2">{row.category || '—'}</td><td className="p-2">{row.city || '—'}</td><td className="p-2">{row.state || '—'}</td><td className="p-2">{row.country || '—'}</td><td className="p-2">{row.address || '—'}</td>
              <td className="p-2">{row.rating ?? '—'}</td><td className="p-2">{row.reviews_count ?? '—'}</td><td className="p-2">{row.operating_status}</td><td className="p-2">{row.source}</td>
              <td className="p-2">{row.company_id ? <a className="text-accent underline" href={`#companies/${row.company_id}`}>Open CRM Profile</a> : <button className="text-accent underline" onClick={() => { void act(async () => { const response = await api(`/api/bulk/campaigns/${currentId}/save`, { method: 'POST', body: { ids: [row.id] } }); notify(`${response.created} company saved.`); await loadCurrent(); }); }}>Save to CRM</button>}</td>
            </tr>)}</tbody>
          </table>
          {!results.items.length && <p className="p-6 text-center text-sm text-muted">No results on this page.</p>}
        </div>
        <div className="mt-4 flex items-center justify-between text-sm"><button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</button><span>{results.total ? offset + 1 : 0}–{Math.min(offset + 25, results.total)} of {results.total}</span><button className="btn" disabled={offset + 25 >= results.total} onClick={() => setOffset(offset + 25)}>Next</button></div>
      </div>}
    </section>
    <p className="mt-5 text-xs text-muted">Available providers: {providers.filter((provider) => provider.configured).map((provider) => provider.name).join(' and ') || 'Loading...'}. Overture ratings and reviews are unavailable.</p>
  </>;
}
