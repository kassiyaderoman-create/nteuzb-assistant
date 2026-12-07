// Minimal React typings used ONLY for offline type-checking in the build sandbox,
// where @types/react cannot be installed. Production uses @types/react (tsconfig.json).
declare module "react" {
  export type ReactNode = ReactElement | string | number | bigint | boolean | null | undefined | Iterable<ReactNode>;
  export interface ReactElement { type: unknown; props: unknown; key: string | null }
  export type Dispatch<A> = (value: A) => void;
  export type SetStateAction<S> = S | ((prev: S) => S);
  export type FC<P = {}> = (props: P) => ReactElement | null;
  export interface RefObject<T> { current: T }
  export interface ChangeEvent<T = Element> { target: T; currentTarget: T }
  export interface SyntheticEvent<T = Element> { target: EventTarget; currentTarget: T }
  export interface FormEvent<T = Element> { preventDefault(): void; currentTarget: T }
  export interface MouseEvent<T = Element> { preventDefault(): void; stopPropagation(): void; currentTarget: T }
  export interface KeyboardEvent<T = Element> { key: string; currentTarget: T; preventDefault(): void }
  export function useState<S>(initial: S | (() => S)): [S, Dispatch<SetStateAction<S>>];
  export function useEffect(effect: () => void | (() => void), deps?: readonly unknown[]): void;
  export function useLayoutEffect(effect: () => void | (() => void), deps?: readonly unknown[]): void;
  export function useMemo<T>(factory: () => T, deps: readonly unknown[]): T;
  export function useCallback<T extends (...args: never[]) => unknown>(callback: T, deps: readonly unknown[]): T;
  export function useRef<T>(initial: T): RefObject<T>;
  export function useSyncExternalStore<T>(subscribe: (cb: () => void) => () => void, get: () => T, server?: () => T): T;
  export function createContext<T>(value: T): Context<T>;
  export function useContext<T>(context: Context<T>): T;
  export interface Context<T> { Provider: FC<{ value: T; children?: ReactNode }>; _v?: T }
  export const StrictMode: FC<{ children?: ReactNode }>;
  export const Fragment: FC<{ children?: ReactNode }>;
  export class Component<P = {}, S = {}> {
    constructor(props: P);
    props: P; state: S;
    setState(state: Partial<S>): void;
    render(): ReactNode;
    static getDerivedStateFromError?: unknown;
  }
}
declare module "react/jsx-runtime" {
  export const jsx: unknown; export const jsxs: unknown; export const Fragment: unknown;
}
declare module "react-dom/client" {
  import type { ReactNode } from "react";
  export function createRoot(element: Element): { render(node: ReactNode): void; unmount(): void };
}
declare module "react-dom/server" {
  import type { ReactNode } from "react";
  export function renderToString(node: ReactNode): string;
}
declare namespace JSX {
  type Element = import("react").ReactElement;
  interface ElementChildrenAttribute { children: {} }
  interface IntrinsicAttributes { key?: string | number | null }
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  interface IntrinsicElements { [name: string]: any }
}
