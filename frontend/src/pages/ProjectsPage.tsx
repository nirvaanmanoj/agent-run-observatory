import { api, useApi } from "../api";
import { Link, navigate } from "../router";
import type { Project } from "../types";
import { Await, formatTime, Notice, useAction } from "../ui";

export function ProjectsPage() {
  const projects = useApi<Project[]>("/projects");
  const { busy, error, submit } = useAction();
  const create = submit(async (form) => {
    const project = await api<Project>("POST", "/projects", { name: form.get("name") });
    navigate(`/projects/${project.id}`);
  });
  return (
    <>
      <h1 className="text-xl font-semibold">Projects</h1>
      <Await of={projects}>
        {(list) =>
          list.length ? (
            <ul className="grid gap-3 sm:grid-cols-2">
              {list.map((project) => (
                <li key={project.id} className="card">
                  <Link to={`/projects/${project.id}`} className="link font-medium break-words">
                    {project.name}
                  </Link>
                  <p className="text-sm text-muted">Created {formatTime(project.created_at)}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No projects yet. Create one to receive traces.</p>
          )
        }
      </Await>
      <form onSubmit={create} className="flex max-w-md items-end gap-2">
        <label className="grow text-sm">
          New project
          <input className="field mt-1" name="name" maxLength={100} required />
        </label>
        <button className="button-primary" disabled={busy}>
          Create
        </button>
      </form>
      {error && <Notice>{error}</Notice>}
    </>
  );
}
