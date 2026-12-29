import { Navigate, Route, Routes } from "react-router-dom";
import ParticipacionPage from "./pages/ParticipacionPage";
import PersonalPage from "./pages/PersonalPage";

export default function App() {
  return (
    <Routes>
      <Route path="/p/:negocioSlug" element={<ParticipacionPage />} />
      <Route path="/personal" element={<PersonalPage />} />
      <Route path="*" element={<Navigate to="/p/los-peques" replace />} />
    </Routes>
  );
}
