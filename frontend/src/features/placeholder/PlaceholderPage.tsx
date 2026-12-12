import { Panel } from "../../components/ui";

export function PlaceholderPage({
  title,
  lead,
  status,
  items,
}: {
  title: string;
  lead: string;
  status: string;
  items: string[];
}) {
  return (
    <div className="page">
      <header className="page__header">
        <h1>{title}</h1>
        <p className="page__lead">{lead}</p>
      </header>
      <Panel title="Status" id="placeholder-heading">
        <p className="placeholder__status">{status}</p>
        <ul className="list">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}
