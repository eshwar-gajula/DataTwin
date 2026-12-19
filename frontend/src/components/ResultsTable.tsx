import { flexRender, getCoreRowModel, useReactTable, type ColumnDef } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowLeft, ArrowRight, ArrowUpRight, CircleDot, FileWarning, Minus, Plus, RefreshCw } from "lucide-react";
import { useMemo, useRef } from "react";
import type { ComparisonRecord } from "../types";

type Props = {
  records: ComparisonRecord[];
  total: number;
  loading: boolean;
  category: string;
  canPrevious: boolean;
  canNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
  onOpen: (record: ComparisonRecord) => void;
  onRefresh: () => void;
};

function categoryIcon(category: string) {
  if (category === "added") return <Plus size={14} aria-hidden="true" />;
  if (category === "removed") return <Minus size={14} aria-hidden="true" />;
  if (category === "ambiguous") return <FileWarning size={14} aria-hidden="true" />;
  if (category === "unchanged") return <CircleDot size={14} aria-hidden="true" />;
  return <RefreshCw size={14} aria-hidden="true" />;
}

function formatKey(record: ComparisonRecord) {
  return Object.entries(record.key ?? {}).map(([key, value]) => `${key}: ${value == null ? "∅" : String(value)}`).join(" · ") || "Unkeyed record";
}

export function ResultsTable(props: Props) {
  const parentRef = useRef<HTMLDivElement>(null);
  const columns = useMemo<ColumnDef<ComparisonRecord>[]>(() => [
    {
      accessorKey: "key",
      header: "Matching key",
      cell: ({ row }) => <div className="result-key"><strong>{formatKey(row.original)}</strong><span>Record {row.original.row_numbers.a ?? row.original.row_numbers.b ?? "—"}</span></div>,
    },
    {
      accessorKey: "changed_columns",
      header: "Finding",
      cell: ({ row }) => {
        const item = row.original;
        const summary = item.status === "modified"
          ? `${item.changed_columns.length} field${item.changed_columns.length === 1 ? "" : "s"} changed`
          : item.status === "ambiguous"
            ? item.reason === "null_key" ? "No matching key" : "Repeated matching key"
            : item.status === "added" ? "Only in new version" : item.status === "removed" ? "Only in previous version" : "No meaningful changes";
        return <div className={`finding finding--${item.status}`}><span className="finding__icon">{categoryIcon(item.status)}</span><span><strong>{summary}</strong>{item.changed_columns.length > 0 && <small>{item.changed_columns.slice(0, 3).join(", ")}{item.changed_columns.length > 3 ? ` +${item.changed_columns.length - 3}` : ""}</small>}</span></div>;
      },
    },
    {
      accessorKey: "decision_state",
      header: "Review",
      cell: ({ row }) => row.original.decision_state ? <span className="review-state">{row.original.decision_state.replaceAll("_", " ")}</span> : row.original.status === "modified" || row.original.status === "ambiguous" ? <span className="review-open">Needs review</span> : <span className="muted">—</span>,
    },
    {
      id: "open",
      header: "",
      cell: ({ row }) => <button className="row-open" type="button" onClick={() => props.onOpen(row.original)} aria-label={`Inspect record ${formatKey(row.original)}`}><ArrowUpRight size={17} aria-hidden="true" /></button>,
    },
  ], [props]);
  const table = useReactTable({ data: props.records, columns, getCoreRowModel: getCoreRowModel() });
  const rows = table.getRowModel().rows;
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 72,
    overscan: 8,
  });
  const virtualRows = virtualizer.getVirtualItems();
  const firstVirtualRow = virtualRows[0];
  const lastVirtualRow = virtualRows.at(-1);

  return (
    <section className="results-panel" aria-labelledby="result-list-heading">
      <div className="results-panel__header">
        <div>
          <h2 id="result-list-heading">{props.category.charAt(0).toUpperCase() + props.category.slice(1)} records</h2>
          <p className="muted">{props.total.toLocaleString()} matching records · open a row to inspect details</p>
        </div>
        <button className="button button--quiet" type="button" onClick={props.onRefresh} disabled={props.loading} aria-label="Refresh results">
          <RefreshCw size={16} className={props.loading ? "spin" : ""} aria-hidden="true" /> Refresh
        </button>
      </div>
      <div className="table-scroll" ref={parentRef} role="region" aria-label={`${props.category} results`} tabIndex={0}>
        <table className="results-table">
          <thead>
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id}>
                {headerGroup.headers.map((header) => <th key={header.id} scope="col">{header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}</th>)}
              </tr>
            ))}
          </thead>
          <tbody>
            {props.loading && rows.length === 0 ? (
              <tr><td colSpan={columns.length}><div className="table-message"><span className="spinner" /> Loading records…</div></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={columns.length}><div className="empty-state empty-state--compact"><div className="empty-state__icon">{categoryIcon(props.category)}</div><strong>No {props.category} records</strong><span>This category is empty for the current comparison.</span></div></td></tr>
            ) : (
              <>
                {firstVirtualRow && firstVirtualRow.start > 0 && (
                  <tr aria-hidden="true"><td colSpan={columns.length} style={{ height: `${firstVirtualRow.start}px`, padding: 0, border: 0 }} /></tr>
                )}
                {virtualRows.map((virtualRow) => {
                  const row = rows[virtualRow.index];
                  if (!row) return null;
                  return <tr key={row.id} data-index={virtualRow.index} ref={virtualizer.measureElement} className="result-row">{row.getVisibleCells().map((cell) => <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}</tr>;
                })}
                {lastVirtualRow && lastVirtualRow.end < rows.length && (
                  <tr aria-hidden="true"><td colSpan={columns.length} style={{ height: `${virtualizer.getTotalSize() - lastVirtualRow.end}px`, padding: 0, border: 0 }} /></tr>
                )}
              </>
            )}
          </tbody>
        </table>
      </div>
      <footer className="pagination">
        <span>Page of up to 50 records</span>
        <div className="pagination__buttons">
          <button className="button button--quiet" type="button" onClick={props.onPrevious} disabled={!props.canPrevious || props.loading}><ArrowLeft size={15} aria-hidden="true" /> Previous</button>
          <button className="button button--quiet" type="button" onClick={props.onNext} disabled={!props.canNext || props.loading}>Next <ArrowRight size={15} aria-hidden="true" /></button>
        </div>
      </footer>
    </section>
  );
}

