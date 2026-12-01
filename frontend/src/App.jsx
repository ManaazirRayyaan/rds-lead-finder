import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, AlertCircle } from 'lucide-react';
import { api, store } from './api';
import Sidebar from './components/Sidebar';
import RouteTransition from './components/RouteTransition';
import Dashboard from './pages/Dashboard';
import Legal from './pages/Legal';
import Login from './pages/Login';
import { DEFAULT_SEARCH_PARAMS, normalizeSearchParams, validateSearchFilters } from './searchFilters';

const Search = lazy(() => import('./pages/Search'));
const BulkDiscovery = lazy(() => import('./pages/BulkDiscovery'));
const Saved = lazy(() => import('./pages/Saved'));
const Settings = lazy(() => import('./pages/Settings'));
const CRM = lazy(() => import('./pages/CRM'));
const Communications = lazy(() => import('./pages/Communications'));
const TemplateLibrary = lazy(() => import('./pages/Communications').then((module) => ({ default: module.TemplateLibrary })));
const SalesAutomation = lazy(() => import('./pages/SalesAutomation'));

const ROUTES = ['dashboard', 'search', 'bulk', 'saved', 'companies', 'contacts', 'pipeline', 'communications', 'templates', 'tasks', 'team', 'automation', 'settings', 'terms', 'privacy'];

async function loadIdentity(username) {
  const [roleResult, profileResult] = await Promise.allSettled([
    api('/api/crm/me'), api('/api/crm/settings/profile'),
  ]);
  for (const result of [roleResult, profileResult]) {
    if (result.status === 'rejected' && result.reason.status === 401) throw result.reason;
  }
  return {
    role: roleResult.status === 'fulfilled' ? roleResult.value.role : '',
    displayName: profileResult.status === 'fulfilled' ? profileResult.value.display_name || username : username,
  };
}

function useHash() {
  const read = () => {
    const path = location.hash.slice(1);
    return ROUTES.includes(path.split('/')[0]) ? path : 'dashboard';
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    addEventListener('hashchange', on);
    return () => removeEventListener('hashchange', on);
  }, []);
  return route;
}

function useTheme() {
  const [theme, setTheme] = useState(store.get('rds_theme') || 'system');
  const [systemDark, setSystemDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches);
  const isDark = theme === 'dark' || (theme === 'system' && systemDark);
  useEffect(() => {
    const mq = matchMedia('(prefers-color-scheme: dark)');
    const changed = (event) => setSystemDark(event.matches);
    setSystemDark(mq.matches);
    mq.addEventListener('change', changed);
    return () => mq.removeEventListener('change', changed);
  }, []);
  useEffect(() => {
    document.documentElement.classList.toggle('dark', isDark);
    store.set('rds_theme', theme);
  }, [isDark, theme]);
  return [theme, setTheme, isDark];
}

