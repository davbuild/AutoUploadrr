import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, forgetLegacyToken, setUnauthorizedHandler, type User } from "./api";

interface AuthState {
  user: User | null;
  loading: boolean;
  /** Resolves "code" when the password was right but a second-factor code is needed; call again with it. */
  login: (email: string, password: string, code?: string) => Promise<"ok" | "code">;
  logout: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);   // is there a session cookie that still works? the server is the only one who knows

  const logout = useCallback(() => {
    api("/auth/logout", { method: "POST" }).catch(() => {});   // removes the cookie; local state is cleared whatever the answer
    setUser(null);
  }, []);

  useEffect(() => {
    forgetLegacyToken();
    setUnauthorizedHandler(() => setUser(null));   // a rejected session just shows the login; nothing to tell the server
    api<User>("/auth/me").then(setUser).catch(() => setUser(null)).finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (email: string, password: string, code?: string) => {
    const res = await api<{ token?: string; user?: User; two_factor_required?: boolean }>("/auth/login", {
      method: "POST", json: code ? { email, password, code } : { email, password } });
    if (res.two_factor_required || !res.token || !res.user) return "code" as const;
    setUser(res.user);   // the server has set the session cookie
    return "ok" as const;
  }, []);

  const value = useMemo(() => ({ user, loading, login, logout }), [user, loading, login, logout]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
