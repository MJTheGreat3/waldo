import { useAuth } from "../auth/AuthContext";

export default function Account() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <section className="card">
      <h1>Your account</h1>
      <dl className="details">
        <dt>Name</dt>
        <dd>{user.display_name}</dd>
        <dt>Email</dt>
        <dd>{user.email}</dd>
        <dt>Role</dt>
        <dd>{user.role}</dd>
      </dl>
    </section>
  );
}
