import { useAuth } from "../../app/AuthProvider";
import { Badge, Button, Panel } from "../../components/ui";

export function AdminPage() {
  const { state, logout } = useAuth();
  const actor = state.status === "authenticated" ? state.actor : null;

  return (
    <div className="page">
      <header className="page__header">
        <h1>Administration</h1>
        <p className="page__lead">
          Account and session information. Administrative endpoints are not implemented in this
          build, so this page does not offer user or licence management.
        </p>
      </header>

      <Panel title="Current account" id="account-heading">
        <dl className="facts">
          <dt>Email</dt>
          <dd>{actor?.email ?? "Not signed in"}</dd>
          <dt>Roles</dt>
          <dd>
            {actor && actor.roles.length > 0
              ? actor.roles.map((role) => (
                  <Badge key={role} tone="info">
                    {role}
                  </Badge>
                ))
              : "None"}
          </dd>
          <dt>Session</dt>
          <dd>Opaque token in an HttpOnly cookie. Signing out revokes it on the server.</dd>
        </dl>
        <Button variant="ghost" onClick={() => void logout()}>
          Sign out
        </Button>
      </Panel>

      <Panel title="Not implemented" id="admin-missing-heading">
        <ul className="list">
          <li>User and role management endpoints.</li>
          <li>Licence register editing and permission decisions.</li>
          <li>Audit log viewer.</li>
          <li>PROJ grid verification screen.</li>
          <li>Job queue and processing monitor.</li>
        </ul>
        <p className="note">
          These are tracked in the verification register. None of them is faked here.
        </p>
      </Panel>
    </div>
  );
}
