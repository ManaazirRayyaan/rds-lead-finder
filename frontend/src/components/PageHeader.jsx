export default function PageHeader({ title, children }) {
  return (
    <header className="mb-6 min-w-0 sm:mb-8">
      <h1 className="break-words text-2xl font-semibold leading-tight tracking-tight sm:text-[28px]">{title}</h1>
      {children && <p className="mt-1.5 max-w-xl text-[15px] leading-relaxed text-muted">{children}</p>}
    </header>
  );
}
