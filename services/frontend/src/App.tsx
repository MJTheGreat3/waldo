import { NavLink, Route, Routes } from "react-router";

import RequireAuth from "./auth/RequireAuth";
import Footer from "./components/Footer";
import UserMenu from "./components/UserMenu";
import Account from "./pages/Account";
import Home from "./pages/Home";
import Login from "./pages/Login";
import NotFound from "./pages/NotFound";
import Register from "./pages/Register";

export default function App() {
  return (
    <div className="layout">
      <header className="header">
        <NavLink to="/" className="brand">
          Waldo
        </NavLink>
        <nav aria-label="Main">
          <NavLink to="/">Home</NavLink>
        </nav>
        <UserMenu />
      </header>
      <main className="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route
            path="/account"
            element={
              <RequireAuth>
                <Account />
              </RequireAuth>
            }
          />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <Footer />
    </div>
  );
}
