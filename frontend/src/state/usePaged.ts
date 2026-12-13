import { useCallback, useEffect, useRef, useState } from "react";
import type { Page } from "../api/client";

/**
 * A list fed by a cursor-paginated endpoint: the first page loads when `deps` change, `loadMore` appends the
 * next one, and a response for out-of-date deps is dropped (no flicker or mixed lists when filters change).
 */
export function usePaged<T>(fetchPage: (cursor: string | null) => Promise<Page<T>>, deps: unknown[], enabled = true) {
  const [items, setItems] = useState<T[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const fetchRef = useRef(fetchPage);
  fetchRef.current = fetchPage;

  const load = useCallback(async (from: string | null) => {
    const gen = generation.current;
    setLoading(true);
    try {
      const page = await fetchRef.current(from);
      if (gen !== generation.current) return;
      setItems((prev) => (from && prev ? [...prev, ...page.items] : page.items));
      setCursor(page.next_cursor);
      setError("");
    } catch (e) {
      if (gen === generation.current) setError((e as Error).message);
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, []);

  const reload = useCallback(() => {
    generation.current += 1;
    setItems(null);
    setCursor(null);
    return load(null);
  }, [load]);

  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    items,
    setItems,
    loading,
    error,
    hasMore: cursor !== null,
    loadMore: () => (cursor && !loading ? load(cursor) : Promise.resolve()),
    reload,
  };
}
