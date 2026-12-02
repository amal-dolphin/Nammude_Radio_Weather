import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Show, SignIn, SignUp } from "@clerk/react";
import { Toaster } from "@/components/ui/sonner";
import ClerkAuthProvider from "@/components/auth/ClerkAuthProvider";
import { MeProvider, useMe } from "@/context/MeContext";
import AppShell from "@/components/layout/AppShell";
import AuthLayout from "@/pages/AuthLayout";
import AwaitingAccess from "@/pages/AwaitingAccess";
import Dashboard from "@/pages/Dashboard";
import Generate from "@/pages/Generate";
import ScriptReview from "@/pages/ScriptReview";
import DmaSettings from "@/pages/DmaSettings";
import HistoryPage from "@/pages/History";
import UsersPage from "@/pages/Users";

const AdminOnly = ({ children }) => {
  const { isAdmin } = useMe();
  return isAdmin ? children : <Navigate to="/" replace />;
};

const Gate = () => {
  const { loading, me, error, reload } = useMe();
  if (loading) return <div className="p-10 text-muted-foreground" data-testid="app-loading">Loading studio…</div>;
  if (error || !me) return <AwaitingAccess error={error} onRetry={reload} />;
  if (me.role === "pending") return <AwaitingAccess me={me} onRetry={reload} />;
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Dashboard />} />
        <Route path="generate" element={<Generate />} />
        <Route path="scripts/:id" element={<ScriptReview />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="settings/dmas" element={<AdminOnly><DmaSettings /></AdminOnly>} />
        <Route path="admin/users" element={<AdminOnly><UsersPage /></AdminOnly>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
};

const Protected = () => (
  <>
    <Show when="signed-in"><MeProvider><Gate /></MeProvider></Show>
    <Show when="signed-out"><Navigate to="/sign-in" replace /></Show>
  </>
);

function App() {
  return (
    <BrowserRouter>
      <ClerkAuthProvider>
        <Routes>
          <Route path="/sign-in/*" element={<AuthLayout><SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" withSignUp /></AuthLayout>} />
          <Route path="/sign-up/*" element={<AuthLayout><SignUp routing="path" path="/sign-up" signInUrl="/sign-in" /></AuthLayout>} />
          <Route path="/*" element={<Protected />} />
        </Routes>
        <Toaster theme="dark" position="top-right" />
      </ClerkAuthProvider>
    </BrowserRouter>
  );
}

export default App;
