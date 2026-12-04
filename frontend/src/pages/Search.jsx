import { useEffect, useState } from 'react';
import { AlertCircle, BookmarkPlus, ChevronDown, Loader2, MapPinned, Plus, Search as SearchIcon } from 'lucide-react';
import LeadTable from '../components/LeadTable';
import ExportMenu from '../components/ExportMenu';
import PageHeader from '../components/PageHeader';
import BulkImportToolbar from '../components/BulkImportToolbar';
import { activeFilterLabels, DEFAULT_SEARCH_PARAMS, normalizeSearchParams, resetAdvancedFilters, validateSearchFilters } from '../searchFilters';

const RADII = [['', 'Whole area'], ['1000', '1 km'], ['2000', '2 km'], ['5000', '5 km'], ['10000', '10 km'], ['25000', '25 km']];
const REVIEW_PRESETS = [
  ['any', 'Any count', '', ''], ['0-10', '0–10', '0', '10'], ['10-50', '10–50', '10', '50'],
  ['50-100', '50–100', '50', '100'], ['100-500', '100–500', '100', '500'],
  ['500+', '500+', '500', ''],
];
const RATING_PRESETS = [
  ['any', 'Any rating', '', ''], ['3-5', '3.0–5.0', '3.0', '5.0'],
  ['3.5-4.5', '3.5–4.5', '3.5', '4.5'], ['4+', '4.0+', '4.0', ''],
  ['below4', 'Below 4.0', '', '3.9'],
];
const presetValue = (presets, min, max) => presets.find(([, , lower, upper]) => Number(lower || 0) === Number(min || 0) && Number(upper || 0) === Number(max || 0) && Boolean(lower) === Boolean(min) && Boolean(upper) === Boolean(max))?.[0] || 'custom';

