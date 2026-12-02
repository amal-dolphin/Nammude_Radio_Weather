import axios from "axios";
import { useMemo } from "react";
import { useAuth } from "@clerk/react";

export const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

export function useApi() {
  const { getToken } = useAuth();
  return useMemo(() => {
    const inst = axios.create({ baseURL: API });
    inst.interceptors.request.use(async (config) => {
      const token = await getToken();
      if (token) config.headers.Authorization = `Bearer ${token}`;
      return config;
    });
    return inst;
  }, [getToken]);
}

export function errMsg(e) {
  const d = e?.response?.data?.detail;
  if (Array.isArray(d)) {
    return d.map((x) => {
      const field = (x.loc || []).slice(1).filter((p) => typeof p === "string").pop() || "value";
      const label = field.replace(/_/g, " ");
      if (/pattern/i.test(x.msg)) return `${label}: contains characters that aren't allowed`;
      return `${label}: ${x.msg.replace(/^Value error, /, "")}`;
    }).join("; ");
  }
  if (typeof d === "string") return d;
  return e?.message || "Something went wrong";
}
