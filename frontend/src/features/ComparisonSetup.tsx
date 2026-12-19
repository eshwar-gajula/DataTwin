import { ArrowDown, ArrowRightLeft, BadgeCheck, Check, ChevronDown, CircleAlert, CircleHelp, LoaderCircle, Save, Search, ShieldCheck, SlidersHorizontal, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import type { ComparisonConfig, Dataset, Preflight, Profile } from "../types";

type Props = {
  datasetA: Dataset;
  datasetB: Dataset;
  config: ComparisonConfig;
  profiles: Profile[];
  preflight: Preflight | null;
  busy: boolean;
  onConfig: (config: ComparisonConfig) => void;
  onPreflight: () => void;
  onCompare: () => void;
  onSaveProfile: (name: string) => void;
  onLoadProfile: (profile: Profile) => void;
};

function updateConfig(config: ComparisonConfig, change: Partial<ComparisonConfig>): ComparisonConfig {
  return { ...config, ...change };
}

export function ComparisonSetup(props: Props) {
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [profileName, setProfileName] = useState("");
  const [profileError, setProfileError] = useState<string | null>(null);
  const [columnSearch, setColumnSearch] = useState("");
  const [mappingFilter, setMappingFilter] = useState<"all" | "mapped" | "unmapped">("all");
  const columnsA = props.datasetA.schema.columns;
  const columnsB = props.datasetB.schema.columns;
  const namesB = useMemo(() => new Set(columnsB.map((column) => column.name)), [columnsB]);
  const commonCount = columnsA.filter((column) => namesB.has(props.config.matching.column_mapping[column.name] ?? column.name)).length;
  const mappings = props.config.matching.column_mapping;
  const hasKeys = props.config.matching.key_columns.length > 0 && props.config.matching.key_columns.every((key) => (mappings[key] ?? key) !== "");
  const visibleColumns = columnsA.filter((column) => {
    const matchesSearch = column.name.toLocaleLowerCase().includes(columnSearch.trim().toLocaleLowerCase());
    const isMapped = Boolean(mappedName(column.name));
    return matchesSearch && (mappingFilter === "all" || (mappingFilter === "mapped" ? isMapped : !isMapped));
  });
  const fuzzyConfigured = !props.config.comparison.fuzzy_matching || (
    props.config.fuzzy.blocking_columns.length > 0 && props.config.fuzzy.candidate_columns.length > 0
  );

  function mappedName(aName: string) {
    return mappings[aName] ?? (namesB.has(aName) ? aName : "");
  }

  function setMapping(aName: string, bName: string) {
    const next = { ...mappings };
    if (!bName || (aName === bName && namesB.has(aName))) delete next[aName];
    else next[aName] = bName;
    props.onConfig(updateConfig(props.config, { matching: { ...props.config.matching, column_mapping: next } }));
  }

  function toggleKey(aName: string) {
    const current = props.config.matching.key_columns;
    const next = current.includes(aName) ? current.filter((item) => item !== aName) : [...current, aName];
    props.onConfig(updateConfig(props.config, { matching: { ...props.config.matching, key_columns: next } }));
  }

  function toggleList(key: "ignore_columns" | "case_insensitive_columns", column: string) {
    const current = key === "ignore_columns" ? props.config.comparison.ignore_columns : props.config.normalization.case_insensitive_columns;
    const next = current.includes(column) ? current.filter((item) => item !== column) : [...current, column];
    if (key === "ignore_columns") {
      props.onConfig(updateConfig(props.config, { comparison: { ...props.config.comparison, ignore_columns: next } }));
    } else {
      props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, case_insensitive_columns: next } }));
    }
  }

  function toggleFuzzyColumn(key: "blocking_columns" | "candidate_columns", column: string) {
    const current = props.config.fuzzy[key];
    const next = current.includes(column)
      ? current.filter((item) => item !== column)
      : [...current, column];
    props.onConfig(updateConfig(props.config, { fuzzy: { ...props.config.fuzzy, [key]: next } }));
  }

  function updateFuzzyNumber(key: "score_threshold" | "ambiguity_margin" | "candidate_limit", raw: string) {
    const value = Number(raw);
    if (!Number.isFinite(value)) return;
    props.onConfig(updateConfig(props.config, { fuzzy: { ...props.config.fuzzy, [key]: value } }));
  }

  function setType(column: string, value: "native" | "text" | "decimal" | "date") {
    const next = { ...props.config.normalization.column_types, [column]: value };
    const dateFormats = { ...props.config.normalization.date_formats };
    if (value !== "date") delete dateFormats[column];
    props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, column_types: next, date_formats: dateFormats } }));
  }

  function setTolerance(column: string, property: "absolute" | "relative", raw: string) {
    const existing = props.config.comparison.numeric_tolerances[column] ?? { absolute: 0, relative: 0 };
    const parsed = raw === "" ? 0 : Number(raw);
    const next = { ...props.config.comparison.numeric_tolerances };
    if (!Number.isFinite(parsed) || parsed < 0 || (!existing.absolute && !existing.relative && !parsed)) {
      delete next[column];
    } else {
      next[column] = { ...existing, [property]: parsed };
    }
    props.onConfig(updateConfig(props.config, { comparison: { ...props.config.comparison, numeric_tolerances: next } }));
  }

  function saveProfile() {
    const name = profileName.trim();
    if (!name) {
      setProfileError("Enter a profile name first.");
      return;
    }
    if (name.length > 120) {
      setProfileError("Profile names can be up to 120 characters.");
      return;
    }
    setProfileError(null);
    props.onSaveProfile(name);
    setProfileName("");
  }

  return (
    <section className="setup-card" aria-labelledby="setup-heading">
      <header className="setup-card__header">
        <div className="setup-title-icon"><SlidersHorizontal size={19} aria-hidden="true" /></div>
        <div><span className="eyebrow">MATCHING RULES</span><h2 id="setup-heading">Tell DataTwin how to pair records</h2><p className="muted">Choose a key that uniquely identifies one record in each file.</p></div>
      </header>

      <div className="profile-tools">
        <label className="sr-only" htmlFor="profile-select">Load a saved profile</label>
        <select id="profile-select" defaultValue="" onChange={(event) => { const profile = props.profiles.find((item) => item.id === event.currentTarget.value); if (profile) props.onLoadProfile(profile); event.currentTarget.value = ""; }}>
          <option value="">Load a saved profile…</option>
          {props.profiles.map((profile) => <option key={profile.id} value={profile.id}>{profile.name}</option>)}
        </select>
        <div className="profile-save">
          <label className="sr-only" htmlFor="profile-name">New profile name</label>
          <input id="profile-name" value={profileName} onChange={(event) => { setProfileName(event.target.value); setProfileError(null); }} onKeyDown={(event) => { if (event.key === "Enter") saveProfile(); }} maxLength={120} placeholder="Save these rules as…" />
          <button className="button button--quiet button--small" type="button" onClick={saveProfile}><Save size={15} aria-hidden="true" /> Save</button>
        </div>
      </div>
      {profileError && <p className="field-error">{profileError}</p>}

      <div className="key-selection">
        <div className="key-advisor-intro">
          <div className="key-advisor-intro__icon"><ShieldCheck size={18} aria-hidden="true" /></div>
          <div><strong>Choose how one record is identified</strong><p>A key may be one field or a combination. DataTwin checks blanks and duplicates before any comparison.</p></div>
        </div>
        <div className="key-selection__heading"><div><h3>Match fields</h3><p className="muted">Map equivalent fields first, then mark every field used in the record key.</p></div><span className="count-chip">{props.config.matching.key_columns.length} key field{props.config.matching.key_columns.length === 1 ? "" : "s"}</span></div>
        <div className="field-tools">
          <label className="field-search"><Search size={15} aria-hidden="true" /><span className="sr-only">Search fields</span><input type="search" value={columnSearch} onChange={(event) => setColumnSearch(event.target.value)} placeholder="Search fields…" /></label>
          <label className="field-filter"><span>Show</span><select value={mappingFilter} onChange={(event) => setMappingFilter(event.target.value as "all" | "mapped" | "unmapped")}><option value="all">All fields ({columnsA.length})</option><option value="mapped">Mapped ({commonCount})</option><option value="unmapped">Needs mapping ({columnsA.length - commonCount})</option></select></label>
          <span className="field-tools__hint">{visibleColumns.length} shown · {commonCount} mapped</span>
        </div>
        <div className="field-map-head"><span>Key</span><span>Previous version</span><span>Maps to updated version</span></div>
        <div className="field-map-list">
          {visibleColumns.map((column) => {
            const target = mappedName(column.name);
            const targetColumn = columnsB.find((item) => item.name === target);
            const checked = props.config.matching.key_columns.includes(column.name);
            const blankCountA = column.null_count + column.empty_count;
            const blankCountB = targetColumn ? targetColumn.null_count + targetColumn.empty_count : null;
            return (
              <div className={`field-map-row ${checked ? "field-map-row--selected" : ""}`} key={column.name}>
                <label className="check-wrap"><input type="checkbox" checked={checked} onChange={() => toggleKey(column.name)} disabled={!target} /><span className="checkmark"><Check size={13} aria-hidden="true" /></span><span className="sr-only">Use {column.name} as a matching key</span></label>
                <div className="field-name"><strong title={column.name}>{column.name}</strong><small>{column.inferred_type} · {props.datasetA.row_count ? Math.round((blankCountA / props.datasetA.row_count) * 100) : 0}% blank</small></div>
                <div className="field-target"><ArrowRightLeft size={14} aria-hidden="true" /><label className="sr-only" htmlFor={`map-${column.name}`}>Map {column.name} to updated dataset field</label><select id={`map-${column.name}`} value={target} onChange={(event) => setMapping(column.name, event.target.value)}><option value="">No mapping</option>{columnsB.map((targetColumn) => <option key={targetColumn.name} value={targetColumn.name}>{targetColumn.name} · {targetColumn.inferred_type}</option>)}</select></div>
                {targetColumn && <div className="field-map-row__target-meta">Updated: {targetColumn.name} · {targetColumn.inferred_type} · {props.datasetB.row_count ? Math.round(((blankCountB ?? 0) / props.datasetB.row_count) * 100) : 0}% blank</div>}
              </div>
            );
          })}
          {visibleColumns.length === 0 && <div className="field-map-empty">No fields match this search and filter.</div>}
        </div>
        {props.config.matching.key_columns.length > 0 && <div className="selected-key-summary"><span className="selected-key-summary__label">Selected record key</span><div>{props.config.matching.key_columns.map((key) => <span className="key-pill" key={key}>{key} <button type="button" aria-label={`Remove ${key} from matching key`} onClick={() => toggleKey(key)}>×</button></span>)}</div></div>}
        {!hasKeys && <p className="helper-line"><CircleHelp size={15} aria-hidden="true" /> Select at least one mapped field as the record key. A name that looks like an ID is not assumed to be unique.</p>}
        {hasKeys && <p className="helper-line"><CircleHelp size={15} aria-hidden="true" /> Blank or duplicate keys are kept for review and never paired arbitrarily. The selected fields are checked against every row.</p>}
        {commonCount === 0 && <p className="callout callout--warning"><CircleHelp size={16} aria-hidden="true" /><span>No fields are currently mapped between these files. Choose matching fields above before preflight.</span></p>}
      </div>

      <div className="simple-rules">
        <label className="toggle-row"><span><strong>Trim surrounding whitespace</strong><small>For matching and field comparisons</small></span><input type="checkbox" checked={props.config.normalization.trim_whitespace} onChange={(event) => props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, trim_whitespace: event.target.checked } }))} /><span className="toggle" aria-hidden="true" /></label>
        <label className="toggle-row"><span><strong>Treat null and empty as equal</strong><small>Off by default; only applies when enabled here</small></span><input type="checkbox" checked={props.config.normalization.null_equals_empty} onChange={(event) => props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, null_equals_empty: event.target.checked } }))} /><span className="toggle" aria-hidden="true" /></label>
        <label className="toggle-row"><span><strong>Find exact duplicate rows</strong><small>Reported separately from duplicate matching keys</small></span><input type="checkbox" checked={props.config.comparison.detect_exact_duplicates} onChange={(event) => props.onConfig(updateConfig(props.config, { comparison: { ...props.config.comparison, detect_exact_duplicates: event.target.checked } }))} /><span className="toggle" aria-hidden="true" /></label>
      </div>

      <details className="advanced-rules" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
        <summary><span><Sparkles size={16} aria-hidden="true" /> Advanced field rules</span><ChevronDown size={16} aria-hidden="true" /></summary>
        <div className="advanced-rules__body">
          <p className="muted">Rules use Dataset A field names. Unmapped fields are reported as schema differences and are not compared.</p>
          <div className="rules-table-wrap"><table className="rules-table"><thead><tr><th>Field</th><th>Type rule</th><th>Case fold</th><th>Ignore changes</th></tr></thead><tbody>
            {columnsA.map((column) => {
              const type = props.config.normalization.column_types[column.name] ?? "native";
              return <tr key={column.name}><th scope="row"><span>{column.name}</span><small>{column.inferred_type}</small></th><td><label className="sr-only" htmlFor={`type-${column.name}`}>Comparison type for {column.name}</label><select id={`type-${column.name}`} value={type} onChange={(event) => setType(column.name, event.target.value as "native" | "text" | "decimal" | "date")}><option value="native">Keep source type</option><option value="text">Text</option><option value="decimal">Decimal number</option><option value="date">Date/time</option></select>{type === "date" && <input className="date-format-input" aria-label={`Strict date format for ${column.name}`} placeholder="%Y-%m-%d" value={props.config.normalization.date_formats[column.name] ?? ""} onChange={(event) => props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, date_formats: { ...props.config.normalization.date_formats, [column.name]: event.target.value } } }))} />}{type === "decimal" && <input className="precision-input" type="number" aria-label={`Decimal places for ${column.name}`} min={0} max={18} placeholder="Precision" value={props.config.normalization.decimal_places[column.name] ?? ""} onChange={(event) => { const next = { ...props.config.normalization.decimal_places }; if (event.target.value === "") delete next[column.name]; else next[column.name] = Number(event.target.value); props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, decimal_places: next } })); }} />}</td><td><input type="checkbox" aria-label={`Compare ${column.name} without case sensitivity`} checked={props.config.normalization.case_insensitive_columns.includes(column.name)} onChange={() => toggleList("case_insensitive_columns", column.name)} /></td><td><input type="checkbox" aria-label={`Ignore changes in ${column.name}`} checked={props.config.comparison.ignore_columns.includes(column.name)} onChange={() => toggleList("ignore_columns", column.name)} /></td></tr>;
            })}
          </tbody></table></div>
          <div className="tolerance-rules"><div><h4>Numeric tolerance</h4><p className="muted">For a selected decimal field, a change is ignored within either threshold.</p></div><div className="tolerance-list">{columnsA.map((column) => <div className="tolerance-row" key={column.name}><strong>{column.name}</strong><label>Absolute <input type="number" min={0} step="any" value={props.config.comparison.numeric_tolerances[column.name]?.absolute ?? ""} onChange={(event) => setTolerance(column.name, "absolute", event.target.value)} aria-label={`Absolute tolerance for ${column.name}`} /></label><label>Relative <input type="number" min={0} step="any" value={props.config.comparison.numeric_tolerances[column.name]?.relative ?? ""} onChange={(event) => setTolerance(column.name, "relative", event.target.value)} aria-label={`Relative tolerance for ${column.name}`} /></label></div>)}</div></div>
          <label className="toggle-row toggle-row--unicode"><span><strong>Unicode normalization</strong><small>Canonical form for text matching</small></span><select value={props.config.normalization.unicode_normalization} onChange={(event) => props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, unicode_normalization: event.target.value as ComparisonConfig["normalization"]["unicode_normalization"] } }))}><option>NFC</option><option>NFD</option><option>NFKC</option><option>NFKD</option><option value="none">None</option></select></label>
          <label className="toggle-row toggle-row--unicode"><span><strong>Timezone policy</strong><small>Strict date parsing; ambiguous formats are not guessed</small></span><select value={props.config.normalization.timezone_policy} onChange={(event) => props.onConfig(updateConfig(props.config, { normalization: { ...props.config.normalization, timezone_policy: event.target.value as "preserve" | "utc" } }))}><option value="preserve">Preserve source offsets</option><option value="utc">Compare instants in UTC</option></select></label>
          <section className="fuzzy-rules" aria-labelledby="fuzzy-rules-heading">
            <label className="toggle-row"><span><strong id="fuzzy-rules-heading">Suggest possible matches</strong><small>Opt in to bounded fuzzy suggestions for unmatched rows; suggestions always need human review.</small></span><input type="checkbox" checked={props.config.comparison.fuzzy_matching} onChange={(event) => props.onConfig(updateConfig(props.config, { comparison: { ...props.config.comparison, fuzzy_matching: event.target.checked } }))} /><span className="toggle" aria-hidden="true" /></label>
            {props.config.comparison.fuzzy_matching && <>
              <p className="muted">Rows are compared only inside exact blocks. Large blocks are skipped to keep work bounded. DataTwin never applies a suggested match automatically.</p>
              <div className="fuzzy-field-groups">
                <fieldset><legend>Exact blocking fields</legend><p className="muted">Choose fields that must match exactly on both files.</p>{columnsA.filter((column) => mappedName(column.name)).map((column) => <label key={`block-${column.name}`}><input type="checkbox" checked={props.config.fuzzy.blocking_columns.includes(column.name)} onChange={() => toggleFuzzyColumn("blocking_columns", column.name)} /> {column.name}</label>)}</fieldset>
                <fieldset><legend>Candidate fields</legend><p className="muted">Choose fields to score for similarity.</p>{columnsA.filter((column) => mappedName(column.name)).map((column) => <label key={`candidate-${column.name}`}><input type="checkbox" checked={props.config.fuzzy.candidate_columns.includes(column.name)} onChange={() => toggleFuzzyColumn("candidate_columns", column.name)} /> {column.name}</label>)}</fieldset>
              </div>
              <div className="fuzzy-numbers">
                <label>Minimum score <input type="number" min={0} max={100} step={1} value={props.config.fuzzy.score_threshold} onChange={(event) => updateFuzzyNumber("score_threshold", event.target.value)} aria-label="Minimum fuzzy score" /></label>
                <label>Ambiguity margin <input type="number" min={0} max={100} step={1} value={props.config.fuzzy.ambiguity_margin} onChange={(event) => updateFuzzyNumber("ambiguity_margin", event.target.value)} aria-label="Fuzzy ambiguity margin" /></label>
                <label>Suggestions per row <input type="number" min={1} max={5} step={1} value={props.config.fuzzy.candidate_limit} onChange={(event) => updateFuzzyNumber("candidate_limit", event.target.value)} aria-label="Fuzzy suggestion limit" /></label>
              </div>
              {!fuzzyConfigured && <p className="field-error">Select at least one exact blocking field and one candidate field before running preflight.</p>}
            </>}
          </section>
        </div>
      </details>

      {props.preflight && (
        <div className="preflight-box" aria-live="polite">
          {(() => {
            const keyWarnings = props.preflight.warnings.filter((warning) => ["DUPLICATE_KEYS_A", "DUPLICATE_KEYS_B", "NULL_KEYS"].includes(warning.code));
            const safeA = props.preflight.unique_key_rows_a;
            const safeB = props.preflight.unique_key_rows_b;
            const ready = keyWarnings.length === 0;
            return <>
              <div className="preflight-box__title"><span className={ready ? "preflight-dot" : "preflight-dot preflight-dot--warning"} />{ready ? "Every selected key is present and unique" : "Some rows need key review"}<span className="preflight-box__key">{props.config.matching.key_columns.join(" + ")}</span></div>
              <div className="key-readiness-grid">
                <KeyReadinessCard label="Previous dataset" safeRows={safeA} totalRows={props.preflight.row_count_a} ambiguousRows={props.preflight.ambiguous_duplicate_key_rows_a} duplicateGroups={props.preflight.duplicate_key_count_a} blankRows={props.preflight.null_key_rows_a} />
                <KeyReadinessCard label="Updated dataset" safeRows={safeB} totalRows={props.preflight.row_count_b} ambiguousRows={props.preflight.ambiguous_duplicate_key_rows_b} duplicateGroups={props.preflight.duplicate_key_count_b} blankRows={props.preflight.null_key_rows_b} />
              </div>
              <div className="key-readiness-note"><BadgeCheck size={16} aria-hidden="true" /><span><strong>{props.preflight.shared_unique_keys.toLocaleString()}</strong> key values are unique and present in both files. Confirm that the selected fields represent the same real-world record in each dataset.</span></div>
              {keyWarnings.length > 0 && <ul className="preflight-warnings">{keyWarnings.map((warning) => <li key={warning.code}><CircleAlert size={14} aria-hidden="true" />{warning.message}{warning.count != null ? ` (${warning.count} groups)` : ""}</li>)}</ul>}
              {props.preflight.warnings.some((warning) => !["DUPLICATE_KEYS_A", "DUPLICATE_KEYS_B", "NULL_KEYS"].includes(warning.code)) && <details className="preflight-other-warnings"><summary>Other checks ({props.preflight.warnings.length - keyWarnings.length})</summary><ul>{props.preflight.warnings.filter((warning) => !["DUPLICATE_KEYS_A", "DUPLICATE_KEYS_B", "NULL_KEYS"].includes(warning.code)).map((warning) => <li key={warning.code}>{warning.message}</li>)}</ul></details>}
            </>;
          })()}
          <p className="muted preflight-schema">{String((props.preflight.schema.only_a as string[] | undefined)?.length ?? 0)} A-only · {String((props.preflight.schema.only_b as string[] | undefined)?.length ?? 0)} B-only · {String((props.preflight.schema.incompatible_types as unknown[] | undefined)?.length ?? 0)} type differences</p>
        </div>
      )}

      <footer className="setup-actions">
        <span className="muted">A → B · {props.config.matching.key_columns.length} key field{props.config.matching.key_columns.length === 1 ? "" : "s"}</span>
        <button className="button button--secondary" type="button" onClick={props.onPreflight} disabled={props.busy || !hasKeys || !fuzzyConfigured}>{props.busy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Check size={16} aria-hidden="true" />} Check matching keys</button>
        {props.preflight && <button className="button button--primary" type="button" onClick={props.onCompare} disabled={props.busy || !props.preflight.can_compare}>Start comparison <ArrowDown size={16} aria-hidden="true" /></button>}
      </footer>
    </section>
  );
}

