import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout, Spinner } from "./components/common";
import { ErrorBoundary } from "./components/ErrorBoundary";
import Assistant from "./pages/Assistant";
import { AppProvider, useApp } from "./state/AppContext";

// Heavier screens (charts, maps) load on demand to keep the voice screen fast on low-end phones.
const MyIssues = lazy(() => import("./pages/MyIssues"));
const IssueDetail = lazy(() => import("./pages/IssueDetail"));
const Admin = lazy(() => import("./pages/Admin"));
const Support = lazy(() => import("./pages/Support"));
const Transparency = lazy(() => import("./pages/Transparency"));
const Region = lazy(() => import("./pages/Region"));
const Explore = lazy(() => import("./pages/Explore"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Profile = lazy(() => import("./pages/Profile"));
const Login = lazy(() => import("./pages/Login"));

function NotFound() {
  const { t } = useApp();
  return <p className="muted">{t("pageNotFound")}</p>;
}

export default function App() {
  return (
    <ErrorBoundary>
    <AppProvider>
      <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Suspense fallback={<Spinner />}>
          <Routes>
            <Route element={<Layout />}>
              <Route index element={<Assistant />} />
              <Route path="mine" element={<MyIssues />} />
              <Route path="issues/:id" element={<IssueDetail />} />
              <Route path="map" element={<Explore />} />
              <Route path="dashboard" element={<Dashboard />} />
              <Route path="me" element={<Profile />} />
              <Route path="login" element={<Login />} />
              <Route path="admin" element={<Admin />} />
              <Route path="support" element={<Support />} />
              <Route path="transparency" element={<Transparency />} />
              <Route path="regions" element={<Region />} />
              <Route path="regions/:code" element={<Region />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </AppProvider>
    </ErrorBoundary>
  );
}
