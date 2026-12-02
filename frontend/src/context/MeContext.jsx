import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useApi, errMsg } from "@/lib/api";

const MeCtx = createContext(null);

export function MeProvider({ children }) {
  const api = useApi();
  const [state, setState] = useState({ loading: true, me: null, config: null, error: null });

  const load = useCallback(async () => {
    try {
      const me = (await api.get("/me")).data;
      const config = me.role === "pending" ? null : (await api.get("/config/status")).data;
      setState({ loading: false, me, config, error: null });
    } catch (e) {
      setState({ loading: false, me: null, config: null, error: errMsg(e) });
    }
  }, [api]);

  useEffect(() => { load(); }, [load]);

  return <MeCtx.Provider value={{ ...state, reload: load, isAdmin: state.me?.role === "admin" }}>{children}</MeCtx.Provider>;
}

export const useMe = () => useContext(MeCtx);
