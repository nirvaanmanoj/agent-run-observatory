import { useState } from "react";
import { api, useApi } from "../api";
import type { ApiKey } from "../types";
import { Await, formatTime, Notice, useAction } from "../ui";

export function KeysPage({ project }: { project: string }) {
  const url = `/projects/${project}/api-keys`;
  const keys = useApi<ApiKey[]>(url);
  const [secret, setSecret] = useState<string | null>(null);
  const { busy, error, run, submit } = useAction();
  const create = submit(async (form) => {
    const body = { name: form.get("name"), scope: form.get("scope") };
    setSecret((await api<{ key: string }>("POST", url, body)).key);
    keys.reload();
  });
  const revoke = (key: ApiKey) => {
    if (!window.confirm(`Revoke "${key.name}"? Anything using it stops working at once.`)) return;
    void run(async () => {
      await api("DELETE", `${url}/${key.id}`);
      keys.reload();
    });
  };
  return (
    <>
      <h1 className="text-xl font-semibold">API keys</h1>
      {secret && (
        <section className="card space-y-2 border-accent text-sm">
          <h2 className="font-semibold">Copy your new key now. It is not shown again.</h2>
          <code className="block rounded-md bg-page p-2 break-all select-all">{secret}</code>
          <button className="button" onClick={() => setSecret(null)}>
            I have saved it
          </button>
        </section>
      )}
      {error && <Notice>{error}</Notice>}
      <form onSubmit={create} className="grid items-end gap-2 sm:flex">
        <label className="text-sm sm:grow">
          Name
          <input className="field mt-1" name="name" maxLength={100} required />
        </label>
        <label className="text-sm">
          Can do
          <select className="field mt-1" name="scope">
            <option value="ingest">Send traces only (for agents)</option>
            <option value="manage">Also read runs and change criteria</option>
          </select>
        </label>
        <button className="button-primary" disabled={busy}>
          Create key
        </button>
      </form>
      <Await of={keys}>
        {(list) => (
          <ul className="space-y-2">
            {list.map((key) => (
              <li key={key.id} className="card flex items-center justify-between gap-3 text-sm">
                <div className="min-w-0">
                  <p className="font-medium break-words">{key.name}</p>
                  <p className="text-muted">
                    <code>{key.prefix}…</code> · {key.scope} ·{" "}
                    {key.last_used_at ? `last used ${formatTime(key.last_used_at)}` : "never used"}
                  </p>
                </div>
                {key.revoked_at ? (
                  <span className="text-muted">Revoked</span>
                ) : (
                  <button className="button" disabled={busy} onClick={() => revoke(key)}>
                    Revoke
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Await>
    </>
  );
}
