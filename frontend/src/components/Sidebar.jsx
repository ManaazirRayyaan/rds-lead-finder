import { useEffect, useRef, useState } from 'react';
import { Bookmark, Bot, Building2, CircleUserRound, ContactRound, Database, FileText, KanbanSquare, LayoutDashboard, ListTodo, LogOut, Mail, Menu, Moon, PanelLeftClose, PanelLeftOpen, Search, Settings, Sun, UsersRound, X } from 'lucide-react';
import { store } from '../api';
import logo from '../logo.png';

const NAV = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'search', label: 'Find leads', icon: Search },
  { id: 'bulk', label: 'Bulk Lead Discovery', icon: Database },
  { id: 'saved', label: 'Saved leads', icon: Bookmark },
  { id: 'companies', label: 'Companies', icon: Building2 },
  { id: 'contacts', label: 'Contacts', icon: ContactRound },
  { id: 'pipeline', label: 'Deals / Pipeline', icon: KanbanSquare },
  { id: 'communications', label: 'Communications', icon: Mail },
  { id: 'templates', label: 'Templates', icon: FileText },
  { id: 'tasks', label: 'Tasks', icon: ListTodo },
  { id: 'team', label: 'Team', icon: UsersRound },
  { id: 'automation', label: 'Sales Automation', icon: Bot },
  { id: 'settings', label: 'Settings', icon: Settings },
];

function NavItem({ item, active, compact, onNavigate }) {
  const Icon = item.icon;
  return (
    <a
      href={`#${item.id}`}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      aria-label={item.label}
      title={item.label}
      className={`nav-item ${active ? 'is-active' : ''} ${compact ? 'nav-item-compact' : ''}`}
    >
      <Icon size={19} strokeWidth={1.8} aria-hidden="true" />
      <span className={compact ? 'hidden' : 'min-w-0 flex-1 truncate whitespace-nowrap'}>{item.label}</span>
    </a>
  );
}

