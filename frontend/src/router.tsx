import { snapshot } from "./snapshot";
import { AnchorHTMLAttributes, createContext, ReactNode, useContext, useEffect, useState } from "react";

const read = () => decodeURIComponent(location.hash.slice(1)) || "/";
const Ctx = createContext("/");
export const useRoute = () => useContext(Ctx);
let inner = (to: string) => { location.hash = to; };
export const go = (to: string) => inner(to);
export function Router({ children }: { children: ReactNode }) {
  const [r, set] = useState(read);
  useEffect(() => {
    if (snapshot) { // a published copy sits in a frame whose address is not ours to change
      inner = (to) => { set(to); window.scrollTo(0, 0); };
      return;
    }
    const f = () => { set(read()); window.scrollTo(0, 0); };
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  return <Ctx.Provider value={r}>{children}</Ctx.Provider>;
}
export const A = ({ to, ...p }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) => <a href={"#" + to} {...p} onClick={(e) => { if (snapshot) { e.preventDefault(); go(to); } p.onClick?.(e); }} />;
