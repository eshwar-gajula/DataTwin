import { Check, CircleCheck, Clock3, GitMerge, History, Info, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { ComparisonRecord } from "../types";

type DecisionPayload = {
  record_id: string;
  decision: string;
  selected_values?: Record<string, unknown>;
  comment?: string;
  idempotency_key: string;
};

type Props = {
  record: ComparisonRecord;
  onClose: () => void;
  onDecide: (body: DecisionPayload) => Promise<void>;
  saving: boolean;
};

function display(value: unknown) {
  if (value === null || value === undefined) return <span className="null-value">Null</span>;
  if (typeof value === "string") return value === "" ? <span className="null-value">Empty string</span> : value;
  return JSON.stringify(value);
}

export function RecordDrawer({ record, onClose, onDecide, saving }: Props) {
  const [comment, setComment] = useState("");
  const [selectedValues, setSelectedValues] = useState<Record<string, unknown>>({});
  const [confirm, setConfirm] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const changed = useMemo(() => new Set(record.changed_columns), [record.changed_columns]);
  const isAmbiguous = record.status === "ambiguous";

  useEffect(() => {
    setComment("");
    setSelectedValues({});
    setConfirm(null);
    setError(null);
  }, [record.record_id]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !saving) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    document.body.classList.add("drawer-open");
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.classList.remove("drawer-open");
    };
  }, [onClose, saving]);

  async function decide(action: string, values?: Record<string, unknown>) {
    setError(null);
    setConfirm(null);
    try {
      await onDecide({
        record_id: record.record_id,
        decision: action,
        ...(values ? { selected_values: values } : {}),
        ...(comment.trim() ? { comment: comment.trim() } : {}),
        idempotency_key: crypto.randomUUID(),
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The decision could not be saved.");
    }
  }

  const recordTitle = Object.entries(record.key).map(([key, value]) => `${key}: ${value ?? "∅"}`).join(" · ") || "Unkeyed record";
  const entriesA = Object.entries(record.values_a ?? {});
  const entriesB = Object.entries(record.values_b ?? {});
  const allColumns = [...new Set([...entriesA.map(([key]) => key), ...entriesB.map(([key]) => key)])];
  const valuesA = record.values_a ?? {};
  const valuesB = record.values_b ?? {};

  return (
    <div className="drawer-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
      <aside className="record-drawer" role="dialog" aria-modal="true" aria-labelledby="record-title">
        <header className="record-drawer__header">
          <div>
            <span className={`status-pill status-pill--${record.status}`}>{record.status.replaceAll("_", " ")}</span>
            <h2 id="record-title">Record review</h2>
            <p className="muted record-keyline">{recordTitle}</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close record details" onClick={onClose} disabled={saving}><X size={20} aria-hidden="true" /></button>
        </header>

        <div className="record-drawer__body">
          {record.reason && <div className="callout callout--warning"><Info size={17} aria-hidden="true" /><span>{record.reason === "null_key" ? "This row has a null key and cannot be paired safely." : "This key appears multiple times. DataTwin has left the affected rows unmatched."}</span></div>}
          <div className="source-locations">
            {record.row_numbers.a && <span><b>A</b> Source record {record.row_numbers.a}</span>}
            {record.row_numbers.b && <span><b>B</b> Source record {record.row_numbers.b}</span>}
          </div>

          {record.status === "modified" && record.changes?.length ? (
            <section className="field-diffs" aria-labelledby="changes-heading">
              <div className="section-heading"><div><span className="eyebrow">FIELD DIFFS</span><h3 id="changes-heading">What changed</h3></div><span className="count-chip">{record.changes.length}</span></div>
              {record.changes.map((change) => (
                <div className="diff-card" key={change.column}>
                  <div className="diff-card__label">{change.column}{change.column_b !== change.column && <span className="muted"> → {change.column_b}</span>}</div>
                  <div className="diff-card__values">
                    <div><span>Previous</span><strong className="diff-old">{display(change.old_value)}</strong></div>
                    <div className="diff-arrow">→</div>
                    <div><span>New</span><strong className="diff-new">{display(change.new_value)}</strong></div>
                  </div>
                  <details className="policy-details"><summary>Comparison rule</summary><pre>{JSON.stringify(change.comparison_policy, null, 2)}</pre></details>
                </div>
              ))}
            </section>
          ) : (
            <section className="field-diffs" aria-labelledby="values-heading">
              <div className="section-heading"><div><span className="eyebrow">SOURCE VALUES</span><h3 id="values-heading">Record contents</h3></div></div>
              <div className="value-table-wrap">
                <table className="value-table">
                  <thead><tr><th>Field</th><th>Previous</th><th>New</th></tr></thead>
                  <tbody>
                    {allColumns.map((column) => (
                      <tr key={column} className={changed.has(column) ? "value-changed" : ""}>
                        <th scope="row">{column}</th>
                        <td>{Object.hasOwn(valuesA, column) ? display(valuesA[column]) : <span className="null-value">Not present</span>}</td>
                        <td>{Object.hasOwn(valuesB, column) ? display(valuesB[column]) : <span className="null-value">Not present</span>}</td>
                      </tr>
                    ))}
                    {allColumns.length === 0 && Object.entries(record.preview_values ?? {}).map(([column, value]) => <tr key={column}><th scope="row">{column}</th><td colSpan={2}>{display(value)}</td></tr>)}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {record.candidate_matches?.length ? (
            <section className="fuzzy-candidate-review" aria-labelledby="fuzzy-candidate-heading">
              <div className="section-heading"><div><span className="eyebrow">FUZZY SUGGESTIONS</span><h3 id="fuzzy-candidate-heading">Possible counterparts</h3></div><span className="count-chip">{record.candidate_match_count ?? record.candidate_matches.length}</span></div>
              <p className="muted">These are review suggestions only. DataTwin has not paired or changed these source records.</p>
              {record.candidates_truncated && <p className="muted">Showing {record.candidate_matches.length} of {record.candidate_match_count} qualifying candidates. Other candidates still count toward ambiguity.</p>}
              <ol>{record.candidate_matches.map((candidate) => <li key={`${candidate.row_number_a}-${candidate.row_number_b}`}>
                <div className="candidate-review__top"><strong>Previous row {candidate.row_number_a} → Updated row {candidate.row_number_b}</strong><span>{candidate.score.toFixed(1)} / 100</span></div>
                <p>{candidate.reason.replaceAll("_", " ")} · threshold {candidate.threshold} · score margin {candidate.score_margin.toFixed(1)} (required {candidate.ambiguity_margin})</p>
                {candidate.matched_fields.length > 0 && <p>Exact normalized fields: {candidate.matched_fields.join(", ")}</p>}
                <div className="candidate-review__values"><pre>{JSON.stringify(candidate.values_a, null, 2)}</pre><pre>{JSON.stringify(candidate.values_b, null, 2)}</pre></div>
              </li>)}</ol>
            </section>
          ) : null}

          {record.decision && <section className="existing-decision"><div className="section-heading"><div><span className="eyebrow">LATEST DECISION · V{record.decision.version}</span><h3>{record.decision.decision.replaceAll("_", " ")}</h3></div><History size={18} aria-hidden="true" /></div><p>By {record.decision.actor} · {new Date(record.decision.created_at).toLocaleString()}</p>{record.decision.comment && <blockquote>{record.decision.comment}</blockquote>}</section>}

          {record.status === "modified" || isAmbiguous ? (
            <section className="decision-area" aria-labelledby="decision-heading">
              <div className="section-heading"><div><span className="eyebrow">RECONCILIATION</span><h3 id="decision-heading">Record your decision</h3></div><span className="muted">Does not change source files</span></div>
              <label className="field-label" htmlFor="decision-comment">Reason or note <span className="muted">optional</span></label>
              <textarea id="decision-comment" value={comment} maxLength={2000} rows={3} onChange={(event) => setComment(event.target.value)} placeholder="Add context for the audit trail…" />
              {record.status === "modified" && record.changes?.length ? (
                <div className="merge-builder">
                  <div className="merge-builder__title"><GitMerge size={16} aria-hidden="true" /> Choose values for a merged record</div>
                  {record.changes.map((change) => (
                    <div className="merge-row" key={change.column}>
                      <strong>{change.column}</strong>
                      <label><input type="radio" name={`merge-${record.record_id}-${change.column}`} checked={selectedValues[change.column] === change.old_value} onChange={() => setSelectedValues((current) => ({ ...current, [change.column]: change.old_value }))} /> Previous</label>
                      <label><input type="radio" name={`merge-${record.record_id}-${change.column}`} checked={selectedValues[change.column] === change.new_value} onChange={() => setSelectedValues((current) => ({ ...current, [change.column]: change.new_value }))} /> New</label>
                    </div>
                  ))}
                  <button className="button button--secondary button--wide" type="button" disabled={saving || Object.keys(selectedValues).length !== record.changes.length} onClick={() => decide("merge", selectedValues)}><GitMerge size={16} aria-hidden="true" /> Save merged values</button>
                </div>
              ) : null}
              <div className="decision-actions">
                {record.status === "modified" && <>
                  <button className="button button--quiet" type="button" disabled={saving} onClick={() => setConfirm("accept_old")}>Accept previous</button>
                  <button className="button button--primary" type="button" disabled={saving} onClick={() => setConfirm("accept_new")}>Accept new <Check size={16} aria-hidden="true" /></button>
                </>}
                <button className="button button--quiet" type="button" disabled={saving} onClick={() => setConfirm("defer")}><Clock3 size={15} aria-hidden="true" /> Defer</button>
                <button className="button button--quiet" type="button" disabled={saving} onClick={() => setConfirm("mark_resolved")}><CircleCheck size={15} aria-hidden="true" /> Mark resolved</button>
              </div>
              {confirm && <div className="confirm-decision" role="alert"><span>Confirm {confirm.replaceAll("_", " ")} for this record?</span><button type="button" className="button button--primary button--small" disabled={saving} onClick={() => void decide(confirm)}>{saving ? "Saving…" : "Confirm decision"}</button><button type="button" className="button button--quiet button--small" disabled={saving} onClick={() => setConfirm(null)}>Cancel</button></div>}
              {error && <p className="field-error" role="alert">{error}</p>}
            </section>
          ) : null}
        </div>
      </aside>
    </div>
  );
}