export default function Search({ search, setSearch, runSearch, clearSearch, savedIds, saveLeads, notify, onAddToCRM }) {
  const [form, setForm] = useState(normalizeSearchParams(search.params));
  const [advancedOpen, setAdvancedOpen] = useState(false);
  useEffect(() => { setForm(normalizeSearchParams(search.params)); }, [search.params]);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const setSelected = (fn) => setSearch((s) => ({ ...s, selected: typeof fn === 'function' ? fn(s.selected) : fn }));
  const rangeError = validateSearchFilters(form);

  const submit = (e) => {
    e.preventDefault();
    if (rangeError) return;
    runSearch(form);
  };

  const choosePreset = (presets, value, minField, maxField) => {
    const preset = presets.find(([id]) => id === value);
    if (preset) setForm((f) => ({ ...f, [minField]: preset[2], [maxField]: preset[3] }));
  };
  const resetFilters = () => {
    const next = resetAdvancedFilters(form);
    setForm(next);
    if (search.done && next.category.trim().length >= 2 && next.location.trim().length >= 2) runSearch(next);
  };
  const clearAll = () => { setForm(DEFAULT_SEARCH_PARAMS); clearSearch(); };

  const rows = search.results.map((r) => ({ ...r, key: r.place_id }));
  const selectedIds = [...search.selected];
  const ready = form.category.trim().length >= 2 && form.location.trim().length >= 2 && !rangeError;
  const examined = search.examinedIds?.size || 0;

  return (
    <>
      <PageHeader title="Find leads">Search Google Maps, then narrow the returned candidates by website, reviews, rating, and operating status.</PageHeader>

      <form onSubmit={submit} className="panel mb-8 p-5 md:p-6">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="label" htmlFor="category">Business category</label>
            <input id="category" className="field" placeholder="Dental clinics" value={form.category} onChange={set('category')} required minLength={2} />
          </div>
          <div>
            <label className="label" htmlFor="location">City</label>
            <input id="location" className="field" placeholder="Bengaluru" value={form.location} onChange={set('location')} required minLength={2} />
          </div>
          <div>
            <label className="label" htmlFor="state">State / region (optional)</label>
            <input id="state" className="field" placeholder="Karnataka" value={form.state} onChange={set('state')} maxLength={120} />
          </div>
          <div>
            <label className="label" htmlFor="country">Country (optional)</label>
            <input id="country" className="field" placeholder="India" value={form.country} onChange={set('country')} maxLength={120} />
          </div>
          <div>
            <label className="label" htmlFor="locality">Locality (optional)</label>
            <input id="locality" className="field" placeholder="HSR Layout" value={form.locality} onChange={set('locality')} />
          </div>
          <div>
            <label className="label" htmlFor="radius">Search radius</label>
            <select id="radius" className="field" value={form.radius_m} onChange={set('radius_m')}>
              {RADII.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </div>
        </div>
        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="label" htmlFor="keyword">Extra keyword (optional)</label>
            <input id="keyword" className="field" placeholder="orthodontist" value={form.keyword} onChange={set('keyword')} />
          </div>
        </div>
        <div className="mt-6 border-t border-line pt-5">
          <h2 className="hidden text-base font-semibold sm:block">Advanced filters</h2>
          <button type="button" className="flex min-h-11 w-full items-center justify-between text-left font-semibold sm:hidden" aria-expanded={advancedOpen} aria-controls="advanced-search-fields" onClick={() => setAdvancedOpen((open) => !open)}>
            Advanced filters <ChevronDown size={18} className={`transition-transform ${advancedOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
          </button>
          {rangeError && !advancedOpen && <p role="alert" className="mt-2 text-sm text-accent sm:hidden">{rangeError}</p>}
          <div id="advanced-search-fields" className={advancedOpen ? '' : 'hidden sm:block'}>
          <p className="mt-1 text-sm text-muted">Filters apply to candidates returned by Google, not every business in the area.</p>
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div><label className="label" htmlFor="website-availability">Website Availability</label><select id="website-availability" className="field" value={form.website_availability} onChange={set('website_availability')}><option value="all">All Businesses</option><option value="has_website">Has Website</option><option value="no_website">No Website Reported</option></select></div>
            <div><label className="label" htmlFor="review-preset">Number of Google Reviews</label><select id="review-preset" className="field" value={presetValue(REVIEW_PRESETS, form.min_reviews, form.max_reviews)} onChange={(e) => choosePreset(REVIEW_PRESETS, e.target.value, 'min_reviews', 'max_reviews')}>{REVIEW_PRESETS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}<option value="custom">Custom range</option></select></div>
            <div><label className="label" htmlFor="rating-preset">Google Rating</label><select id="rating-preset" className="field" value={presetValue(RATING_PRESETS, form.min_rating, form.max_rating)} onChange={(e) => choosePreset(RATING_PRESETS, e.target.value, 'min_rating', 'max_rating')}>{RATING_PRESETS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}<option value="custom">Custom range</option></select></div>
            <div><label className="label" htmlFor="min-reviews">Minimum reviews</label><input id="min-reviews" className="field" type="number" min="0" step="1" placeholder="No minimum" value={form.min_reviews} onChange={set('min_reviews')} /></div>
            <div><label className="label" htmlFor="max-reviews">Maximum reviews</label><input id="max-reviews" className="field" type="number" min="0" step="1" placeholder="No maximum" value={form.max_reviews} onChange={set('max_reviews')} /></div>
            <div><label className="label" htmlFor="business-status">Business Status</label><select id="business-status" className="field" value={form.business_status} onChange={set('business_status')}><option value="operational_only">Operational Businesses Only</option><option value="include_temporary">Include Temporarily Closed</option><option value="all">All Except Permanently Closed</option></select></div>
            <div><label className="label" htmlFor="min-rating">Minimum rating</label><input id="min-rating" className="field" type="number" min="0" max="5" step="0.1" placeholder="No minimum" value={form.min_rating} onChange={set('min_rating')} /></div>
            <div><label className="label" htmlFor="max-rating">Maximum rating</label><input id="max-rating" className="field" type="number" min="0" max="5" step="0.1" placeholder="No maximum" value={form.max_rating} onChange={set('max_rating')} /></div>
          </div>
          {rangeError && <p role="alert" className="mt-3 text-sm text-accent">{rangeError}</p>}
          <p className="mt-3 text-xs leading-relaxed text-muted">“No Website Reported” means Google omitted a website from a request that included the website field; it does not prove the business has no site. Unknown or invalid website values are excluded from website-specific filters. Missing review/rating values never satisfy an active numeric range. Unknown status appears only in “All Except Permanently Closed.”</p>
          </div>
        </div>
        <div className="mt-5 grid gap-2 sm:flex sm:flex-wrap">
          <button className="btn btn-primary h-10 px-5" disabled={!ready || search.loading}>{search.loading ? <Loader2 size={16} className="animate-spin" /> : <SearchIcon size={16} />} Apply filters & search</button>
          <button type="button" className="btn h-10" onClick={resetFilters}>Reset filters</button>
          <button type="button" className="btn h-10" onClick={clearAll}>Clear all</button>
        </div>
        <p className="mt-4 text-xs text-muted">A radius uses an approximate rectangular restriction around the locality or city. The first 20 candidates load now; each additional page requires a click, up to three pages (about 60 candidates) per query.</p>
      </form>

      {search.error && (
        <div role="alert" className="mb-6 flex items-start gap-3 rounded-xl border border-accent/40 bg-accent/5 px-4 py-3.5 text-sm">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-accent" />
          <div>
            <p className="font-semibold">The search didn’t go through</p>
            <p className="mt-0.5 text-muted">{search.error}</p>
          </div>
        </div>
      )}

      {search.done && <div className="mb-6 space-y-2" aria-live="polite"><p className="text-sm font-medium">{search.results.length} matching business{search.results.length === 1 ? '' : 'es'} from {examined} distinct Google candidate{examined === 1 ? '' : 's'} examined across {search.pagesFetched} page{search.pagesFetched === 1 ? '' : 's'}.</p><div className="flex flex-wrap gap-2" aria-label="Active filters">{activeFilterLabels(search.params).map((label) => <span key={label} className="rounded-full border border-line bg-surface px-3 py-1 text-xs text-muted">{label}</span>)}</div><p className="text-xs text-muted">Google Text Search returns a limited candidate set, not a complete census of businesses in this area. Filtering may leave fewer results than the page size.</p></div>}

      <BulkImportToolbar payload={{ source: 'places', place_ids: selectedIds }} selectedCount={selectedIds.length}
        onClear={() => setSelected(new Set())} notify={notify} onDone={(result) => {
          const companies = new Map(result.items.filter((item) => item.company_id).map((item) => [item.id, item.company_id]));
          setSearch((current) => ({ ...current, selected: new Set(), results: current.results.map((item) => companies.has(item.place_id) ? { ...item, company_id: companies.get(item.place_id) } : item) }));
        }}>
        <ExportMenu notify={notify} scopes={[{ label: 'Selected results', scope: 'selected', count: selectedIds.length, place_ids: selectedIds, labelHint: `${search.params.location}_${search.params.category}_Selected` }]} />
      </BulkImportToolbar>

      {(search.loading || search.done) && (
        <LeadTable
          rows={rows}
          loading={search.loading}
          selected={search.selected}
          setSelected={setSelected}
          savedIds={savedIds}
          onAddToCRM={onAddToCRM}
          empty={<>
            <MapPinned size={28} className="text-muted" strokeWidth={1.5} />
            <p className="mt-4 font-semibold">No matching businesses in this candidate set</p>
            <p className="mt-1 max-w-sm text-sm text-muted">Try wider ranges, a broader category, a different location, or reset the filters. This does not mean no such businesses exist.</p>
          </>}
          actions={(visibleRows) => <>
            <ExportMenu notify={notify} scopes={[
              { label: 'All shown results', scope: 'results', count: visibleRows.length, place_ids: visibleRows.map((r) => r.place_id), labelHint: `${search.params.location}_${search.params.category}` },
              { label: 'Selected results', scope: 'selected', count: selectedIds.length, place_ids: selectedIds, labelHint: `${search.params.location}_${search.params.category}_Selected` },
            ]} note="Google-only search results export Place IDs and Maps links, not live listing details. Save a prospect and add independently sourced details in CRM for a richer export." />
            <button className="btn btn-primary" disabled={!selectedIds.length} onClick={() => saveLeads(selectedIds)}>
              <BookmarkPlus size={16} /> Save{selectedIds.length ? ` ${selectedIds.length}` : ''} selected
            </button>
          </>}
        />
      )}

      {search.done && search.token && search.pagesFetched < 3 && (
        <div className="mt-5 flex justify-center">
          <button className="btn" disabled={search.loading} onClick={() => runSearch(search.params, true)}>
            {search.loading ? <Loader2 size={16} className="animate-spin" /> : <Plus size={16} />} Load more results
          </button>
        </div>
      )}
      {search.done && search.token && search.pagesFetched >= 3 && <p className="mt-5 text-center text-sm text-muted">Three-page search limit reached. Refine the category or location to examine a different candidate set.</p>}

      {!search.loading && !search.done && !search.error && (
        <div className="flex flex-col items-center px-6 py-16 text-center">
          <MapPinned size={30} className="text-muted" strokeWidth={1.5} />
          <p className="mt-4 font-semibold">Nothing searched yet</p>
          <p className="mt-1 max-w-sm text-sm text-muted">Enter a category and a city above, then use the advanced filters to narrow Google’s returned candidates.</p>
        </div>
      )}
    </>
  );
}
