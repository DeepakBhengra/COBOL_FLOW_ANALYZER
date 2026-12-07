import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { useAnalysis } from "../state.jsx";
import { Alert, Card, Empty, PageTag, StatStrip } from "../components/ui.jsx";

function formatKilobytes(bytes) {
  return bytes < 1024 ? `${bytes} bytes` : `${(bytes / 1024).toFixed(1)} KB`;
}

/** Copy text to the clipboard, falling back to selecting a hidden field when the API is unavailable. */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(field);
    return ok;
  }
}

function downloadText(text, fileName) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export default function JsonExportPage() {
  const { analysis, setError } = useAnalysis();
  const [includeSource, setIncludeSource] = useState(false);
  const [doc, setDoc] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [status, setStatus] = useState("");

  useEffect(() => {
    setDoc(null);
    setLoadError(null);
    if (!analysis) return undefined;
    let current = true;
    api
      .analysisJson(analysis.id, includeSource)
      .then((data) => { if (current) setDoc(data); })
      .catch((e) => { if (current) setLoadError(e.message); });
    return () => { current = false; };
  }, [analysis?.id, includeSource]); // eslint-disable-line react-hooks/exhaustive-deps

  const text = useMemo(() => (doc ? JSON.stringify(doc, null, 2) : ""), [doc]);
  const fileName = `${analysis?.program?.name || "analysis"}-analysis${includeSource ? "-with-source" : ""}.json`;

  async function onCopy() {
    const ok = await copyText(text);
    setStatus(ok ? "Copied to the clipboard." : "Copy failed. Select the text and copy it by hand.");
  }

  function onDownload() {
    downloadText(text, fileName);
    setStatus(`Downloaded ${fileName}.`);
  }

  if (!analysis) {
    return (
      <div className="page">
        <div className="page-head"><PageTag>JSON Export</PageTag></div>
        <Card><Empty>No results yet. Analyze a program on the Program Upload screen first.</Empty></Card>
      </div>
    );
  }

  const summary = doc?.summary;
  const stats = [
    { label: "Schema version", value: doc?.schema_version ?? "—", icon: "file", muted: !doc },
    { label: "Paragraphs", value: summary?.paragraphs ?? "—", icon: "list", muted: !doc },
    { label: "Copybooks used", value: doc?.copybooks?.used?.length ?? "—", icon: "book", muted: !doc },
    { label: "Warnings", value: summary?.warnings ?? "—", icon: "alert", muted: !doc },
    { label: "Size", value: doc ? formatKilobytes(new Blob([text]).size) : "—", icon: "layers", muted: !doc },
  ];

  return (
    <div className="page">
      <div className="page-head">
        <PageTag>JSON Export</PageTag>
        <p className="lede">
          The whole analysis of <strong>{analysis.program.name}</strong> as one JSON document. Copy it or
          download it. Source text is left out unless you include it.
        </p>
      </div>

      <StatStrip items={stats} />

      {loadError && <Alert tone="error">{loadError}</Alert>}

      <Card className="tab-card" title="Export" subtitle="The same document the API returns for this analysis">
        <div className="card-inner">
          <div className="json-toolbar">
            <label className="json-option">
              <input
                type="checkbox"
                checked={includeSource}
                onChange={(e) => setIncludeSource(e.target.checked)}
              />
              Include source text
            </label>
            <div className="json-actions">
              <button type="button" className="btn-secondary" onClick={onCopy} disabled={!doc}>
                Copy JSON
              </button>
              <button type="button" className="btn-primary" onClick={onDownload} disabled={!doc}>
                Download {fileName}
              </button>
            </div>
          </div>
          {status && <p className="muted small" role="status">{status}</p>}
          {!doc && !loadError && <Empty>Building the export…</Empty>}
          {doc && <pre className="json-view" aria-label="JSON export">{text}</pre>}
        </div>
      </Card>
    </div>
  );
}
