export function TopBar({ cabinet = false }: { cabinet?: boolean }) {
  return (
    <header className="topbar">
      <a className="brand" href={cabinet ? '/' : '/'}>
        <span className="brand-mark">N</span>
        <span>NEYRONIX</span>
      </a>
      <span className="brand-sub">AI-платформа</span>
    </header>
  );
}
