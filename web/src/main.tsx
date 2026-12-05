import { createRoot } from 'react-dom/client';
import { Dashboard } from './features/dashboard/Dashboard';
import { Landing } from './features/landing/Landing';
import './styles/tokens.css';
import './styles/auth.css';
import './styles/site.css';

const isCabinet = window.location.pathname.startsWith('/app');
createRoot(document.getElementById('root')!).render(isCabinet ? <Dashboard /> : <Landing />);