function KeyReadinessCard({ label, safeRows, totalRows, ambiguousRows, duplicateGroups, blankRows }: { label: string; safeRows: number; totalRows: number; ambiguousRows: number; duplicateGroups: number; blankRows: number }) {
  const safePercent = totalRows ? Math.round((safeRows / totalRows) * 100) : 0;
  const keyStatus = safePercent === 100 && blankRows === 0 ? "complete" : "review";
  return <article className="key-readiness-card">
    <div className="key-readiness-card__top"><strong>{label}</strong><span className={`key-readiness-rate key-readiness-rate--${keyStatus}`}>{safePercent}% unambiguous</span></div>
    <div className="key-readiness-card__value"><strong>{safeRows.toLocaleString()}</strong><span>of {totalRows.toLocaleString()} rows have unambiguous, nonblank keys</span></div>
    <div className={`key-progress key-progress--${keyStatus}`} role="progressbar" aria-label={`${label}: ${safePercent}% of rows have unambiguous, nonblank keys`} aria-valuenow={safePercent} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${safePercent}%` }} /></div>
    <div className="key-readiness-card__stats"><span><b>{ambiguousRows.toLocaleString()}</b> rows flagged by duplicate keys · {duplicateGroups.toLocaleString()} repeated groups here</span><span><b>{blankRows.toLocaleString()}</b> blank keys</span></div>
  </article>;
}

