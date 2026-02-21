import { Routes, Route } from 'react-router-dom'
import Home from './pages/Home.jsx'
import CompanyDashboard from './pages/CompanyDashboard.jsx'
import DirectorProfile from './pages/DirectorProfile.jsx'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/company/:ticker" element={<CompanyDashboard />} />
      <Route path="/director/:personId" element={<DirectorProfile />} />
    </Routes>
  )
}
