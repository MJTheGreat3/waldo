import { NavLink, Route, Routes } from "react-router";

import Footer from "./components/Footer";
import Home from "./pages/Home";
import NotFound from "./pages/NotFound";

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
      </header>
      <main className="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <Footer />
    </div>
  );
}
