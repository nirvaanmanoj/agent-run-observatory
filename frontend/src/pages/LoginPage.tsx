import { useState } from "react";
import { logIn } from "../api";
import { Link } from "../router";
import { Notice, useAction } from "../ui";

export function LoginPage() {
  const [isNew, setIsNew] = useState(false);
  const { busy, error, submit } = useAction();
  const send = submit((form) =>
    logIn(String(form.get("email")), String(form.get("password")), isNew),
  );
  return (
    <main className="mx-auto max-w-sm px-4 py-16">
      <h1 className="text-2xl font-semibold">Agent Run Observatory</h1>
      <p className="mt-1 mb-6 text-sm text-muted">See what your agents did, and whether it worked.</p>
      <Link to="/demo" className="card mb-6 block text-sm">
        <span className="link font-medium">Try the demo without an account →</span>
        <span className="block text-muted">Watch an agent claim success, then see the evidence.</span>
      </Link>
      <form onSubmit={send} className="card space-y-4">
        <h2 className="font-semibold">{isNew ? "Create an account" : "Log in"}</h2>
        <label className="block text-sm">
          Email
          <input className="field mt-1" name="email" type="email" autoComplete="email" required />
        </label>
        <label className="block text-sm">
          Password
          <input
            className="field mt-1"
            name="password"
            type="password"
            autoComplete={isNew ? "new-password" : "current-password"}
            minLength={isNew ? 12 : undefined}
            maxLength={128}
            required
          />
          {isNew && <span className="mt-1 block text-muted">At least 12 characters.</span>}
        </label>
        {error && <Notice>{error}</Notice>}
        <button className="button-primary w-full" disabled={busy}>
          {busy ? "Please wait…" : isNew ? "Create account" : "Log in"}
        </button>
      </form>
      <button className="link mt-4 text-sm" onClick={() => setIsNew(!isNew)}>
        {isNew ? "I already have an account" : "Create an account"}
      </button>
    </main>
  );
}
