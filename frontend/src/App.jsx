import { Route, Routes } from 'react-router-dom'
import RequireAuth from './auth/RequireAuth'
import { AREA_ROLES } from './auth/roles'
import Layout from './components/Layout'
import Admin from './pages/Admin'
import CalendarAdmin from './pages/CalendarAdmin'
import Orders from './pages/Orders'
import UnexplainedIdle from './pages/UnexplainedIdle'
import SiteSetup from './pages/SiteSetup'
import Ownership from './pages/Ownership'
import Dashboard from './pages/Dashboard'
import DashboardRecords from './pages/DashboardRecords'
import Home from './pages/Home'
import LabourReport from './pages/LabourReport'
import Login from './pages/Login'
import NotFound from './pages/NotFound'
import Operator from './pages/Operator'
import OperatorHistory from './pages/OperatorHistory'
import AndonTv from './pages/AndonTv'
import ManningBuilder from './pages/ManningBuilder'
import LocationChatPage from './pages/LocationChatPage'

export default function App() {
  return (
    <Routes>
      <Route path="/tv" element={<RequireAuth roles={AREA_ROLES.andon}><AndonTv /></RequireAuth>} />
      <Route path="/tv/manning" element={<RequireAuth roles={AREA_ROLES.andon}><AndonTv manning /></RequireAuth>} />
      <Route path="/tv/views/:slug" element={<RequireAuth roles={AREA_ROLES.andon}><AndonTv /></RequireAuth>} />
      <Route path="/tv/:slug" element={<RequireAuth roles={AREA_ROLES.andon}><AndonTv /></RequireAuth>} />
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="login" element={<Login />} />
        <Route path="operator/history" element={<RequireAuth roles={AREA_ROLES.operator}><OperatorHistory /></RequireAuth>} />
        <Route path="chat/:workstationId" element={<RequireAuth roles={AREA_ROLES.operator}><LocationChatPage /></RequireAuth>} />
        <Route path="operator" element={<RequireAuth roles={AREA_ROLES.operator}><Operator /></RequireAuth>} />
        <Route path="dashboard" element={<RequireAuth roles={AREA_ROLES.dashboard}><Dashboard /></RequireAuth>} />
        <Route path="dashboard/departments/:departmentId" element={<RequireAuth roles={AREA_ROLES.dashboard}><Dashboard /></RequireAuth>} />
        <Route path="dashboard/zones/:zoneId" element={<RequireAuth roles={AREA_ROLES.dashboard}><Dashboard /></RequireAuth>} />
        <Route path="interruptions/unexplained" element={<RequireAuth roles={AREA_ROLES.production}><UnexplainedIdle /></RequireAuth>} />
        <Route path="dashboard/records" element={<RequireAuth roles={AREA_ROLES.production}><DashboardRecords /></RequireAuth>} />
        <Route path="reporting/labour" element={<RequireAuth roles={AREA_ROLES.dashboard}><LabourReport /></RequireAuth>} />
        <Route path="admin/manning" element={<RequireAuth roles={AREA_ROLES.production}><ManningBuilder /></RequireAuth>} />
        <Route path="admin/orders" element={<RequireAuth roles={AREA_ROLES.production}><Orders /></RequireAuth>} />
        <Route path="admin/calendar" element={<RequireAuth roles={AREA_ROLES.admin}><CalendarAdmin /></RequireAuth>} />
        <Route path="admin" element={<RequireAuth roles={AREA_ROLES.admin}><Admin /></RequireAuth>} />
        <Route path="admin/ownership" element={<RequireAuth roles={AREA_ROLES.admin}><Ownership /></RequireAuth>} />
        <Route path="admin/setup" element={<RequireAuth roles={AREA_ROLES.admin}><SiteSetup /></RequireAuth>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
