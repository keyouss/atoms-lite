import type { AgentActivity, GenerationRun } from "./generationApi";

const toolLabels: Record<AgentActivity["tool"], string> = {
  list_files: "Listed files",
  read_file: "Read",
  create_file: "Created candidate file",
  update_file: "Updated candidate file",
  delete_file: "Deleted candidate file",
  rename_file: "Renamed candidate file",
};

export function AgentProgress({ run }: { run: GenerationRun }) {
  return (
    <div className="agent-progress">
      {run.plan && (
        <section aria-labelledby="plan-heading">
          <h4 id="plan-heading">Development plan</h4>
          <p>{run.plan.goal}</p>
          <ol>{run.plan.steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
        </section>
      )}
      {run.activity.length > 0 && (
        <details className="agent-activity" open>
          <summary>Tool activity ({run.activity.length})</summary>
          <ol>
            {run.activity.map((activity, index) => (
              <li key={index}>
                <span>{toolLabels[activity.tool]}</span>
                {activity.count !== null && <span> ({activity.count})</span>}
                {activity.path && <code> {activity.path}</code>}
                {activity.new_path && <code> → {activity.new_path}</code>}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}
