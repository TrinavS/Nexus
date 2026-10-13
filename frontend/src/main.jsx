import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './styles/nexus.css'
import './styles/overrides.css'
import './styles/workflows.css'
import './styles/crm.css'
import './styles/billing.css'
import './styles/marketing.css'
import './styles/webinars.css'
import './styles/inbox.css'
import './styles/inventory.css'
import './styles/automation.css'
import './styles/orders.css'
import './styles/business-intelligence.css'
import './styles/performance.css'
import './styles/team.css'
import './styles/inventory.css'
import './styles/recovery.css'
import './styles/nba.css'
import './styles/design.css'
import App from './App.jsx'
import { ToastProvider } from './context/ToastProvider'
import { DrawerProvider } from './context/DrawerProvider'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <ToastProvider>
        <DrawerProvider>
          <App />
        </DrawerProvider>
      </ToastProvider>
    </BrowserRouter>
  </StrictMode>,
)
