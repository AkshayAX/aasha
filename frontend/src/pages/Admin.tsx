import { ChangeEvent, useCallback, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { Api, DirectoryImport, FileSpec, UploadResult } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

type Coverage = Awaited<ReturnType<typeof Api.admin.coverage>>;

/** Admin: maintain the responsible-office directory by file upload (validate -> preview -> apply, audited). */
export default function Admin() {
  const { user } = useApp();
  const [files, setFiles] = useState<FileSpec[] | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [imports, setImports] = useState<DirectoryImport[]>([]);
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    Api.admin.coverage().then(setCoverage).catch(() => {});
    Api.admin.imports().then(setImports).catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    Api.admin.files().then(setFiles).catch((e) => setError(e.message));
    refresh();
  }, [refresh]);

  if (user && user.role !== "admin") return <Navigate to="/" replace />;
  if (!files) return error ? <ErrorNote error={error} /> : <Spinner />;

  return (
    <section className="admin">
      <div className="page-head"><h2>Admin · Officer directory</h2></div>
      <p className="muted small">
        Offices and posts are generated from the ward map. Contacts and routing are maintained here: download the
        current data, edit it in a spreadsheet, save as <strong>CSV UTF-8</strong>, upload, check the preview, apply.
        Mail is only ever sent to <strong>verified</strong> contacts. Every upload is recorded with the file itself.
      </p>
      <ErrorNote error={error} />

      {coverage && (
        <table className="board">
          <thead><tr><th>Agency</th><th>Ward offices</th><th>Posts</th><th>Verified</th><th>Placeholder</th></tr></thead>
          <tbody>
            {coverage.agencies.map((a) => (
              <tr key={a.code}>
                <td>{a.name}</td><td className="num">{a.ward_offices}</td><td className="num">{a.posts}</td>
                <td className="num">{a.verified}</td><td className="num">{a.demo}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {files.map((spec) => <FileCard key={spec.kind} spec={spec} onApplied={refresh} />)}

      <h3 className="eyebrow">Upload history</h3>
      <table className="board">
        <thead><tr><th>When</th><th>What</th><th>By</th><th>Result</th><th /></tr></thead>
        <tbody>
          {imports.map((i) => (
            <tr key={i.id}>
              <td>{new Date(i.imported_at).toLocaleString()}</td>
              <td>{i.kind}{i.mode ? ` · ${i.mode}` : ""}{i.filename ? ` · ${i.filename}` : ""}</td>
              <td>{i.actor}</td>
              <td className="small">{summaryText(i.report)}</td>
              <td>
                {i.has_file && (
                  <button className="link-btn small" onClick={() => Api.admin.download(
                    `/api/issues/admin/directory/imports/${i.id}/file`, i.filename || `import-${i.id}.csv`)}>
                    file
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function summaryText(r: Record<string, unknown>): string {
  return Object.entries(r).filter(([k, v]) => typeof v === "number" && v > 0 && k !== "files")
    .map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ");
}

function FileCard({ spec, onApplied }: { spec: FileSpec; onApplied: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"update" | "replace">("update");
  const [result, setResult] = useState<UploadResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(spec.kind === "contacts");

  const run = async (dryRun: boolean) => {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const r = await Api.admin.upload(spec.kind, file, { mode, dryRun });
      setResult(r);
      if (r.applied) onApplied();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const pick = (e: ChangeEvent<HTMLInputElement>) => {
    setFile(e.target.files?.[0] ?? null);
    setResult(null);
  };
  const stamp = new Date().toISOString().slice(0, 10);

  return (
    <div className="admin-card">
      <h3>{spec.title}</h3>
      <p className="muted small">{spec.description}</p>

      <div className="row-actions">
        <button className="btn ghost small" onClick={() => Api.admin.download(
          `/api/issues/admin/directory/files/${spec.kind}/export.csv`, `${spec.kind}-${stamp}.csv`)}>
          <Icon name="download" size={16} /> Current data (.csv)
        </button>
        <button className="btn ghost small" onClick={() => Api.admin.download(
          `/api/issues/admin/directory/files/${spec.kind}/template.csv`, `${spec.kind}-template.csv`)}>
          <Icon name="download" size={16} /> Empty template
        </button>
        <button className="link-btn small" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} file format</button>
      </div>

      {open && (
        <table className="board fields">
          <thead><tr><th>Column</th><th>Required</th><th>Meaning</th><th>Example</th></tr></thead>
          <tbody>
            {spec.fields.map((f) => (
              <tr key={f.name}>
                <td><code>{f.name}</code></td>
                <td>{f.required ? "yes" : ""}</td>
                <td>{f.description}{f.allowed.length > 0 && <> One of: {f.allowed.map((a) => <code key={a}> {a}</code>)}</>}</td>
                <td><code>{f.example}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="upload-row">
        <input type="file" accept=".csv,text/csv" onChange={pick} aria-label={`Upload ${spec.title} CSV`} />
        {spec.kind === "contacts" && (
          <select value={mode} onChange={(e) => { setMode(e.target.value as "update" | "replace"); setResult(null); }}>
            <option value="update">Update only the posts in the file</option>
            <option value="replace">Replace: clear posts missing from the file</option>
          </select>
        )}
        <button className="btn small" disabled={!file || busy} onClick={() => run(true)}>Check file</button>
      </div>
      <ErrorNote error={error} />

      {result && <ResultView result={result} busy={busy} onApply={() => run(false)} />}
    </div>
  );
}

function ResultView({ result, busy, onApply }: { result: UploadResult; busy: boolean; onApply: () => void }) {
  if (result.applied) {
    return <p className="notice"><Icon name="check" size={16} /> Saved. {summaryText(result.summary)}</p>;
  }
  if (result.errors.length) {
    return (
      <div className="errors">
        <p><strong>{result.errors.length} problem{result.errors.length > 1 ? "s" : ""}: nothing was saved.</strong>
          {" "}Fix these rows in the spreadsheet and check again.</p>
        <ul>{result.errors.slice(0, 50).map((e) => <li key={e}>{e}</li>)}</ul>
      </div>
    );
  }
  const changes = result.changes;
  return (
    <div className="preview">
      <p><strong>Preview:</strong> {summaryText(result.summary) || "no changes"}</p>
      {changes.length > 0 && (
        <table className="board">
          <thead><tr><th>Post</th><th>Change</th></tr></thead>
          <tbody>
            {changes.slice(0, 30).map((c) => (
              <tr key={c.key}>
                <td><strong>{c.title || c.key}</strong>{c.office && <div className="muted small">{c.office}</div>}</td>
                <td className="small">
                  {Object.entries(c.fields).map(([k, [a, b]]) => (
                    <div key={k}><code>{k}</code>: {a || "—"} → <strong>{b || "—"}</strong></div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {changes.length > 30 && <p className="muted small">…and {changes.length - 30} more.</p>}
      <button className="btn primary" disabled={busy || (!changes.length && !result.summary.cleared)} onClick={onApply}>
        Apply these changes
      </button>
    </div>
  );
}
