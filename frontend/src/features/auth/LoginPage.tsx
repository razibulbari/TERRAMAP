import { useState } from "react";

import { Button, Field } from "../../components/ui";
import { useAuth } from "../../app/AuthProvider";
import { ApiError } from "../../lib/api";

export function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (caught) {
      const message =
        caught instanceof ApiError
          ? caught.status === 401
            ? "Email or password is not correct."
            : caught.message
          : "Sign in failed.";
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login" id="main">
      <div className="login__panel">
        <p className="brand__mark">TERRAMAP</p>
        <h1>Sign in</h1>
        <p className="login__intro">
          Scientific GIS for Khulna District. Access to catalogue records follows the licence
          register, so an account may still see an empty catalogue.
        </p>
        <form onSubmit={onSubmit} noValidate>
          <Field label="Email">
            <input
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Field>
          <Field label="Password">
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
          <Button type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>
        </form>
        <p className="login__note">
          Accounts are created by an administrator. This build has no self-registration.
        </p>
      </div>
    </main>
  );
}
