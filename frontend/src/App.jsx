import { Navigate, Route, Routes } from 'react-router-dom'
import AuthProvider from './auth/AuthProvider'
import RequireAuth from './auth/RequireAuth'
import AppShell from './components/layout/AppShell'
import Dashboard from './pages/Dashboard'
import CommandCenter from './pages/CommandCenter'
import Agents from './pages/Agents'
import Workflows from './pages/Workflows'
import Tasks from './pages/Tasks'
import Approvals from './pages/Approvals'
import Activity from './pages/Activity'
import Integrations from './pages/Integrations'
import Knowledge from './pages/Knowledge'
import Inbox from './pages/Inbox'
import Crm from './pages/Crm'
import ContactPage from './pages/ContactPage'
import Inventory from './pages/Inventory'
import Billing from './pages/Billing'
import Marketing from './pages/Marketing'
import CampaignDetail from './pages/CampaignDetail'
import Webinars from './pages/Webinars'
import WebinarDetail from './pages/WebinarDetail'
import WebinarRegister from './pages/WebinarRegister'
import Settings from './pages/Settings'
import Login from './pages/Login'
import Orders from './pages/Orders'
import BusinessIntelligence from './pages/BusinessIntelligence'
import Team from './pages/Team'
import LeadRecovery from './pages/LeadRecovery'

export default function App() {
  return (
    <AuthProvider>
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/w/:slug" element={<WebinarRegister />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/command" element={<CommandCenter />} />
        <Route path="/agents" element={<Agents />} />
        <Route path="/workflows" element={<Workflows />} />
        <Route path="/tasks" element={<Tasks />} />
        <Route path="/team" element={<Team />} />
        <Route path="/approvals" element={<Approvals />} />
        <Route path="/inbox" element={<Inbox />} />
        <Route path="/orders" element={<Orders />} />
        <Route path="/inventory" element={<Inventory />} />
        <Route path="/recovery" element={<LeadRecovery />} />
        <Route path="/analytics" element={<BusinessIntelligence />} />
        <Route path="/crm" element={<Crm />} />
        <Route path="/crm/:id" element={<ContactPage />} />
        <Route path="/marketing" element={<Marketing />} />
        <Route path="/marketing/:id" element={<CampaignDetail />} />
        <Route path="/webinars" element={<Webinars />} />
        <Route path="/webinars/:id" element={<WebinarDetail />} />
        <Route path="/knowledge" element={<Knowledge />} />
        <Route path="/activity" element={<Activity />} />
        <Route path="/integrations" element={<Integrations />} />
        <Route path="/billing" element={<Billing />} />
        <Route path="/settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </AuthProvider>
  )
}