export default function App() {
  const routePath = useHash();
  const [route, recordId] = routePath.split('/');
  const [theme, setTheme, isDark] = useTheme();
  const [auth, setAuth] = useState({ state: 'loading', username: '', message: '' });
  const [role, setRole] = useState('');
  const [displayName, setDisplayName] = useState('');
  const searchRequest = useRef(0);
  const mainRef = useRef(null);
  const [toast, setToast] = useState(null);
  const [savedIds, setSavedIds] = useState(new Set());
  const [status, setStatus] = useState({ state: 'loading' });
  const [search, setSearch] = useState({ params: DEFAULT_SEARCH_PARAMS, results: [], token: null, center: null, loading: false, error: '', done: false, selected: new Set(), examinedIds: new Set(), pagesFetched: 0 });
  const [recent, setRecent] = useState(() => {
    try {
      const value = JSON.parse(store.get('rds_recent') || '[]');
      return Array.isArray(value) ? value : [];
    } catch { return []; }
  });

  useEffect(() => {
    const legal = route === 'terms' || route === 'privacy';
    if (auth.state === 'unauthenticated' && !legal) document.title = 'Sign in · RDS CRM';
    else document.title = `${route === 'dashboard' ? 'Dashboard' : route[0].toUpperCase() + route.slice(1)} · RDS CRM`;
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [auth.state, route, routePath]);

  const notify = useCallback((message, kind = 'ok') => {
    setToast({ message, kind, id: Date.now() });
  }, []);
  const toastId = toast?.id;
  useEffect(() => {
    if (!toastId) return;
    const fade = setTimeout(() => setToast((current) => current?.id === toastId ? { ...current, leaving: true } : current), 4200);
    const clear = setTimeout(() => setToast((current) => current?.id === toastId ? null : current), 4500);
    return () => { clearTimeout(fade); clearTimeout(clear); };
  }, [toastId]);

  const checkAuth = useCallback(async () => {
    try {
      const user = await api('/api/auth/me');
      const identity = await loadIdentity(user.username);
      setRole(identity.role);
      setDisplayName(identity.displayName);
      setAuth({ state: 'authenticated', username: user.username, message: '' });
    } catch (error) {
      setAuth({ state: 'unauthenticated', username: '', message: error.status === 401 ? '' : error.message });
    }
  }, []);
  useEffect(() => { checkAuth(); }, [checkAuth]);
  useEffect(() => {
    const unauthorized = () => setAuth({ state: 'unauthenticated', username: '', message: 'Your session expired. Sign in again.' });
    addEventListener('rds:unauthorized', unauthorized);
    return () => removeEventListener('rds:unauthorized', unauthorized);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [s, ids] = await Promise.all([
        api('/api/status'),
        api('/api/leads/ids').catch((error) => { if (error.status === 403) return null; throw error; }),
      ]);
      setStatus({ state: 'ok', ...s });
      if (ids) setSavedIds(new Set(ids.place_ids));
    } catch (e) {
      setStatus({ state: 'error', message: e.message, status: e.status });
    }
  }, []);
  useEffect(() => {
    if (auth.state === 'authenticated') refresh();
  }, [auth.state, refresh]);

  const runSearch = useCallback(async (params, more = false) => {
    const applied = normalizeSearchParams(params);
    const requestId = ++searchRequest.current;
    const validationError = validateSearchFilters(applied);
    if (validationError) {
      setSearch((s) => ({ ...s, loading: false, error: validationError }));
      return;
    }
    setSearch((s) => ({ ...s, params: applied, loading: true, error: '', ...(more ? {} : { results: [], token: null, center: null, done: false, selected: new Set(), examinedIds: new Set(), pagesFetched: 0 }) }));
    try {
      const data = await api('/api/search', {
        method: 'POST',
        body: {
          category: applied.category.trim(), location: applied.location.trim(), locality: applied.locality.trim(),
          state: applied.state.trim(), country: applied.country.trim(), keyword: applied.keyword.trim(),
          radius_m: applied.radius_m ? Number(applied.radius_m) : null,
          center_lat: more && search.center ? search.center.lat : null,
          center_lng: more && search.center ? search.center.lng : null,
          max_pages: 1,
          page_token: more ? search.token : null,
          website_availability: applied.website_availability,
          min_reviews: applied.min_reviews === '' ? null : Number(applied.min_reviews),
          max_reviews: applied.max_reviews === '' ? null : Number(applied.max_reviews),
          min_rating: applied.min_rating === '' ? null : Number(applied.min_rating),
          max_rating: applied.max_rating === '' ? null : Number(applied.max_rating),
          business_status: applied.business_status,
        },
      });
      if (requestId !== searchRequest.current) return;
      setSearch((s) => {
        const seen = new Set(more ? s.results.map((r) => r.place_id) : []);
        const added = data.results.filter((r) => { if (seen.has(r.place_id)) return false; seen.add(r.place_id); return true; });
        const examinedIds = new Set(more ? s.examinedIds : []);
        data.candidate_place_ids.forEach((id) => examinedIds.add(id));
        return { ...s, loading: false, done: true, token: data.next_page_token, center: data.location_center, results: more ? [...s.results, ...added] : added, examinedIds, pagesFetched: (more ? s.pagesFetched : 0) + data.pages_fetched };
      });
      if (!more) {
        const entry = { ...applied };
        setRecent((current) => {
          const next = [entry, ...current.filter((r) => JSON.stringify(r) !== JSON.stringify(entry))].slice(0, 6);
          store.set('rds_recent', JSON.stringify(next));
          return next;
        });
      }
    } catch (e) {
      if (requestId !== searchRequest.current) return;
      // A failed pagination request should not discard the results that are
      // already on screen. A brand-new failed search still returns to empty.
      setSearch((s) => ({ ...s, loading: false, done: more ? s.done : false, error: e.message }));
    }
  }, [search.token, search.center]);

  const clearSearch = useCallback(() => {
    ++searchRequest.current;
    setSearch({ params: DEFAULT_SEARCH_PARAMS, results: [], token: null, center: null, loading: false, error: '', done: false, selected: new Set(), examinedIds: new Set(), pagesFetched: 0 });
  }, []);

  const saveLeads = useCallback(async (ids) => {
    try {
      let added = 0, skipped = 0;
      const records = [];
      for (let i = 0; i < ids.length; i += 200) {
        const r = await api('/api/leads', { method: 'POST', body: { place_ids: ids.slice(i, i + 200) } });
        added += r.added; skipped += r.skipped;
        records.push(...(r.records || []));
      }
      notify(skipped ? `Saved ${added} new leads. ${skipped} were already saved.` : `Saved ${added} lead${added === 1 ? '' : 's'}.`);
      const companiesByPlace = new Map(records.map((record) => [record.place_id, record.company_id]));
      setSearch((current) => ({ ...current, results: current.results.map((row) => companiesByPlace.has(row.place_id) ? { ...row, company_id: companiesByPlace.get(row.place_id) } : row) }));
      await refresh();
    } catch (e) { notify(e.message, 'error'); }
  }, [notify, refresh]);

  const go = (r) => { location.hash = r; };
  const rerun = (params) => { go('search'); runSearch(params); };

  const loggedIn = async (user) => {
    const identity = await loadIdentity(user.username);
    setRole(identity.role);
    setDisplayName(identity.displayName);
    setAuth({ state: 'authenticated', username: user.username, message: '' });
    location.hash = 'dashboard';
  };

  const logout = async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* clear local state even if the server is unavailable */ }
    setAuth({ state: 'unauthenticated', username: '', message: 'You have signed out.' });
    setRole('');
    setDisplayName('');
    setStatus({ state: 'loading' });
    setSavedIds(new Set());
    clearSearch();
    location.hash = 'dashboard';
  };

  const addToCRM = async (row) => {
    try {
      const status = await api(`/api/crm/places/status?place_id=${encodeURIComponent(row.place_id)}`);
      if (status.isSavedToCRM && status.crmCompanyId) {
        setSearch((current) => ({ ...current, results: current.results.map((item) => item.place_id === row.place_id ? { ...item, company_id: status.crmCompanyId } : item) }));
        go(`companies/${status.crmCompanyId}`);
        return { id: status.crmCompanyId };
      }
      const company = await api('/api/crm/companies/from-place', { method: 'POST', body: { place_id: row.place_id } });
      setSearch((current) => ({ ...current, results: current.results.map((item) => item.place_id === row.place_id ? { ...item, company_id: company.id } : item) }));
      setSavedIds((previous) => new Set([...previous, row.place_id]));
      notify('Business added to RDS CRM successfully.');
      await refresh();
      return company;
    } catch (e) { notify(e.message, 'error'); throw e; }
  };

  if (auth.state === 'loading') {
    return <div className="flex min-h-dvh items-center justify-center bg-bg text-sm text-muted">Checking your session…</div>;
  }

  if (auth.state === 'unauthenticated') {
    if (route === 'terms' || route === 'privacy') {
      return (
        <main className="min-h-dvh bg-bg px-5 py-8 md:px-10">
          <div className="mx-auto max-w-3xl">
            <a href="#dashboard" className="mb-7 inline-flex text-sm text-accent hover:underline">← Back to sign in</a>
            <Legal type={route} />
          </div>
        </main>
      );
    }
    return <Login onLoggedIn={loggedIn} message={auth.message} />;
  }

  return (
    <div className="app-shell flex min-h-dvh min-w-0 flex-col md:flex-row">
      <Sidebar route={route} role={role} displayName={displayName || auth.username} setTheme={setTheme} isDark={isDark} onLogout={logout} />
      <main ref={mainRef} tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">
        <div className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          <RouteTransition routeKey={routePath}>
          <Suspense fallback={<div className="panel p-6 text-sm text-muted" role="status">Opening page…</div>}>
          {route === 'dashboard' && <Dashboard status={status} search={search} recent={recent} onRerun={rerun} go={go} />}
          {route === 'search' && <Search search={search} setSearch={setSearch} runSearch={runSearch} clearSearch={clearSearch} savedIds={savedIds} saveLeads={saveLeads} notify={notify} onAddToCRM={addToCRM} />}
          {route === 'bulk' && <BulkDiscovery notify={notify} />}
          {route === 'saved' && <Saved notify={notify} onChanged={refresh} onAddToCRM={addToCRM} canDelete={['owner', 'sales_manager'].includes(role)} />}
          {['companies', 'contacts', 'pipeline', 'tasks', 'team'].includes(route) && <CRM section={route} recordId={recordId} notify={notify} role={role} username={auth.username} />}
          {route === 'communications' && <Communications notify={notify} role={role} />}
          {route === 'templates' && <TemplateLibrary notify={notify} role={role} />}
          {route === 'automation' && <SalesAutomation notify={notify} role={role} />}
          {route === 'settings' && <Settings section={recordId} status={status} theme={theme} setTheme={setTheme} username={auth.username} role={role} onLogout={logout} onProfileChanged={setDisplayName} />}
          {route === 'terms' && <Legal type="terms" />}
          {route === 'privacy' && <Legal type="privacy" />}
          </Suspense>
          </RouteTransition>
          <footer className="mt-14 flex flex-wrap gap-4 border-t border-line pt-5 text-xs text-muted">
            <a href="#terms" className="hover:text-ink hover:underline">Terms of use</a>
            <a href="#privacy" className="hover:text-ink hover:underline">Privacy policy</a>
          </footer>
        </div>
      </main>
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center px-4">
        {toast && (
          <div key={toast.id} className={`${toast.leaving ? 'toast-exit' : 'toast-enter'} pointer-events-auto flex w-full max-w-md items-start gap-2.5 rounded-xl border border-line bg-surface px-4 py-3 text-sm shadow-lg`}>
            {toast.kind === 'error' ? <AlertCircle size={18} className="mt-0.5 shrink-0 text-accent" /> : <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-accent" />}
            <span>{toast.message}</span>
          </div>
        )}
      </div>
    </div>
  );
}
