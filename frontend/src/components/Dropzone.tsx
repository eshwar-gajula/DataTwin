import { FileSpreadsheet, FileUp, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Dataset } from "../types";

type Props = {
  side: "a" | "b";
  dataset: Dataset | null;
  datasets: Dataset[];
  busy: boolean;
  error: string | null;
  onUpload: (file: File, side: "a" | "b") => void;
  onRemove: (side: "a" | "b") => void;
  onSelect: (dataset: Dataset, side: "a" | "b") => void;
};

export function Dropzone({ side, dataset, datasets, busy, error, onUpload, onRemove, onSelect }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [preview, setPreview] = useState<{ row_number: number; values: Record<string, unknown> }[]>([]);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const title = side === "a" ? "Previous version" : "New version";

  useEffect(() => {
    let active = true;
    setPreview([]);
    setPreviewError(null);
    if (dataset) {
      void api.preview(dataset.id).then((result) => {
        if (active) setPreview(result.rows);
      }).catch((reason) => {
        if (active) setPreviewError(reason instanceof Error ? reason.message : "A row preview could not be loaded.");
      });
    }
    return () => { active = false; };
  }, [dataset?.id]);

  function pick(file?: File) {
    if (file) onUpload(file, side);
  }

  return (
    <section className={`file-card ${dragging ? "file-card--dragging" : ""}`} aria-label={`${title} dataset`}>
      <div className="file-card__topline">
        <div className="file-card__number">{side === "a" ? "01" : "02"}</div>
        <span className="eyebrow">DATASET {side.toUpperCase()}</span>
      </div>
      <h3>{title}</h3>
      <p className="muted">{side === "a" ? "The baseline you want to compare from." : "The latest file to check for changes."}</p>
      {datasets.length > 0 && <div className="saved-dataset-select"><label htmlFor={`dataset-select-${side}`}>Use an uploaded dataset</label><select id={`dataset-select-${side}`} disabled={busy} value={dataset?.id ?? ""} onChange={(event) => { const selected = datasets.find((item) => item.id === event.currentTarget.value); if (selected) onSelect(selected, side); }}><option value="">Choose a saved file…</option>{datasets.map((item) => <option key={item.id} value={item.id}>{item.filename} · {item.row_count.toLocaleString()} rows</option>)}</select></div>}
      <input
        ref={inputRef}
        className="sr-only"
        type="file"
        accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        aria-label={`Choose ${title} CSV or Excel workbook`}
        onChange={(event) => {
          pick(event.currentTarget.files?.[0]);
          event.currentTarget.value = "";
        }}
      />
      {dataset ? (
        <div className="uploaded-file">
          <div className="uploaded-file__icon"><FileSpreadsheet size={21} aria-hidden="true" /></div>
          <div className="uploaded-file__details">
            <strong title={dataset.filename}>{dataset.filename}</strong>
            <span>{dataset.row_count.toLocaleString()} records · {dataset.column_count} fields · {dataset.format.toUpperCase()}</span>
          </div>
          <div className="uploaded-file__actions">
            <button className="button button--quiet button--small uploaded-file__replace" type="button" onClick={() => inputRef.current?.click()} disabled={busy}><FileUp size={14} aria-hidden="true" /> Replace</button>
            <button className="icon-button uploaded-file__remove" type="button" onClick={() => onRemove(side)} disabled={busy} aria-label={`Remove ${title}`} title="Remove file"><X size={17} aria-hidden="true" /></button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          className="drop-target"
          onClick={() => inputRef.current?.click()}
          onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            pick(event.dataTransfer.files[0]);
          }}
          disabled={busy}
          aria-label={`Choose or drop ${title} CSV or XLSX file`}
        >
          {busy ? <LoaderCircle className="spin" size={25} aria-hidden="true" /> : <FileUp size={25} aria-hidden="true" />}
          <strong>{busy ? "Reading your file…" : "Drop a file here or browse"}</strong>
          <span>CSV or XLSX · up to your configured file limit</span>
        </button>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
      {dataset && <SchemaPreview dataset={dataset} rows={preview} previewError={previewError} />}
    </section>
  );
}

function SchemaPreview({ dataset, rows, previewError }: { dataset: Dataset; rows: { row_number: number; values: Record<string, unknown> }[]; previewError: string | null }) {
  return (
    <details className="schema-preview">
      <summary>Schema preview <span>{dataset.column_count} fields</span></summary>
      <div className="schema-preview__table" role="region" aria-label={`${dataset.filename} schema`} tabIndex={0}>
        <table>
          <thead><tr><th>Field</th><th>Type</th><th>Blank</th><th>Example</th></tr></thead>
          <tbody>
            {dataset.schema.columns.slice(0, 12).map((column) => (
              <tr key={column.name}>
                <th scope="row">{column.name}</th>
                <td>{column.inferred_type}</td>
                <td>{column.null_count + column.empty_count}</td>
                <td className="sample-value">{column.examples[0] == null ? "—" : String(column.examples[0])}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {dataset.column_count > 12 && <p className="muted schema-more">Showing the first 12 columns.</p>}
        {dataset.schema.sheet_name && <p className="muted schema-more">Worksheet: {dataset.schema.sheet_name}</p>}
        <h4 className="sample-rows-heading">First five source rows</h4>
        {previewError ? <p className="field-error" role="alert">{previewError}</p> : rows.length > 0 ? <div className="schema-preview__table sample-rows-table" role="region" aria-label={`${dataset.filename} sample rows`} tabIndex={0}><table><thead><tr><th>Row</th>{dataset.schema.columns.slice(0, 8).map((column) => <th key={column.name}>{column.name}</th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.row_number}><th scope="row">{row.row_number}</th>{dataset.schema.columns.slice(0, 8).map((column) => <td key={column.name} title={String(row.values[column.name] ?? "")}>{row.values[column.name] == null ? "Null" : String(row.values[column.name])}</td>)}</tr>)}</tbody></table></div> : <p className="muted schema-more">Loading row preview…</p>}
      </div>
    </details>
  );
}

