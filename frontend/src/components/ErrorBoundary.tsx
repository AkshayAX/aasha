import { Component, ErrorInfo, ReactNode } from "react";
import { Catalog, format, loadCatalog } from "../i18n";
import en from "../i18n/locales/en";

/** The provider may be what crashed, so the language comes straight from saved preferences. */
const savedLang = (): string => {
  try {
    return JSON.parse(localStorage.getItem("aasha.prefs") || "{}").lang || "en";
  } catch {
    return "en";
  }
};

/** Last line of defence: a rendering bug shows a recoverable message instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null; messages: Catalog }> {
  state = { error: null as Error | null, messages: en as Catalog };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Aasha UI error", error, info.componentStack);
    loadCatalog(savedLang()).then((messages) => this.setState({ messages })).catch(() => undefined);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card crash" role="alert">
        <h2>{format(this.state.messages, savedLang(), "crashTitle")}</h2>
        <p className="muted">{this.state.error.message}</p>
        <button className="btn primary" onClick={() => location.assign("/")}>{format(this.state.messages, savedLang(), "crashReload")}</button>
      </div>
    );
  }
}
