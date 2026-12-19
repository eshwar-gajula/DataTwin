import { Copy, FileWarning, Hash, MapPin } from "lucide-react";
import type { DuplicateGroup } from "../types";

type Props = {
  groups: DuplicateGroup[];
  total: number;
  loading: boolean;
  canNext: boolean;
  canPrevious: boolean;
  onNext: () => void;
  onPrevious: () => void;
};

export function DuplicatesPanel(props: Props) {
  return (
    <section className="results-panel" aria-labelledby="duplicate-list-heading">
      <div className="results-panel__header">
        <div><h2 id="duplicate-list-heading">Duplicate groups</h2><p className="muted">{props.total.toLocaleString()} groups · exact repeated rows and repeated matching keys are tracked separately</p></div>
        <span className="status-pill status-pill--ambiguous"><FileWarning size={14} aria-hidden="true" /> Review separately</span>
      </div>
      {props.loading && props.groups.length === 0 ? <div className="table-message"><span className="spinner" /> Loading duplicate groups…</div> : props.groups.length === 0 ? (
        <div className="empty-state empty-state--compact"><div className="empty-state__icon"><Copy size={18} aria-hidden="true" /></div><strong>No duplicate groups</strong><span>Neither dataset contains repeated rows or matching keys.</span></div>
      ) : (
        <div className="duplicate-list">
          {props.groups.map((group) => (
            <article className="duplicate-card" key={group.record_id}>
              <div className="duplicate-card__icon">{group.group_type === "exact_row" ? <Copy size={18} aria-hidden="true" /> : <Hash size={18} aria-hidden="true" />}</div>
              <div className="duplicate-card__body">
                <div className="duplicate-card__title"><strong>{group.group_type === "exact_row" ? "Exact duplicate rows" : "Duplicate matching key"}</strong><span className={`dataset-chip dataset-chip--${group.side}`}>Dataset {group.side.toUpperCase()}</span></div>
                {group.key && <p className="duplicate-key">{Object.entries(group.key).map(([key, value]) => `${key}: ${value ?? "∅"}`).join(" · ")}</p>}
                {group.preview_values && <p className="duplicate-key">{Object.entries(group.preview_values).map(([key, value]) => `${key}: ${value ?? "∅"}`).join(" · ")}</p>}
                <span className="duplicate-locations"><MapPin size={14} aria-hidden="true" /> Source records {group.row_numbers.join(", ")}{group.locations_truncated ? " and more" : ""}</span>
              </div>
              <div className="duplicate-card__count"><strong>{group.count.toLocaleString()}</strong><span>rows</span></div>
            </article>
          ))}
        </div>
      )}
      <footer className="pagination"><span>Use a different or composite key to avoid ambiguous matches.</span><div className="pagination__buttons"><button className="button button--quiet" type="button" disabled={!props.canPrevious || props.loading} onClick={props.onPrevious}>Previous</button><button className="button button--quiet" type="button" disabled={!props.canNext || props.loading} onClick={props.onNext}>Next</button></div></footer>
    </section>
  );
}

