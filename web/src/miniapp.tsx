import { createRoot } from 'react-dom/client';
import { MiniApp } from './features/miniapp/MiniApp';
import './styles/tokens.css';
import './styles/auth.css';
import './styles/site.css';

createRoot(document.getElementById('root')!).render(<MiniApp />);
