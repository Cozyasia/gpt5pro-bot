type Props = {
  cabinet?: boolean;
  authenticated?: boolean;
  onLogin?: () => void;
};

export function TopBar({ cabinet = false, authenticated = false, onLogin }: Props) {
  const loginControl = authenticated
    ? <a className="topbar-login" href="/app">Мой кабинет</a>
    : onLogin
      ? <button className="topbar-login" type="button" onClick={onLogin}>Войти</button>
      : <a className="topbar-login" href="/app?section=models&auth=1">Войти</a>;

  return (
    <header className={`topbar ${cabinet ? 'topbar--cabinet' : 'topbar--public'}`}>
      <div className="topbar-inner shell">
        <a className="brand" href="/" aria-label="NEYRONIX — главная">
          <span className="brand-mark">N</span>
          <span>NEYRONIX</span>
        </a>
        <nav className="topbar-nav" aria-label="Главное меню">
          <a href={cabinet ? "/app?section=home" : "#capabilities"}>Возможности</a>
          <a href="/app?section=models">Модели</a>
          <a href="/app?section=scenarios">Сценарии</a>
        </nav>
        <div className="topbar-actions">
          {authenticated && <span className="topbar-account-label">Ваше пространство</span>}
          {loginControl}
        </div>
      </div>
    </header>
  );
}