export default function Sidebar({ route, role, displayName, setTheme, isDark, onLogout }) {
  const [collapsed, setCollapsed] = useState(() => store.get('rds_sidebar_collapsed') === '1');
  const [mobileOpen, setMobileOpen] = useState(false);
  const drawerRef = useRef(null);
  const menuButtonRef = useRef(null);
  const nav = NAV.filter(({ id }) => !['search', 'bulk', 'saved', 'communications', 'templates', 'automation'].includes(id) || ['owner', 'sales_manager', 'sales_executive'].includes(role));
  const current = nav.find((item) => item.id === route)?.label || 'RDS CRM';
  const toggleTheme = () => setTheme(isDark ? 'light' : 'dark');
  const toggleCollapsed = () => {
    setCollapsed((value) => {
      store.set('rds_sidebar_collapsed', value ? '' : '1');
      return !value;
    });
  };
  const closeMobile = (returnFocus = true) => {
    setMobileOpen(false);
    if (returnFocus) requestAnimationFrame(() => menuButtonRef.current?.focus({ preventScroll: true }));
  };

  useEffect(() => { setMobileOpen(false); }, [route]);
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 768px)');
    const onResize = () => { if (desktop.matches) setMobileOpen(false); };
    desktop.addEventListener('change', onResize);
    return () => desktop.removeEventListener('change', onResize);
  }, []);
  useEffect(() => {
    if (!mobileOpen) return;
    const scrollPosition = window.scrollY;
    const openRoute = location.hash;
    const previousOverflow = document.body.style.overflow;
    const previousPosition = document.body.style.position;
    const previousTop = document.body.style.top;
    const previousWidth = document.body.style.width;
    const previousRootOverflow = document.documentElement.style.overflow;
    document.body.style.position = 'fixed';
    document.body.style.top = `-${scrollPosition}px`;
    document.body.style.width = '100%';
    document.body.style.overflow = 'hidden';
    document.documentElement.style.overflow = 'hidden';
    const frame = requestAnimationFrame(() => drawerRef.current?.querySelector('a')?.focus({ preventScroll: true }));
    const onKeyDown = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); closeMobile(); return; }
      if (event.key !== 'Tab') return;
      const focusable = [...drawerRef.current.querySelectorAll('a, button:not([disabled])')];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = previousOverflow;
      document.body.style.position = previousPosition;
      document.body.style.top = previousTop;
      document.body.style.width = previousWidth;
      document.documentElement.style.overflow = previousRootOverflow;
      window.scrollTo(0, location.hash === openRoute ? scrollPosition : 0);
    };
  }, [mobileOpen]);

  return (
    <>
      <header className="mobile-header md:hidden">
        <button ref={menuButtonRef} type="button" className="icon-button text-ink" aria-label="Open navigation" aria-expanded={mobileOpen} aria-controls="mobile-navigation" onClick={() => setMobileOpen(true)}>
          <Menu size={22} aria-hidden="true" />
        </button>
        <img src={logo} alt="" className="h-8 w-8 object-contain" />
        <span className="min-w-0 flex-1 truncate text-sm font-semibold">{current}</span>
      </header>

      <aside className={`desktop-sidebar hidden shrink-0 flex-col bg-rail text-[#f5f2ee] md:flex ${collapsed ? 'min-[1200px]:w-[76px]' : 'min-[1200px]:w-60'}`}>
        <div className="flex min-h-16 items-center justify-center gap-3 px-4 min-[1200px]:justify-start">
          <img src={logo} alt="" className="h-9 w-9 shrink-0 object-contain" />
          {!collapsed && <div className="hidden min-w-0 leading-tight min-[1200px]:block"><div className="text-[15px] font-semibold tracking-tight">RDS CRM</div><div className="truncate text-xs text-[#b8b1a8]">Rayyaan Digital Studio</div></div>}
        </div>
        <nav className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto px-2 py-4" aria-label="Main">
          {nav.map((item) => <NavItem key={item.id} item={item} active={route === item.id} compact={collapsed} />)}
        </nav>
        <div className="space-y-1 border-t border-white/10 px-2 py-3">
          {!collapsed && <p className="hidden truncate px-3 pb-2 text-xs text-[#b8b1a8] min-[1200px]:block">Signed in as {displayName}</p>}
          <button type="button" onClick={toggleTheme} className={`nav-item w-full ${collapsed ? 'nav-item-compact' : ''}`} title={isDark ? 'Light mode' : 'Dark mode'} aria-label={isDark ? 'Light mode' : 'Dark mode'}>
            {isDark ? <Sun size={19} /> : <Moon size={19} />} <span className={collapsed ? 'hidden' : 'min-w-0 truncate whitespace-nowrap'}>{isDark ? 'Light mode' : 'Dark mode'}</span>
          </button>
          <button type="button" onClick={onLogout} className={`nav-item w-full ${collapsed ? 'nav-item-compact' : ''}`} title="Sign out" aria-label="Sign out">
            <LogOut size={19} /> <span className={collapsed ? 'hidden' : 'min-w-0 truncate whitespace-nowrap'}>Sign out</span>
          </button>
          <button type="button" onClick={toggleCollapsed} className="nav-item hidden w-full min-[1200px]:flex" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
            {collapsed ? <PanelLeftOpen size={19} /> : <PanelLeftClose size={19} />}
            {!collapsed && <span>Collapse sidebar</span>}
          </button>
        </div>
      </aside>

      <div className={`mobile-drawer-shell md:hidden ${mobileOpen ? 'is-open' : ''}`} aria-hidden={!mobileOpen}>
        <button type="button" tabIndex={-1} aria-hidden="true" className="mobile-drawer-backdrop" onClick={() => closeMobile()} />
        <aside id="mobile-navigation" ref={drawerRef} className="mobile-drawer bg-rail text-[#f5f2ee]" aria-label="Mobile navigation">
          <div className="flex min-h-16 items-center gap-3 border-b border-white/10 px-4">
            <img src={logo} alt="" className="h-9 w-9 object-contain" />
            <div className="min-w-0 flex-1"><p className="font-semibold">RDS CRM</p><p className="truncate text-xs text-[#b8b1a8]">Rayyaan Digital Studio</p></div>
            <button type="button" className="icon-button text-white" aria-label="Close navigation" onClick={() => closeMobile()}><X size={20} /></button>
          </div>
          <nav className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto px-3 py-4" aria-label="Main">
            {nav.map((item) => <NavItem key={item.id} item={item} active={route === item.id} onNavigate={() => closeMobile(route === item.id)} />)}
          </nav>
          <div className="space-y-1 border-t border-white/10 px-3 py-4">
            <p className="truncate px-3 pb-2 text-xs text-[#b8b1a8]">Signed in as {displayName}</p>
            <a href="#settings/profile" onClick={() => closeMobile(false)} className="nav-item" aria-label="My profile"><CircleUserRound size={19} aria-hidden="true" /><span>My profile</span></a>
            <button type="button" onClick={toggleTheme} className="nav-item w-full">{isDark ? <Sun size={19} /> : <Moon size={19} />}{isDark ? 'Light mode' : 'Dark mode'}</button>
            <button type="button" onClick={onLogout} className="nav-item w-full"><LogOut size={19} /> Sign out</button>
          </div>
        </aside>
      </div>
    </>
  );
}
